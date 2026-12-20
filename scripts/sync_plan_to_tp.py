#!/usr/bin/env python3
"""
sync_plan_to_tp.py - Schedule a generated plan week onto the TrainingPeaks Calendar.

Usage:
    python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --dry-run
    python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --push
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from triplan.io.trainingpeaks import TrainingPeaksClient, sync_plan_week_to_calendar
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
    mode.add_argument("--dry-run", action="store_true", default=True, help="Preview payloads without uploading (default)")
    mode.add_argument("--push", action="store_true", default=False, help="Push workouts to TrainingPeaks Calendar")
    parser.add_argument("--force", action="store_true", default=False, help="Schedule even if same day+title already exists")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dry_run = not args.push
    auth_cookie = os.getenv("TP_AUTH_COOKIE", "").strip()
    athlete_id_env = os.getenv("TP_ATHLETE_ID", "").strip()
    athlete_id = int(athlete_id_env) if athlete_id_env.isdigit() else None

    if not dry_run and not auth_cookie:
        print("ERROR: TP_AUTH_COOKIE is missing in config/trainingpeak.env or config/.env.", file=sys.stderr)
        print("See docs/TP_AUTH_COOKIE_GUIDE.md for instructions on refreshing Production_tpAuth.", file=sys.stderr)
        sys.exit(1)

    client = TrainingPeaksClient(auth_cookie=auth_cookie or "dry-run")
    summary = sync_plan_week_to_calendar(
        client=client,
        plan_csv=Path(args.plan),
        week=args.week,
        start_date=args.start_date,
        athlete_id=athlete_id,
        dry_run=dry_run,
        force=args.force,
    )
    print(json.dumps(summary, indent=2))
    if not dry_run and summary.get("failed", 0) > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
