from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from triplan.control import coach_history as history
from triplan.control.coach_ledger import CoachLedger, PlannedSession, PlanRevision
from triplan.io.fit_ingest import ParsedActivity


NOW = datetime(2026, 12, 17, 14, tzinfo=timezone.utc)
LATER = NOW + timedelta(hours=1)


def write(root, relative, payload):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf8")
    return path


def hrv(root, values):
    return write(root, "garmin/wellness/hrv_summaries.json", {
        "hrvSummaries": [{"calendarDate": day, "lastNightAvg": v} for day, v in values]
    })


def test_history_preview_conflicts_and_dated_wellness(tmp_path):
    db = CoachLedger(tmp_path / "history.db")
    day = "2026-12-17"
    hrv(tmp_path, [(day, 44), (day, 44), ("2026-12-15", 49),
                   ("2026-12-16", 48), ("2026-12-16", 46), ("2026-12-30", 99), (day, None)])
    write(tmp_path, "lifting/parsed_lifting_history.json", [
        {"date": day, "total_working_sets": 8, "exercises": [{"exercise": "squat"}]},
    ])
    preview = history.import_history(db, tmp_path, now=NOW)
    assert not db.path.exists()
    assert preview["changed"] == 3
    stats = preview["sources"]["wellness_hrv"]
    assert (stats["duplicates"], stats["conflicts"], stats["excluded"]) == (1, 1, 2)
    assert stats["unobserved_days"] == 1
    history.import_history(db, tmp_path, now=NOW, apply=True)
    assert not history.history_records(db, NOW - timedelta(seconds=1))
    saved = history.history_records(db, NOW)
    assert all(row["evidence"] == "reconstructed" for row in saved)
    assert len(history.history_records(db, NOW, {"lifting"})) == 1
    assert not db.reconcile(NOW)  # No invented lifting durations or loads.
    assert history.import_history(db, tmp_path, now=LATER, apply=True)["changed"] == 0
    assert history.history_records(db, LATER) == saved
    hrv(tmp_path, [(day, 47)])
    history.import_history(db, tmp_path, now=LATER + timedelta(seconds=1), apply=True)
    assert history.wellness_snapshot(db, NOW, "UTC").rmssd_today == 44
    corrected = history.wellness_snapshot(db, LATER + timedelta(seconds=2), "UTC")
    assert corrected.rmssd_today == 47
    assert corrected.rmssd_baseline_mean == 49
    stale = history.history_status(db, NOW + timedelta(days=4))
    assert stale["sources"]["wellness_hrv"]["stale"] and stale["stale_sync"]


def test_interrupted_import_rolls_back_snapshot_and_checkpoint(tmp_path):
    db = CoachLedger(tmp_path / "history.db")
    path = hrv(tmp_path, [("2026-12-17", 42)])
    history.import_history(db, tmp_path, now=NOW, apply=True)
    original = db.export()
    path.write_text("{")
    with pytest.raises(ValueError):
        history.import_history(db, tmp_path, now=LATER, apply=True)
    assert db.export() == original
    hrv(tmp_path, [("2026-12-17", 49)])
    with sqlite3.connect(db.path) as con:
        con.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON events
                    WHEN NEW.kind='sync' BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    con.close()
    with pytest.raises(sqlite3.IntegrityError):
        history.import_history(db, tmp_path, now=LATER, apply=True)
    assert db.export() == original


def test_incremental_overlap_and_timezone_changes(tmp_path, monkeypatch):
    calls = []

    def parse(path):
        calls.append(path.name)
        return ParsedActivity(path, start_time=datetime(2026, 12, 17, 1, int(path.read_text())),
                              duration_sec=1800, sport="Bike", tss=23,
                              device_name="Edge 530" if path.name == "edge.fit" else "Enduro 3")

    monkeypatch.setattr(history, "parse_fit_file", parse)
    db = CoachLedger(tmp_path / "history.db")
    write(tmp_path, "fit_files/watch.fit", 0)
    history.import_history(db, tmp_path, now=NOW, apply=True)
    assert db.reconcile(NOW)[0].activities[0].date == "2026-12-16"
    write(tmp_path, "garmin/activities/fit_files/edge.fit", 4)
    update = history.import_history(db, tmp_path, "UTC", now=LATER, apply=True)
    assert update["sources"]["fit"]["duplicates"] == 1
    assert history.history_records(db, NOW)[0]["device_name"] == "Enduro 3"
    assert history.history_records(db, LATER)[0]["device_name"] == "Edge 530"
    rows = db.reconcile(LATER)
    assert len(rows) == 1 and rows[0].activities[0].tss == 23
    assert rows[0].activities[0].date == "2026-12-17"
    assert history.import_history(db, tmp_path, now=LATER + timedelta(minutes=1), apply=True)["changed"] == 0
    assert calls == ["watch.fit", "edge.fit"]


def test_revised_fit_and_ambiguous_match(tmp_path, monkeypatch):
    db = CoachLedger(tmp_path / "history.db")
    plan = tuple(PlannedSession(name, "2026-12-17", "Run", name, 30) for name in ("am", "pm"))
    db.record_plan(PlanRevision("plan", "v1", NOW, plan))
    monkeypatch.setattr(history, "parse_fit_file", lambda path: ParsedActivity(
        path, start_time=NOW - timedelta(hours=1), duration_sec=1800, sport="Run", tss=int(path.read_text())))
    write(tmp_path, "fit_files/run.fit", 25)
    history.import_history(db, tmp_path, now=NOW, apply=True)
    write(tmp_path, "fit_files/run.fit", 28)
    history.import_history(db, tmp_path, now=LATER, apply=True)
    assert all(row.review_reason == "ambiguous_match" for row in db.reconcile(LATER))
    assert [a.tss for row in db.reconcile(NOW) for a in row.activities] == [25]
    assert [a.tss for row in db.reconcile(LATER) for a in row.activities] == [28]


def test_daily_runner_retries_and_stops(tmp_path, monkeypatch):
    from triplan.control.coach import _parser

    args = _parser().parse_args(["--ledger", str(tmp_path / "db"), "sync-history",
                                 "--daily", "--data-dir", str(tmp_path)])
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 1:
            hrv(tmp_path, [("2025-01-01", 44)])
        else:
            raise KeyboardInterrupt

    monkeypatch.setattr(history.time, "sleep", sleep)
    assert history.execute(args) == "Daily import stopped."
    assert waits == [900, 86400]
    assert len(history.history_records(CoachLedger(args.ledger), datetime.now(timezone.utc))) == 1


def test_malformed_exercises_and_unusable_sync(tmp_path):
    db = CoachLedger(tmp_path / "history.db")
    write(tmp_path, "lifting/parsed_lifting_history.json", [
        {"date": "2026-12-17", "total_working_sets": 8, "exercises": [item]}
        for item in [None, "squat", {"exercise": []}, {"best_e1rm_lbs": "abc"}, {"equipment": {}}]
    ])
    assert history.import_history(db, tmp_path, now=NOW)["sources"]["lifting"]["excluded"] == 5
    with pytest.raises(ValueError, match="No usable"):
        history.import_history(db, tmp_path, now=NOW, apply=True)
    assert not db.path.exists()
