"""EXP-022. Keep per-phase work limits local to the study and regression test."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
import subprocess
from time import perf_counter
from unittest.mock import patch

import highspy

from triplan.control.season import generate_closed_loop_season_schedule
from triplan.paths import CONFIG_DIR, DATA_DIR
from triplan.perf.season_validation import check_season
from triplan.physiology.athlete_profile import CURRENT_ATHLETE
from triplan.solver import safety_constraints
from triplan.solver.engine.engine import UnifiedWeekEngine

ARMS = (0, 128, 1024)
WATCHDOG = 30.0


def sprint(nodes):
    phases = []
    records = []
    original = safety_constraints.run_and_check
    original_solve = UnifiedWeekEngine.solve
    solves = [[] for _ in range(8)]

    def phase(h):
        if nodes and h.setOptionValue("mip_max_nodes", nodes) != highspy.HighsStatus.kOk:
            raise RuntimeError("HiGHS rejected node budget")
        result = original(h)
        phases.append(dict(nodes=h.getInfo().mip_node_count, status=result.status,
                           seconds=h.getRunTime(), gap=result.mip_gap, feasible=result.has_solution))
        return result

    def solve(engine, *args, **kwargs):
        start = perf_counter()
        offset = len(phases)
        plans = original_solve(engine, *args, **kwargs)
        # ADR-025 may probe a structural floor and then solve at a raised target.
        # WeekRecord is appended only after all calls for that week.
        solves[len(records)].append(dict(seconds=perf_counter()-start, phases=phases[offset:]))
        return plans

    start = perf_counter()
    with patch.object(safety_constraints, "run_and_check", phase), patch.object(
            UnifiedWeekEngine, "solve", solve), redirect_stdout(StringIO()):
        daily, summary = generate_closed_loop_season_schedule(
            profile=CURRENT_ATHLETE, distance="sprint", base_tss=120.0, weeks_to_race=8,
            reentry_weeks=0, time_limit_per_week=WATCHDOG if nodes else 2.0, collect=records)
    duration = perf_counter() - start
    weeks = []
    for rec, row, info in zip(records, summary.itertuples(), solves, strict=True):
        weeks.append(dict(week=rec.week_num, role=rec.role, target=row.Target_TSS, solved=row.Solved_TSS,
                          ratio=row.Solved_TSS / row.Target_TSS, status=row.Solve_Status,
                          gap=None if row.MIP_Gap != row.MIP_Gap else row.MIP_Gap,
                          fallback=not rec.solved or any(not call["phases"][-1]["feasible"] for call in info),
                          seconds=sum(call["seconds"] for call in info), calls=info))
    builds = [w for w in weeks if w["role"] in {"base", "build", "overload"}]
    raised = summary[summary.Recalibration.astype(str).str.contains("TARGET_RAISED_TO_STRUCTURE")]
    recovery = summary[summary.Week.isin([w["week"] for w in weeks if w["role"] == "recovery"])]
    passed = (len(builds) >= 5 and all(.90 <= w["ratio"] <= 1.15 for w in builds)
              and len(raised) >= 1 and (raised.Target_TSS > raised.Matrix_Target_TSS).all()
              and (raised.Target_TSS >= raised.StructFloor.round()).all()
              and any("TARGET_RAISED_TO_STRUCTURE" in m for m in summary.attrs["infeasibility"])
              and (recovery.Target_TSS == recovery.Matrix_Target_TSS).all())
    return dict(nodes=nodes, seconds=duration, weeks=weeks, passed=bool(passed),
                violations=[str(v) for v in check_season(records, CURRENT_ATHLETE)],
                watchdog=any("TIME_LIMIT" in p["status"] for p in phases),
                fingerprint=sha256(daily[["Week", "Day", "Code"]].to_json().encode()).hexdigest())


def worker(index):
    results = []
    for n in ARMS[index % 3:] + ARMS[:index % 3]:
        result = sprint(n)
        print(index, n, round(result["seconds"], 2), result["passed"], result["weeks"][5]["ratio"],
              result["fingerprint"][:8], len(result["violations"]), flush=True)
        results.append(result)
    return results


if __name__ == "__main__":
    os.environ["TRI_HIGHS_THREADS"] = "1"
    data = dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                highs=highspy.Highs().version(), threads=1,
                files={p.name: sha256(p.read_bytes()).hexdigest() for p in
                       (CONFIG_DIR / "athlete_profile.yaml", DATA_DIR / "workout_library.csv")})
    with ProcessPoolExecutor(5) as pool:
        data["runs"] = list(pool.map(worker, range(5)))
    path = DATA_DIR / "coach" / "exp022.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, allow_nan=False, indent=2), encoding="utf8")
