"""``python -m triplan.io.workout_review`` command-line entry point.

Split from the former single-file ``triplan.io.workout_review`` (TASK-090); behaviour unchanged.
"""

from __future__ import annotations

import argparse
import json
from typing import Optional, Sequence

from triplan.io.workout_review.brief import build_review_brief
from triplan.io.workout_review.render import format_brief_markdown


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Post-workout & block telemetry brief generator (PRD-003).")
    parser.add_argument("--fit", type=str, default=None, help="Single .fit file path for post-workout review.")
    parser.add_argument("--fit-dir", type=str, default=None, help="Directory of .fit files (default: data/garmin/activities/fit_files).")
    parser.add_argument("--date", type=str, default=None, help="Anchor end date YYYY-MM-DD (default: today).")
    parser.add_argument("--start", type=str, default=None, help="Window start YYYY-MM-DD (overrides --days).")
    parser.add_argument("--end", type=str, default=None, help="Window end YYYY-MM-DD (overrides --days).")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days when --fit is omitted (default: 7).")
    parser.add_argument("--lifting-json", type=str, default=None, help="Path to parsed_lifting_history.json.")
    parser.add_argument("--wellness-dir", type=str, default=None, help="Path to Garmin wellness directory.")
    parser.add_argument("--actuals", type=str, default=None, help="Path to ActualsStore JSON (default: data/actuals.json).")
    parser.add_argument("--record", action="store_true", help="Persist reviewed .fit activity(ies) into ActualsStore.")
    parser.add_argument("--planned-code", type=str, default=None, help="Optional planned workout code for delta comparison.")
    parser.add_argument("--plan-csv", type=str, default=None, help="Optional training_plans/*.csv path.")
    parser.add_argument("--mass-kg", type=float, default=None, help="Optional athlete mass (kg) for Run ECOR.")
    parser.add_argument("--current-week", type=int, default=1, help="Current mesocycle week for CP retest check.")
    parser.add_argument("--last-test-week", type=int, default=0, help="Week of last CP test for retest check.")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", help="Output format (default: json).")
    args = parser.parse_args(argv)

    brief = build_review_brief(
        fit_path=args.fit,
        fit_dir=args.fit_dir,
        target_date=args.date,
        start_date=args.start,
        end_date=args.end,
        days=args.days,
        lifting_json=args.lifting_json,
        wellness_dir=args.wellness_dir,
        actuals_path=args.actuals,
        record=args.record,
        planned_code=args.planned_code,
        plan_csv=args.plan_csv,
        mass_kg=args.mass_kg,
        current_week=args.current_week,
        last_test_week=args.last_test_week,
    )

    if args.format == "markdown":
        print(format_brief_markdown(brief))
    else:
        print(json.dumps(brief, indent=2))
    return 0
