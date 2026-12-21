"""TASK-080 — reproduce the sprint regression fixture without changing its budget."""
import io
import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
from hashlib import sha256
from multiprocessing import get_context
from time import perf_counter

import highspy

from triplan.control.season import generate_closed_loop_season_schedule
from triplan.paths import CONFIG_DIR, DATA_DIR
from triplan.physiology.athlete_profile import CURRENT_ATHLETE


def init(barrier):
    global ready
    ready = barrier
    ready.wait(timeout=120)


def run(concurrent):
    if concurrent:
        ready.wait(timeout=120)
    records = []
    start = perf_counter()
    with redirect_stdout(io.StringIO()):
        _, summary = generate_closed_loop_season_schedule(
            profile=CURRENT_ATHLETE, distance="sprint", base_tss=120.0, weeks_to_race=8,
            reentry_weeks=0, time_limit_per_week=2.0, collect=records)
    weeks = []
    for rec, row in zip(records, summary.itertuples(), strict=True):
        ratio = row.Solved_TSS / row.Target_TSS
        weeks.append(dict(week=rec.week_num, role=rec.role, ratio=ratio, target=row.Target_TSS,
                          solved=row.Solved_TSS, status=row.Solve_Status,
                          gap=None if row.MIP_Gap != row.MIP_Gap else row.MIP_Gap))
    builds = [w for w in weeks if w["role"] in {"base", "build", "overload"}]
    return dict(seconds=perf_counter() - start, weeks=weeks,
                passed=len(builds) >= 5 and all(.9 <= w["ratio"] <= 1.15 for w in builds))


def main():
    context = get_context("spawn")
    data = dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                highs=highspy.Highs().version(), threads=os.environ.get("TRI_HIGHS_THREADS", "2"),
                files={f.name: sha256(f.read_bytes()).hexdigest() for f in
                       (CONFIG_DIR / "athlete_profile.yaml", DATA_DIR / "workout_library.csv")},
                pairs=[])
    output = DATA_DIR / "coach" / "exp021.json"
    output.parent.mkdir(exist_ok=True)
    with ProcessPoolExecutor(8, mp_context=context, initializer=init,
                             initargs=(context.Barrier(8),)) as pool:
        # Spawn all eight workers before the first single-process run.
        list(pool.map(abs, range(8)))
        for i in range(5):
            pair = {}
            for n in ((1, 8) if i % 2 == 0 else (8, 1)):
                batch = list(pool.map(run, [n > 1] * n))
                pair[str(n)] = batch
                print(i + 1, n, batch[0]["passed"], batch[0]["weeks"][5], flush=True)
            data["pairs"].append(pair)
            output.write_text(json.dumps(data, allow_nan=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
