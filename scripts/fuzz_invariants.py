"""Seeded property-based fuzz campaign: solve random plausible specs and audit every plan (TASK-089, EXP-025).

    python scripts/fuzz_invariants.py --kind week   --seed 1 --examples 400 --workers 12 --out $TMP/fuzz
    python scripts/fuzz_invariants.py --kind season --seed 7 --examples 60  --workers 12 --out $TMP/fuzz
    python scripts/fuzz_invariants.py --replay $TMP/fuzz/week_seed1_w0.jsonl --index 17     # re-run one logged spec

Worker ``i`` draws ``examples / workers`` specs from Hypothesis seed ``seed + i`` (one HiGHS thread each), appending one JSON line
per solved spec to ``<out>/<kind>_seed<seed>_w<i>.jsonl``: spec, outcome, statuses, relaxations, and every finding. Exit code 1 when
any ``violation`` was found. Nothing is asserted mid-run, so a long campaign always reports everything it saw.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("TRI_HIGHS_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _worker(args):
    kind, seed, n, time_limit, k, path = args
    from triplan.perf import invariant_fuzz as fz

    t0, count = time.time(), Counter()
    with open(path, "a", encoding="utf-8") as fh:
        def sink(res):
            slim = {k_: v for k_, v in res.items() if k_ not in ("violations",)}
            slim["findings"] = [f for f in res["findings"] if f["severity"] != "info"]
            fh.write(json.dumps(slim) + "\n")
            fh.flush()
            count[res["outcome"]] += 1
            count["violations"] += len(res["violations"])

        if kind == "matrix":      # ``n`` is then the explicit list of specs for this worker
            for spec in n:
                sink(fz.run_case(spec, time_limit, k))
        else:
            fz.campaign(kind, seed, n, time_limit=time_limit, k=k, on_result=sink)
    return path, dict(count), time.time() - t0


def summarize(paths):
    outcomes, rules, relax, statuses, wall = Counter(), Counter(), Counter(), Counter(), 0.0
    n_plans = n_weeks = 0
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            outcomes[r["outcome"]] += 1
            wall += r.get("wall_s", 0.0)
            st = r.get("status")
            for s in (st if isinstance(st, list) else [st]):
                statuses[s] += 1
            n_plans += len(r["status"]) if r["outcome"] == "plans" else 0
            n_weeks += r.get("weeks", 0)
            for f in r["findings"]:
                rules[f"{f['rule']}/{f['severity']}"] += 1
            for c in r.get("relaxations", []):
                relax[c] += 1
    print(f"cases: {dict(outcomes)}  plans audited: {n_plans}  season weeks: {n_weeks}  solver wall: {wall:.0f}s")
    print(f"statuses: {dict(statuses)}")
    print(f"findings by rule/severity: {dict(sorted(rules.items()))}")
    print(f"Tier-1 relaxations reported: {dict(relax)}")
    return rules


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kind", choices=["week", "hybrid", "season", "matrix"], default="week")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--examples", type=int, default=100, help="total specs across all workers")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--time-limit", type=float, default=2.0, help="HiGHS seconds per week solve (production default 3.5-10)")
    ap.add_argument("--k", type=int, default=2, help="plans per weekly solve")
    ap.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "triplan_fuzz"), help="output directory (outside the repo)")
    ap.add_argument("--replay", help="JSONL file written by a previous run")
    ap.add_argument("--index", type=int, default=0, help="line of --replay to re-run")
    args = ap.parse_args(argv)

    if args.replay:
        from triplan.perf import invariant_fuzz as fz

        spec = json.loads(Path(args.replay).read_text(encoding="utf-8").splitlines()[args.index])["spec"]
        res = fz.run_case(spec, args.time_limit, args.k)
        print(json.dumps({k_: v for k_, v in res.items() if k_ != "spec"}, indent=1, default=str))
        return 1 if res["violations"] else 0

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    per = max(1, -(-args.examples // args.workers))
    jobs = [(args.kind, args.seed + i, per, args.time_limit, args.k, str(out / f"{args.kind}_seed{args.seed}_w{i}.jsonl"))
            for i in range(args.workers)]
    if args.kind == "matrix":      # 32 fixed full-length seasons, dealt round-robin (--examples / --seed are ignored)
        from triplan.perf import invariant_fuzz as fz

        specs = fz.matrix_specs()
        jobs = [(a, b, specs[i::args.workers], d, e, f) for i, (a, b, c, d, e, f) in enumerate(jobs) if specs[i::args.workers]]
        per = len(specs) // max(1, len(jobs))
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(_worker, jobs))
    print(f"{args.kind}: {per * len(jobs)} specs, seeds {args.seed}..{args.seed + len(jobs) - 1}, {time.time() - t0:.0f}s wall")
    rules = summarize([r[0] for r in results])
    return 1 if any(k.endswith("/violation") for k in rules) else 0


if __name__ == "__main__":
    raise SystemExit(main())
