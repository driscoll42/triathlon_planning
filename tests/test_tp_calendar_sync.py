"""Tests for TrainingPeaks calendar scheduling & plan week loading."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from triplan.io.trainingpeaks import (
    LIVE_WRITES_ENV,
    LiveWritesDisabledError,
    TrainingPeaksClient,
    build_tp_calendar_workout_payload,
    live_calendar_writes_enabled,
    load_plan_week_workouts,
    sync_plan_week_to_calendar,
)
from triplan.paths import DATA_DIR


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


PLAN_CSV = (
    "Week,Day,Sport,Code,Description,Duration,TSS\n"
    "1,Mon,Run,RUN_A,20 minutes Zone 1,20.0,13.2\n"
    "1,Wed,Strength,STR_A,25 min prehab,25.0,4.2\n"
)


def _resp(status: int, body=None, text: str = "") -> MagicMock:
    r = MagicMock(status_code=status, text=text)
    r.json.return_value = body
    r.content = b"{}" if body is not None else b""
    return r


@pytest.fixture
def plan_csv(tmp_path: Path) -> Path:
    path = tmp_path / "plan.csv"
    path.write_text(PLAN_CSV, encoding="utf-8")
    return path


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TrainingPeaksClient:
    """Client whose HTTP layer is fully mocked; no sleeping, no network."""
    monkeypatch.setattr("triplan.io.trainingpeaks.time.sleep", lambda _s: None)
    c = TrainingPeaksClient(auth_cookie="dummy-secret-cookie", jitter_range=(1.0, 1.0))
    c._rate_limit = MagicMock()
    c.session = MagicMock()
    return c


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(LIVE_WRITES_ENV, "1")


def test_dry_run_makes_no_http_calls(client: TrainingPeaksClient, plan_csv: Path) -> None:
    res = sync_plan_week_to_calendar(client, plan_csv, week=1, start_date="2026-11-23")
    assert res["dry_run"] is True
    assert len(res["payloads"]) == 2
    client.session.get.assert_not_called()
    client.session.request.assert_not_called()
    client.session.post.assert_not_called()


def test_live_gate_refuses_without_opt_in(
    client: TrainingPeaksClient, plan_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(LIVE_WRITES_ENV, raising=False)
    with pytest.raises(LiveWritesDisabledError):
        sync_plan_week_to_calendar(client, plan_csv, week=1, start_date="2026-11-23", dry_run=False)
    client.session.get.assert_not_called()
    client.session.request.assert_not_called()
    # Direct client writes are gated too (defense in depth).
    with pytest.raises(LiveWritesDisabledError):
        client.schedule_workout(1, {"title": "x"})
    # Only the exact value "1" opts in.
    monkeypatch.setenv(LIVE_WRITES_ENV, "true")
    assert not live_calendar_writes_enabled()
    client.session.request.assert_not_called()


def test_start_date_must_be_monday(plan_csv: Path) -> None:
    with pytest.raises(ValueError, match="Monday"):
        load_plan_week_workouts(plan_csv, week=1, start_date="2026-11-24")


def test_sync_idempotent_skips_existing(client: TrainingPeaksClient, plan_csv: Path, live: None) -> None:
    client.session.get.side_effect = [
        _resp(200, {"user": {"userId": 999}}),
        _resp(200, [{"workoutDay": "2026-11-23T00:00:00", "title": "RUN_A", "workoutId": 7}]),
    ]
    client.session.request.return_value = _resp(201, {"workoutId": 12345})
    res = sync_plan_week_to_calendar(client, plan_csv, week=1, start_date="2026-11-23", dry_run=False)
    assert res["athlete_id"] == 999
    assert (res["skipped"], res["scheduled"], res["failed"]) == (1, 1, 0)
    assert client.session.request.call_count == 1
    assert client.session.request.call_args.args[0] == "POST"


def test_force_updates_existing_but_never_completed(
    client: TrainingPeaksClient, plan_csv: Path, live: None
) -> None:
    client.session.get.return_value = _resp(
        200,
        [
            {"workoutDay": "2026-11-23T00:00:00", "title": "RUN_A", "workoutId": 7},
            {"workoutDay": "2026-11-25T00:00:00", "title": "STR_A", "workoutId": 8, "completed": True},
        ],
    )
    client.session.request.return_value = _resp(200, {"workoutId": 7})
    res = sync_plan_week_to_calendar(
        client, plan_csv, week=1, start_date="2026-11-23", athlete_id=5, dry_run=False, force=True
    )
    assert (res["scheduled"], res["skipped"], res["failed"]) == (1, 1, 0)
    method, url = client.session.request.call_args.args[:2]
    assert method == "PUT" and url.endswith("/athletes/5/workouts/7")


def test_429_backoff_then_success(client: TrainingPeaksClient, live: None, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("triplan.io.trainingpeaks.time.sleep", sleeps.append)
    client.session.request.side_effect = [_resp(429, text="slow down"), _resp(429), _resp(201, {"workoutId": 1})]
    ok, msg = client.schedule_workout(5, {"title": "RUN_A"})
    assert ok and "workoutId: 1" in msg
    assert sleeps == [1.0, 2.0]
    assert client._rate_limit.call_count == 3  # jitter applied on every attempt


def test_429_backoff_on_reads(client: TrainingPeaksClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("triplan.io.trainingpeaks.time.sleep", sleeps.append)
    client.session.get.side_effect = [_resp(429), _resp(200, [{"title": "A"}])]
    ok, items = client.get_calendar_workouts(5, "2026-11-23", "2026-11-29")
    assert ok and items == [{"title": "A"}]
    assert sleeps == [1.0]
    assert client._rate_limit.call_count == 2


def test_partial_failure_is_reported(client: TrainingPeaksClient, plan_csv: Path, live: None) -> None:
    client.session.get.return_value = _resp(200, [])
    client.session.request.side_effect = [_resp(400, text="bad payload"), _resp(201, {"workoutId": 2})]
    res = sync_plan_week_to_calendar(client, plan_csv, week=1, start_date="2026-11-23", athlete_id=5, dry_run=False)
    assert (res["scheduled"], res["failed"]) == (1, 1)
    assert [r["status"] for r in res["results"]] == ["FAIL", "OK"]
    assert "HTTP 400" in res["results"][0]["detail"]


def test_auth_failure_aborts_remaining(client: TrainingPeaksClient, plan_csv: Path, live: None) -> None:
    client.session.get.return_value = _resp(200, [])
    client.session.request.return_value = _resp(401, text="unauthorized")
    res = sync_plan_week_to_calendar(client, plan_csv, week=1, start_date="2026-11-23", athlete_id=5, dry_run=False)
    assert client.session.request.call_count == 1
    assert (res["failed"], res["not_attempted"], res["aborted_auth"]) == (1, 1, True)


def test_duplicate_day_title_in_plan_not_double_scheduled(
    client: TrainingPeaksClient, tmp_path: Path, live: None
) -> None:
    path = tmp_path / "dup.csv"
    path.write_text(
        "Week,Day,Sport,Code,Description,Duration,TSS\n"
        "1,Mon,Run,RUN_A,20 minutes Zone 1,20.0,13.2\n"
        "1,Mon,Run,RUN_A,20 minutes Zone 1,20.0,13.2\n",
        encoding="utf-8",
    )
    client.session.get.return_value = _resp(200, [])
    client.session.request.return_value = _resp(201, {"workoutId": 3})
    res = sync_plan_week_to_calendar(client, path, week=1, start_date="2026-11-23", athlete_id=5, dry_run=False)
    assert (res["scheduled"], res["skipped"]) == (1, 1)


def test_nan_cells_yield_valid_json_payload() -> None:
    payload = build_tp_calendar_workout_payload(
        {"Sport": "Run", "Code": "R", "Description": float("nan"), "Duration_min": float("nan"), "TSS": float("nan")},
        athlete_id=1,
        workout_day="2026-11-23",
    )
    assert payload is not None
    assert payload["description"] == "" and payload["tssPlanned"] is None and payload["totalTimePlanned"] is None
    json.dumps(payload, allow_nan=False)


def test_cli_push_refused_without_opt_in(
    plan_csv: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "sync_plan_to_tp", Path(__file__).resolve().parent.parent / "scripts" / "sync_plan_to_tp.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.delenv(LIVE_WRITES_ENV, raising=False)
    monkeypatch.setenv("TP_AUTH_COOKIE", "dummy-secret-cookie")
    monkeypatch.setattr(sys, "argv", ["x", "--plan", str(plan_csv), "--start-date", "2026-11-23", "--push"])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert LIVE_WRITES_ENV in err and "dummy-secret-cookie" not in err


def test_cli_default_is_dry_run(plan_csv: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "sync_plan_to_tp", Path(__file__).resolve().parent.parent / "scripts" / "sync_plan_to_tp.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(sys, "argv", ["x", "--plan", str(plan_csv), "--start-date", "2026-11-23"])
    mod.main()
    assert json.loads(capsys.readouterr().out)["dry_run"] is True


@pytest.mark.skipif(
    not (DATA_DIR / "workout_library.csv").is_file(), reason="gitignored data/workout_library.csv absent"
)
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

