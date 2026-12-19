from datetime import datetime, timedelta, timezone

import pytest

from triplan.control.actuals import ActualsStore, CompletedActivity
from triplan.control.coach_ledger import (
    CheckIn,
    CoachLedger,
    PlannedSession,
    PlanRevision,
    SessionOutcome,
    read_plan_csv,
)


DAY = "2026-11-01"
ZONE = "America/Chicago"
BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)
AFTER = BASE + timedelta(hours=22)


def session(id_, sport="run", minutes=30, **kwargs):
    return PlannedSession(id_, DAY, sport, id_, minutes, **kwargs)


def plan(ledger, *sessions, revision="r1", available_at=BASE):
    ledger.record_plan(PlanRevision("season", revision, available_at, sessions))


def activity(id_, sport="run", minutes=30, **kwargs):
    return CompletedActivity(id_, DAY, sport, minutes, **kwargs)


def test_import_replay_and_corrected_upload(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    actuals = ActualsStore()
    actuals.record(activity("upload", minutes=23))
    plan(ledger, session("run"), session("swim", "swim"), session("REST", "rest", 0))
    ledger.import_actuals(actuals, available_at=AFTER, timezone=ZONE)
    assert [row.status for row in ledger.reconcile(AFTER)] == ["shortened", "unknown", "rest"]
    baseline = ledger.export()
    ledger.import_actuals(actuals, available_at=AFTER + timedelta(minutes=1), timezone=ZONE)
    assert ledger.export() == baseline

    later = AFTER + timedelta(hours=1)
    actuals.record(activity("upload", minutes=30))
    ledger.import_actuals(actuals, available_at=later, timezone=ZONE)
    assert ledger.reconcile(AFTER)[0].status == "shortened"
    assert ledger.reconcile(later)[0].status == "completed"
    assert len(actuals.all()) == 1


def test_explicit_links_resolve_same_sport_double_session(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    plan(ledger, session("first"), session("second"))
    for id_ in ("one", "two"):
        ledger.record_actual(activity(id_), timezone=ZONE, available_at=AFTER)
    assert [row.status for row in ledger.reconcile(AFTER)] == ["unknown"] * 4
    assert {row.review_reason for row in ledger.reconcile(AFTER)} == {"ambiguous_match"}

    revised = AFTER + timedelta(minutes=1)
    ledger.record_actual(activity("one"), timezone=ZONE, available_at=revised, session_id="second")
    assert [row.activities[0].activity_id for row in ledger.reconcile(revised)] == ["two", "one"]


def test_brick_partial_split_and_unplanned_activity(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    plan(ledger, session("brick", "brick", 60, brick_run_min=15))
    ledger.record_actual(activity("bike", "bike", 45), timezone=ZONE, available_at=AFTER)
    assert ledger.reconcile(AFTER)[0].review_reason == "brick_leg_missing"
    ledger.record_actual(activity("unplanned", "swim"), timezone=ZONE, available_at=AFTER)
    ledger.record_actual(activity("run", "run", 14), timezone=ZONE, available_at=AFTER)
    brick, swim = ledger.reconcile(AFTER)
    assert brick.status == "completed"
    assert [item.sport for item in brick.activities] == ["bike", "run"]
    assert swim.status == "unplanned"


def test_duplicate_timed_rides_stay_unresolved(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    plan(ledger, session("bike", "bike", 45, start_at="2026-11-01T12:00:00Z"))
    for id_, time in (("trainer", "12:00:00"), ("watch", "12:04:30")):
        ledger.record_actual(
            activity(id_, "bike", 45), timezone=ZONE, available_at=AFTER,
            start_at=f"{DAY}T{time}Z",
        )
    result = ledger.reconcile(AFTER)
    assert [item.status for item in result] == ["unknown"] * 3
    assert {item.review_reason for item in result} == {"possible_duplicate_ride"}


def test_dst_offsets_and_travel_use_original_local_date(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    with pytest.raises(ValueError, match="explicit UTC offset"):
        session("ambiguous", start_at=f"{DAY}T01:30:00")
    plan(
        ledger, session("morning", start_at=f"{DAY}T01:30:00-05:00"),
        session("later", start_at=f"{DAY}T09:00:00-06:00"),
    )
    ledger.record_actual(
        activity("travel"), timezone="America/Denver", available_at=AFTER,
        start_at=f"{DAY}T01:30:00-06:00",
    )
    assert [row.status for row in ledger.reconcile(AFTER)] == ["completed", "unknown"]
    with pytest.raises(ValueError, match="local training date"):
        ledger.record_actual(
            activity("wrong_date"), timezone="America/Denver", available_at=AFTER,
            start_at=f"{DAY}T01:30:00Z",
        )


def test_feedback_preserves_missing_history_and_can_be_purged(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    ledger = CoachLedger(path)
    assert ledger.check_in(DAY, AFTER) is None
    assert ledger.export()["events"] == []
    assert not path.exists()
    plan(ledger, session("swim", "swim"))
    ledger.record_check_in(CheckIn(DAY, ZONE, BASE))
    ledger.record_check_in(CheckIn(DAY, ZONE, AFTER, pain_site="knee", stress=1))
    earlier = ledger.check_in(DAY, BASE)
    assert earlier.stress is None and earlier.illness is None and not earlier.requires_review
    assert ledger.check_in(DAY, AFTER).requires_review
    with pytest.raises(ValueError, match="between 1 and 5"):
        ledger.record_check_in(CheckIn(DAY, ZONE, AFTER, stress=6))
    ledger.record_outcome(SessionOutcome(
        "swim", DAY, ZONE, AFTER, completion_reason="pool closed", status="confirmed_missed",
    ))
    assert ledger.reconcile(BASE)[0].status == "unknown"
    assert ledger.reconcile(AFTER)[0].status == "confirmed_missed"
    assert ledger.delete_check_in(DAY) == 2
    assert ledger.delete_outcome("swim") == 1
    assert ledger.check_in(DAY, AFTER) is None
    assert ledger.reconcile(AFTER)[0].status == "unknown"


def test_csv_revision_preserves_explicit_ids_and_legacy_rows(tmp_path):
    path = tmp_path / "plan.csv"
    path.write_text("Week,Day,Code,Sport,Duration,Session_ID\n1,Sun,RUN,Run,30,provided\n")
    options = dict(plan_id="season", available_at=BASE, timezone=ZONE, first_date="2026-10-26")
    first = read_plan_csv(path, **options)
    assert first.sessions[0].local_date == DAY
    assert first.sessions[0].session_id == "provided"
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    ledger.record_plan(first)
    path.write_text("Week,Day,Code,Sport,Duration,Session_ID\n1,Sun,RUN,Run,40,provided\n")
    second = read_plan_csv(path, **{**options, "available_at": AFTER})
    ledger.record_plan(second)
    assert ledger.get_plan(BASE) == first
    assert ledger.get_plan(AFTER) == second
    with pytest.raises(ValueError, match="revision ID"):
        ledger.record_plan(PlanRevision("season", first.revision_id, AFTER, second.sessions))


def test_pause_switch_review_resume_and_undo_are_dated(tmp_path):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    plan(ledger, session("first"))
    plan(ledger, session("second"), revision="r2", available_at=BASE + timedelta(minutes=1))
    times = [AFTER + timedelta(minutes=i) for i in range(10)]
    ledger.record_control("pause", available_at=times[0], until=times[1], reason="travel")
    first_events = ledger.export()
    ledger.record_control("pause", available_at=times[0], until=times[1], reason="travel")
    assert ledger.export() == first_events
    assert ledger.control_state(times[0])["paused"]
    assert not ledger.control_state(times[1])["paused"]
    assert ledger.control_state(times[1])["needs_review"]
    ledger.record_control("break", available_at=times[2], reason="unavailable")
    ledger.record_control("switch", available_at=times[3], reason="return", revision_id="r1")
    assert ledger.get_plan(times[3]).revision_id == "r1"
    with pytest.raises(ValueError, match="fresh review"):
        ledger.record_control("resume", available_at=times[4], reason="return", revision_id="r1")
    ledger.record_control("review", available_at=times[4], reason="reviewed", revision_id="r1")
    ledger.record_control("resume", available_at=times[5], reason="return", revision_id="r1")
    assert not ledger.control_state(times[5])["paused"]
    ledger.record_control("undo", available_at=times[6], reason="change of plans")
    assert ledger.control_state(times[6])["paused"]
    assert ledger.control_state(times[6])["needs_review"]
    assert ledger.get_plan(times[2]).revision_id == "r2"
