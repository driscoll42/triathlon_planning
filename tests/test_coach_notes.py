from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from triplan.control.coach import build_report, render
from triplan.control.coach_ledger import CoachLedger, PlannedSession, PlanRevision, SessionOutcome
from triplan.control.coach_notes import strength_steps
from triplan.control.coach_web import render_page


def test_split_only_top_level():
    rows = strength_steps("Warm-up, Squat (3 x 3 @ 87.5% 1RM, heavy lift), Dead Bugs (3 x 8/side) w/ 90s rest, cooldown.")
    assert len(rows) == 4
    assert rows[1]["dose"] == "3 × 3 @ 87.5% 1RM, heavy lift"
    assert rows[2]["dose"] == "3 × 8/side w/ 90s rest"
    assert strength_steps("Squat (3 x 3, warm-up") == []
    assert strength_steps("Unstructured") == []


def test_strength_demo_and_hold(tmp_path):
    now = datetime(2026, 12, 19, 13, tzinfo=timezone.utc)
    description = ("8 min warm-up, Bench Press (2 x 8 @ 60-65% 1RM), Row (2 x 8), DB Press (2 x 10), "
                   "DB Row (2 x 10/arm), Suitcase Carry (2 x 40m/side), Pallof Press (3 x 10/side), "
                   "Dead Bugs (3 x 8/side) w/ 90s rest, 5 min cooldown <script>.")
    sessions = tuple(PlannedSession(str(d), f"2026-12-{d}", "strength", "STR_SM1_CORE", 40, description)
                     for d in (12, 19))
    ledger = CoachLedger(tmp_path / "review.db")
    plan = PlanRevision("demo", "rev", now - timedelta(days=8), sessions)
    ledger.record_plan(plan)
    ledger.record_outcome(SessionOutcome("12", "2026-12-12", "UTC", now, status="completed", effort=6))
    report = build_report(ledger, now, "UTC")
    page = BeautifulSoup(render_page(report, plan, "demo"), "html.parser")
    assert len(page.select(".lifts li:not(.instruction)")) == 7
    assert "resist rotation" in page.select_one(".focus").text
    assert "effort 6/10" in page.text
    assert not page.find("script")
    assert report["sessions"][0]["steps"] == description
    assert "2 × 40m/side" in render(report)
    assert "Selection reason from plan · unknown" in render(report)
    ledger.record_control("pause", available_at=now, reason="test")
    held = build_report(ledger, now, "UTC")
    assert held["sessions"][0]["coaching_note"] == ""
    assert "resist rotation" not in render_page(held, plan, "demo")
