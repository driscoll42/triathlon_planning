"""Opt-in terminal review pilot. All writes require an explicit local confirmation."""

from datetime import datetime, timezone
from time import perf_counter
from zoneinfo import ZoneInfo

from triplan.control.coach_ledger import CheckIn
from triplan.io.garmin_wellness import WellnessSnapshot


def interact(report, ledger):
    from triplan.control.coach import build_report, render

    start = perf_counter()
    zone = report["timezone"]
    wellness = WellnessSnapshot(**report["wellness"]) if report["wellness"] else None
    while True:
        print(render(report))
        key = input("[T]oday  [W]eek  [R]eview  [C]heck in  [Enter] exit > ").lower().strip()
        if not key:
            return "Closed without edits."
        if key in ("t", "w", "r"):
            report = build_report(ledger, datetime.fromisoformat(report["as_of"]), zone,
                                  {"t": "today", "w": "week", "r": "review"}[key], wellness)
            continue
        if key != "c":
            continue
        stress = input("Stress 1–5 or blank > ").strip()
        illness = input("Feeling ill? y/n or blank > ").strip().lower()
        pain = input("Pain site or blank > ").strip()
        severity = input("Severity 0–10 or blank > ").strip() if pain else ""
        if illness not in ("y", "n", "") or not any((stress, illness, pain)):
            raise ValueError("Incomplete check-in. Nothing saved.")
        prompt = "Replace current check-in" if report["check_in"] else "Save check-in"
        if input(f"{prompt} locally? y/N > ").strip().lower() != "y":
            return "Cancelled."
        now = datetime.now(timezone.utc)
        if now.astimezone(ZoneInfo(zone)).date().isoformat() != report["date"]:
            raise ValueError("Date changed. Reopen today's report.")
        ledger.record_check_in(CheckIn(report["date"], zone, now, stress=int(stress) if stress else None,
                                      illness={"y": True, "n": False}.get(illness), pain_site=pain or None,
                                      pain_severity=int(severity) if severity else None, observed_at=now))
        updated = build_report(ledger, now, zone, report["view"], wellness)
        return f"Saved in {perf_counter() - start:.1f} seconds.\n{render(updated)}"
