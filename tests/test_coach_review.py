from datetime import date, datetime, timedelta, timezone

import pytest

from triplan.control.actuals import CompletedActivity
from triplan.control.coach import build_report, render
from triplan.control.coach_ledger import CoachLedger, CheckIn, SessionOutcome
from triplan.control.coach_review import trends


ZONE = "America/Chicago"
# Late Monday in Chicago and Tuesday UTC.
NOW = datetime(2026, 12, 22, 4, tzinfo=timezone.utc)


def test_week_boundary_missing_upload_and_plan_provenance(tmp_path):
    plan = tmp_path / "schedule.csv"
    plan.write_text("Session_ID,Date,Sport,Code,Duration_min,Phase,Race,Purpose,Constraints,Selection_reason\n"
                    "a,2026-12-15,Run,R,45,Base,,,,\n"
                    "b,2026-12-20,Bike,B,60,Base,,,,\n"
                    "c,2026-12-21,Swim,S,20,Taper,,Skills,Pool,Technique day\n"
                    "d,2026-12-26,Run,5K,30,Taper,true,,,\n")
    ledger = CoachLedger(tmp_path / "ledger.db")
    before = NOW - timedelta(days=7)
    ledger.import_plan_csv(plan, plan_id="base", timezone=ZONE, available_at=before)
    ledger.record_actual(CompletedActivity("bike", "2026-12-20", "Bike", 40),
                         timezone=ZONE, available_at=NOW)
    ledger.record_outcome(SessionOutcome("b", "2026-12-20", ZONE, NOW, effort=6, override="shortened"))
    ledger.record_check_in(CheckIn("2026-12-15", ZONE, before + timedelta(days=1), stress=3))
    report = build_report(ledger, NOW, ZONE, "review")
    weekly = report["monday"]
    assert weekly["counts"] == {"shortened": 1, "unknown": 1}
    assert weekly["week_start"] == "2026-12-21" and weekly["plan_gap_days"] == 5
    assert weekly["priorities"] == ["2026-12-26 race · 5K"]
    text = render(report)
    for token in ("override shortened", "Skills", "Pool", "Technique day", "Selection reason from plan · unknown",
                  "stress (1–5) 3", "effort (0–10) 6", "Trailing 84 days"):
        assert token in text
    ledger.record_actual(CompletedActivity("run", "2026-12-15", "Run", 45),
                         timezone=ZONE, available_at=NOW + timedelta(seconds=1))
    assert report == build_report(ledger, NOW, ZONE, "review")


def test_position_specific_manual_dates(tmp_path):
    ledger = CoachLedger(tmp_path / "private.db")
    for position, day in (("aero", 19), ("upright", 20), ("aero", 1)):
        ledger.record_test("bike", position, "mlss", date(2026, 12, day), ZONE, NOW)
    for params in (("run", "running", "mlss"), ("run", "aero", "two-point"), ("bike", "aero", "ramp")):
        with pytest.raises(ValueError):
            ledger.record_test(*params, date(2026, 12, 20), ZONE, NOW)
    with pytest.raises(ValueError):
        ledger.record_test("bike", "aero", "mlss", date(2026, 12, 22), ZONE, NOW)
    assert build_report(ledger, NOW, ZONE, "review")["trends"]["test_age_days"] == {
        "bike/aero": 2, "bike/upright": 1}
    assert build_report(ledger, NOW - timedelta(seconds=1), ZONE, "review")["trends"]["test_age_days"] == {}


def test_distinct_recorders_and_missing_measurements():
    fit = dict(kind="fit", sport="Run", device_name="watch", has_stryd_power=True, avg_power=150,
               duration_min=35, efficiency_factor=1.2, decoupling_pct=0.0, date="2026-12-01")
    lift = dict(kind="lifting", exercises=[dict(exercise="Squat", equipment="Barbell", best_e1rm_lbs=155)],
                date="2026-12-01")
    later = "2026-12-02"
    data = [fit, dict(fit, date=later), dict(fit, date=later, device_name="different"),
            dict(fit, date=later, avg_power=200), dict(fit, date=later, has_stryd_power=False),
            dict(fit, date=later, duplicate=True), dict(fit, date="2027-01-01"),
            lift, dict(lift, date=later)]
    result = trends(data, [], date(2026, 12, 21))
    assert result["eligible"] == {"run": 4, "lifting": 2}
    assert {item["unit"] for item in result["series"]} == {"W/bpm", "%", "lb"}
    assert len(result["series"]) == 3
    assert "Multiple recorders" in str(result["lines"])
    assert result["interpretation"] is result["retest_prompt"] is None
