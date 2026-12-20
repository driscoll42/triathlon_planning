"""EXP-024. Trace every solver phase, including structural probes before the final solve."""
import json
import os
from concurrent.futures import ProcessPoolExecutor
from unittest.mock import patch

from triplan.paths import DATA_DIR
from triplan.perf import season_validation as sv
from triplan.solver import safety_constraints
from triplan.solver.engine.engine import UnifiedWeekEngine


def trace_season(profile, distance, seconds):
    """Observe the unmodified matrix solve in a single-threaded test worker."""
    generate = sv.generate_closed_loop_season_schedule
    solve = UnifiedWeekEngine.solve
    run = safety_constraints.run_and_check
    calls = {}

    def instrument(*args, **kwargs):
        records = kwargs["collect"]

        def week(engine, *a, **kw):
            phases = []
            calls.setdefault(len(records) + 1, []).append(phases)

            def phase(h):
                result = run(h)
                phases.append(dict(status=result.status, gap=result.mip_gap,
                                   seconds=h.getRunTime(), nodes=h.getInfo().mip_node_count,
                                   feasible=result.has_solution))
                return result

            with patch.object(safety_constraints, "run_and_check", phase):
                return solve(engine, *a, **kw)

        with patch.object(UnifiedWeekEngine, "solve", week):
            return generate(*args, **kwargs)

    with patch.object(sv, "generate_closed_loop_season_schedule", instrument):
        result = sv.run_one(profile, distance, seconds)
    for row in result["summary_records"]:
        row["calls"] = calls[row["Week"]]
    return result


def phase_failures(result):
    """Count even rejected probes. Phase A may hide an empty Phase B in the weekly status."""
    return [(row["Week"], row["Step_Type"], index, phases)
            for row in result["summary_records"]
            for index, phases in enumerate(row["calls"], 1)
            if not phases or not all(p["feasible"] for p in phases)]


def trace(job):
    label, profile, distance, seconds = job
    result = trace_season(profile, distance, seconds)
    (DATA_DIR / f"exp024-{label}.json").write_text(json.dumps(result, default=str, indent=2))
    print(label, result["tss_by_type"], phase_failures(result), flush=True)


if __name__ == "__main__":
    os.environ["TRI_HIGHS_THREADS"] = "1"
    baseline = ("reference", "ironman", 3.5)
    trace(("solo", *baseline))
    with ProcessPoolExecutor(5) as pool:
        list(pool.map(trace, [(f"loaded{i}", *baseline) for i in range(5)]))
    with ProcessPoolExecutor(5) as pool:
        list(pool.map(trace, [(f"{p}-{d}", p, d, 12.0)
                              for p in ("reference", "current") for d in reversed(sv.DISTANCES)]))
