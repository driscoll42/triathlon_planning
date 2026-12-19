from datetime import datetime, timedelta, timezone
import json
import socket

import pytest

from triplan.control.actuals import CompletedActivity
from triplan.control.coach import build_report, main, render
from triplan.control.coach_ledger import CheckIn, CoachLedger, SessionOutcome
from triplan.control.coach_pilot import interact
from triplan.io.garmin_wellness import WellnessSnapshot


ZONE = "America/Chicago"
NOW = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)


@pytest.fixture
def ledger(tmp_path):
    csv = tmp_path / "plan.csv"
    csv.write_text("Session_ID,Date,Sport,Code,Duration_min,Description,Anchor\n"
                   "s1,2026-12-16,Swim,S1,30,Drills,\n"
                   "r2,2026-12-17,Run,R2,40,Easy run,\n"
                   "b3,2026-12-19,Bike,B3,90,Long ride,true\n"
                   "off,2026-12-20,Rest,REST,0,,\n")
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    ledger.import_plan_csv(csv, plan_id="winter", first_date=None, timezone=ZONE, available_at=NOW - timedelta(days=4))
    return ledger


def test_asof_smoke_readonly(ledger, capsys, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("unexpected network"))
    before = ledger.path.read_bytes()
    for view in ("today", "week"):
        command = ["--ledger", str(ledger.path), view, "--as-of", "2026-12-17"]
        main(command + ["--json"])
        report = json.loads(capsys.readouterr().out)
        assert report["plan_id"] == "winter"
        assert report["unresolved"] == [{"id": "s1", "date": "2026-12-16", "code": "S1", "minutes": 30,
                                         "sport": "swim", "reason": None, "status": "unknown", "steps": "Drills"}]
        assert report["upcoming_anchors"][0]["id"] == "b3"
        assert report["alpha_d"] is None and report["check_in"] is None
        main(command)
        assert capsys.readouterr().out.strip() == render(report)
    assert ledger.path.read_bytes() == before


def test_late_activity_and_hold(ledger):
    original = build_report(ledger, NOW, ZONE)
    later = NOW + timedelta(hours=1)
    ledger.record_actual(CompletedActivity("x", "2026-12-16", "Swim", 25, tss=22, zones7_min={"Z2": 25}),
                         available_at=later, timezone=ZONE)
    ledger.record_check_in(CheckIn("2026-12-17", ZONE, later, illness=True))
    assert original == build_report(ledger, NOW, ZONE)
    report = build_report(ledger, later, ZONE)
    assert not report["unresolved"] and "paused" in report["action"]
    for window in report["history"].values():
        assert window["sport"]["swim"]["shortened"] == 1
        assert window["zone_min"]["Z2"] == 25
        assert window["logged_peaks"]["peak_48h_tss"] == 22


def test_readiness_stale_and_current(ledger):
    ledger.record_outcome(SessionOutcome("s1", "2026-12-16", ZONE, NOW, status="confirmed_missed"))
    w = WellnessSnapshot("2026-12-16", 30, 50, 5, 60, 50, 2, 75, .72)
    assert build_report(ledger, NOW, ZONE, wellness=w)["alpha_d"] is None
    w.date = "2026-12-17"
    assert "reduces" in build_report(ledger, NOW, ZONE, wellness=w)["action"]


def test_no_plan_does_not_create_ledger(tmp_path):
    empty = CoachLedger(tmp_path / "missing")
    assert "Import" in build_report(empty, NOW, ZONE)["action"]
    assert not empty.path.exists()


def test_pilot_cancel(tmp_path, monkeypatch):
    ledger = CoachLedger(tmp_path / "ledger.sqlite3")
    answers = iter(["w", "r", "c", "3", "n", "", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert interact(build_report(ledger, NOW, ZONE), ledger) == "Cancelled."
    assert not ledger.path.exists()


@pytest.mark.parametrize("case, expected", [
    ("missing_plan", "Import a dated plan"), ("gap", "No session recorded"),
    ("rest", "Scheduled rest"), ("unknown", "Reconcile missing"),
    ("ready", "Review today's scheduled"), ("low", "Review today's workload"),
    ("done", "Today's sessions are accounted"), ("pain", "Review the reported concern"),
    ("illness", "Review the reported concern"), ("break", "before resuming"),
])
def test_ten_paired_morning_paths(case, expected, tmp_path, capsys, monkeypatch):
    # Functional equivalence only. Automation cannot measure athlete completion time.
    ledger = CoachLedger(tmp_path / "test.db")
    day = "2026-12-17"
    csv = tmp_path / "test.csv"
    when = {"unknown": "2026-12-16", "gap": "2026-12-18"}.get(case, day)
    session = "Rest,REST,0" if case == "rest" else "Bike,B,45"
    csv.write_text(f"Session_ID,Date,Sport,Code,Duration_min\ns,{when},{session}\n")
    if case != "missing_plan":
        ledger.import_plan_csv(csv, plan_id="pilot", timezone=ZONE, available_at=NOW)
    if case == "break":
        ledger.record_control("break", available_at=NOW, reason="break")
    if case in ("pain", "illness"):
        ledger.record_check_in(CheckIn(day, ZONE, NOW, illness=case == "illness",
                                       pain_site="ankle" if case == "pain" else None))
    if case == "done":
        ledger.record_outcome(SessionOutcome("s", day, ZONE, NOW, status="completed"))
    w = WellnessSnapshot(day, 40, 50, 5, 60, 50, 2, 75, .7 if case == "low" else 1.)
    report = build_report(ledger, NOW, ZONE, wellness=w)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    def interactive():
        interact(report, ledger)
        return capsys.readouterr().out.strip()
    pair = (interactive, lambda: render(report))
    if sum(map(ord, case)) % 2:
        pair = pair[::-1]
    a, b = (f() for f in pair)
    assert a == b and expected in a


def test_import_fit_utc_midnight_and_duplicate(tmp_path, monkeypatch, capsys):
    from triplan.io.fit_ingest import ParsedActivity
    path = tmp_path / "sample.fit"
    path.write_bytes(b"fixture")
    ledger = CoachLedger(tmp_path / "ledger.db")
    parsed = ParsedActivity(path, start_time=datetime(2025, 1, 2, 2), sport="Run", duration_sec=1800)
    monkeypatch.setattr("triplan.io.fit_ingest.parse_fit_file", lambda path: parsed)
    for _ in range(2):
        main(["--ledger", str(ledger.path), "import-fit", str(path)])
        assert json.loads(capsys.readouterr().out)["local_date"] == "2025-01-01"
    assert len(ledger.export()["events"]) == 1
