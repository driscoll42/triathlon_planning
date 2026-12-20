#!/usr/bin/env python3
"""
sync_plan_to_tp.py - Schedule a generated plan week onto the TrainingPeaks Calendar.

Usage:
    python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --dry-run
    TRIPLAN_TP_LIVE_WRITES=1 python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --push

Live writes are OFF by default (TASK-078 release gate): --push is refused unless the
environment variable TRIPLAN_TP_LIVE_WRITES=1 is also set. This is the manual plan-export
path, separate from the coach-rescue handoff (TASK-078).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from triplan.io.trainingpeaks import (
    LIVE_WRITES_ENV,
    LiveWritesDisabledError,
    TrainingPeaksClient,
    live_calendar_writes_enabled,
    sync_plan_week_to_calendar,
)
from triplan.paths import TRAINING_PLANS_DIR


def parse_args() -> argparse.Namespace:
    default_plan = str(TRAINING_PLANS_DIR / "level0_hybrid_20w_daily.csv")
    parser = argparse.ArgumentParser(
        description="Schedule a week of workouts from a daily plan CSV onto TrainingPeaks Calendar."
    )
    parser.add_argument("--plan", type=str, default=default_plan, help=f"Path to daily plan CSV (default: {default_plan})")
    parser.add_argument("--week", type=int, default=1, help="Plan week number to schedule (default: 1)")
    parser.add_argument("--start-date", type=str, required=True, help="Monday start date (YYYY-MM-DD)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview payloads without uploading (the default; explicit no-op)")
    mode.add_argument(
        "--push", action="store_true",
        help=f"Push workouts to TrainingPeaks Calendar (also requires {LIVE_WRITES_ENV}=1)",
    )
    parser.add_argument("--force", action="store_true", help="Update existing planned (not completed) same day+title workouts instead of skipping")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dry_run = not args.push
    auth_cookie = os.getenv("TP_AUTH_COOKIE", "").strip()
    athlete_id_env = os.getenv("TP_ATHLETE_ID", "").strip()
    athlete_id = int(athlete_id_env) if athlete_id_env.isdigit() else None

    if not dry_run and not live_calendar_writes_enabled():
        print(
            f"ERROR: --push refused. Live TrainingPeaks writes are disabled by default; set {LIVE_WRITES_ENV}=1 "
            "to opt in deliberately for this run.",
            file=sys.stderr,
        )
        sys.exit(2)

    if not dry_run and not auth_cookie:
        print("ERROR: TP_AUTH_COOKIE is missing in config/trainingpeak.env or config/.env.", file=sys.stderr)
        print("See docs/TP_AUTH_COOKIE_GUIDE.md for instructions on refreshing Production_tpAuth.", file=sys.stderr)
        sys.exit(1)

    client = TrainingPeaksClient(auth_cookie=auth_cookie or "dry-run")
    try:
        summary = sync_plan_week_to_calendar(
            client=client,
            plan_csv=Path(args.plan),
            week=args.week,
            start_date=args.start_date,
            athlete_id=athlete_id,
            dry_run=dry_run,
            force=args.force,
        )
    except LiveWritesDisabledError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    except (ValueError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(summary, indent=2))
    if not dry_run and (summary.get("failed", 0) > 0 or summary.get("not_attempted", 0) > 0):
        sys.exit(1)


if __name__ == "__main__":
    main()
