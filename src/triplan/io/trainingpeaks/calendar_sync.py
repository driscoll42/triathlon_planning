"""Plan-week to calendar scheduling (dry run by default; live writes need the ADR-039 gate).

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from triplan.io.trainingpeaks.calendar_payloads import build_tp_calendar_workout_payload, load_plan_week_workouts
from triplan.io.trainingpeaks.client import TrainingPeaksClient, require_live_calendar_writes


def sync_plan_week_to_calendar(
    client: TrainingPeaksClient,
    plan_csv: Path,
    week: int,
    start_date: str,
    athlete_id: Optional[int] = None,
    dry_run: bool = True,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Load a week of workouts from ``plan_csv`` and schedule them onto TrainingPeaks
    starting on ``start_date`` (Monday, ``YYYY-MM-DD``).

    Dry run (default) makes no network calls. A live run requires
    ``TRIPLAN_TP_LIVE_WRITES=1`` (checked before any request, including reads).
    Idempotency key is ``(workoutDay, title)``: existing entries are skipped unless
    ``force`` is set, in which case planned (not completed) entries are updated in place.
    A 401 aborts the run; remaining workouts are reported as ``NOT_ATTEMPTED``.
    """
    rows = load_plan_week_workouts(plan_csv, week=week, start_date=start_date)
    if dry_run:
        aid = int(athlete_id) if athlete_id is not None else 0
        payloads = [
            p for r in rows
            if (p := build_tp_calendar_workout_payload(r, athlete_id=aid, workout_day=r["workout_day"])) is not None
        ]
        return {"dry_run": True, "payloads": payloads, "scheduled": 0, "skipped": 0, "failed": 0}

    require_live_calendar_writes()

    if athlete_id is None:
        ok, athlete_id = client.get_athlete_id()
        if not ok or athlete_id is None:
            raise RuntimeError("Could not resolve TrainingPeaks athleteId (check TP_AUTH_COOKIE).")

    end_date = (date.fromisoformat(start_date) + timedelta(days=6)).isoformat()
    ok, existing = client.get_calendar_workouts(athlete_id, start_date, end_date)
    if not ok:
        raise RuntimeError("Failed to fetch existing TrainingPeaks calendar workouts (check TP_AUTH_COOKIE).")

    existing_by_key = {
        (str(w.get("workoutDay", ""))[:10], str(w.get("title", "")).strip()): w
        for w in existing
    }

    scheduled, skipped, failed, not_attempted = 0, 0, 0, 0
    results: List[Dict[str, Any]] = []
    seen_keys: set = set()
    aborted = False
    for r in rows:
        payload = build_tp_calendar_workout_payload(r, athlete_id=athlete_id, workout_day=r["workout_day"])
        if payload is None:
            continue
        key = (payload["workoutDay"][:10], payload["title"].strip())
        if aborted:
            not_attempted += 1
            results.append({"day": key[0], "title": key[1], "status": "NOT_ATTEMPTED"})
            continue
        if key in seen_keys:
            skipped += 1
            results.append({"day": key[0], "title": key[1], "status": "SKIPPED", "detail": "duplicate (day,title) in plan"})
            continue
        seen_keys.add(key)
        existing_wkt = existing_by_key.get(key)
        if existing_wkt is not None and not force:
            skipped += 1
            results.append({"day": key[0], "title": key[1], "status": "SKIPPED", "detail": "already on calendar"})
            continue
        if existing_wkt is not None and existing_wkt.get("completed"):
            skipped += 1
            results.append({"day": key[0], "title": key[1], "status": "SKIPPED", "detail": "completed; never overwritten"})
            continue
        if existing_wkt is not None and existing_wkt.get("workoutId") is not None:
            ok_write, msg = client.update_calendar_workout(athlete_id, int(existing_wkt["workoutId"]), payload)
        else:
            ok_write, msg = client.schedule_workout(athlete_id, payload)
        if ok_write:
            scheduled += 1
            results.append({"day": key[0], "title": key[1], "status": "OK", "detail": msg})
        else:
            failed += 1
            results.append({"day": key[0], "title": key[1], "status": "FAIL", "detail": msg})
            if msg.startswith("HTTP 401"):
                aborted = True

    return {
        "dry_run": False,
        "athlete_id": athlete_id,
        "scheduled": scheduled,
        "skipped": skipped,
        "failed": failed,
        "not_attempted": not_attempted,
        "aborted_auth": aborted,
        "results": results,
    }


