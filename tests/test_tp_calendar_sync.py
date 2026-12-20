"""Tests for TrainingPeaks calendar scheduling & plan week loading."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from triplan.io.trainingpeaks import (
    TrainingPeaksClient,
    build_tp_calendar_workout_payload,
    load_plan_week_workouts,
    sync_plan_week_to_calendar,
)


def test_load_plan_week_workouts_hybrid_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "plan.csv"
    csv_path.write_text(
        "Week,Phase,Step_Type,Day,Sport,Code,Provenance,Description,Duration_min,TSS,Intensity\n"
        "1,Re-Entry,Base,Mon,Run,RUN_TB1,default,Run 30m,30.0,34.0,HARD\n"
        "1,Re-Entry,Base,Tue,Rest,REST,,Rest,0.0,0.0,REST\n"
        "1,Re-Entry,Base,Wed,Strength,STR_PREHAB_25,agent,25 min prehab,25.0,4.2,EASY\n"
        "1,Re-Entry,Base,Thu,Bike,BIKE_SS1_CAD,default,Bike 60m,60.0,46.0,EASY\n",
        encoding="utf-8",
    )
    rows = load_plan_week_workouts(csv_path, week=1, start_date="2026-11-23")
    assert [r["Code"] for r in rows] == ["RUN_TB1", "STR_PREHAB_25", "BIKE_SS1_CAD"]
    assert [r["workout_day"] for r in rows] == ["2026-11-23", "2026-11-25", "2026-11-26"]


def test_build_tp_calendar_workout_payload_sports() -> None:
    assert build_tp_calendar_workout_payload({"Sport": "Rest"}, athlete_id=1, workout_day="2026-11-24") is None

    run_payload = build_tp_calendar_workout_payload(
        {
            "Sport": "Run",
            "Code": "RT1",
            "Description": "5 minutes Zone 1, 5 minutes Zone 2, 15 minutes Zone 3",
            "Duration_min": 25.0,
            "TSS": 30.0,
        },
        athlete_id=42,
        workout_day="2026-11-23",
    )
    assert run_payload is not None
    assert run_payload["athleteId"] == 42
    assert run_payload["workoutTypeValueId"] == 3
    assert run_payload["workoutDay"] == "2026-11-23"
    assert run_payload["structure"] is not None

    str_payload = build_tp_calendar_workout_payload(
        {
            "Sport": "Strength",
            "Code": "STR_PREHAB_25",
            "Description": "25 min bodyweight prehab",
            "Duration_min": 25.0,
            "TSS": 4.2,
        },
        athlete_id=42,
        workout_day="2026-11-25",
    )
    assert str_payload is not None
    assert str_payload["workoutTypeValueId"] == 9
    assert str_payload["structure"] is None


def test_sync_plan_week_to_calendar_idempotent(tmp_path: Path) -> None:
    csv_path = tmp_path / "plan.csv"
    csv_path.write_text(
        "Week,Day,Sport,Code,Description,Duration,TSS\n"
        "1,Mon,Run,RUN_A,20 minutes Zone 1,20.0,13.2\n"
        "1,Wed,Strength,STR_A,25 min prehab,25.0,4.2\n",
        encoding="utf-8",
    )

    client = TrainingPeaksClient(auth_cookie="dummy", jitter_range=(1.0, 1.0))
    client._rate_limit = MagicMock()
    client.session = MagicMock()

    user_resp = MagicMock(status_code=200)
    user_resp.json.return_value = {"user": {"userId": 999}}
    cal_resp = MagicMock(status_code=200)
    cal_resp.json.return_value = [{"workoutDay": "2026-11-23T00:00:00", "title": "RUN_A"}]
    post_resp = MagicMock(status_code=201, content=b'{"workoutId": 12345}')
    post_resp.json.return_value = {"workoutId": 12345}

    client.session.get.side_effect = [user_resp, cal_resp]
    client.session.request.return_value = post_resp

    res = sync_plan_week_to_calendar(client, csv_path, week=1, start_date="2026-11-23", dry_run=False)
    assert res["athlete_id"] == 999
    assert res["skipped"] == 1
    assert res["scheduled"] == 1
    assert res["failed"] == 0


def test_library_zone_fallback_builds_structure_for_run_tb1() -> None:
    payload = build_tp_calendar_workout_payload(
        {
            "Sport": "Run",
            "Code": "RUN_TB1_BRICK_DEF",
            "Description": "Run TB1 T2 Durability Brick Run off Bike",
            "Duration_min": 30.0,
            "TSS": 34.0,
        },
        athlete_id=42,
        workout_day="2026-11-23",
    )
    assert payload is not None
    assert payload["structure"] is not None
    steps = payload["structure"]["structure"]
    assert len(steps) == 3

