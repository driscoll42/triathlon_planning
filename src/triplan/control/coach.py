"""Read-only coach views and explicit local evidence entry (PRD-004)."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from triplan.control.actuals import ActualsStore, CompletedActivity
from triplan.control import coach_history, coach_notes, coach_review
from triplan.control.coach_ledger import CheckIn, CoachLedger, SessionOutcome
from triplan.io.garmin_wellness import compute_wellness_snapshot
from triplan.io.workout_review import _rolling_48h_peaks
from triplan.paths import DATA_DIR
from triplan.physiology.athlete_profile import CURRENT_ATHLETE


def _summary(rows, today, days):
    """Trailing complete local days. Absent uploads are never rest days."""
    first = (today - timedelta(days=days)).isoformat()
    end = today.isoformat()
    sports = defaultdict(Counter)
    zones = Counter()
    daily = defaultdict(Counter)
    planned, unknown, activities, overrides = set(), set(), {}, Counter()
    for row in rows:
        s = row.session
        if s and first <= s.local_date < end:
            planned.add(s.local_date)
            sports[s.sport][row.status] += 1
            sports[s.sport]["planned_min"] += s.duration_min
            if row.outcome and row.outcome.override:
                overrides[row.outcome.override] += 1
            if row.status == "unknown" or row.review_reason:
                unknown.add(s.local_date)
        for a in row.activities:
            if row.review_reason == "possible_duplicate_ride":
                continue
            if first <= a.date < end:
                activities[a.activity_id] = a
    for a in activities.values():
        sport = sports[a.sport.lower()]
        sport["logged_min"] += a.duration_min
        sport["activities"] += 1
        sport["tss"] += a.tss
        zones.update(a.zones7_min)
        daily[a.date].update(tss=0 if a.sport.lower() in {"strength", "lifting"} else a.tss,
                             mech_strain=a.mechanical_strain, ans_cost=a.ans_cost)
    peaks = _rolling_48h_peaks(daily) if daily else {}
    caps = {"peak_48h_tss": CURRENT_ATHLETE.max_48h_aerobic_tss,
            "peak_48h_mech_strain": CURRENT_ATHLETE.max_48h_mech_strain,
            "peak_48h_ans_cost": CURRENT_ATHLETE.max_48h_ans_cost}
    return {"first_day": first, "planned_days": len(planned), "logged_days": len(daily),
            "unresolved_days": sorted(unknown), "sport": dict(sports),
            "zone_min": dict(zones) if sum(zones.values()) else None,
            "logged_peaks": peaks or None,
            "logged_margin": {k: round(caps[k] - v, 1) for k, v in peaks.items()} or None,
            "reported_overrides": dict(overrides), "interventions": None}


def current_wellness(ledger, now, zone):
    snapshot = coach_history.wellness_snapshot(ledger, now, zone)
    if snapshot is not None:
        return snapshot
    return compute_wellness_snapshot(now.astimezone(ZoneInfo(zone)).date().isoformat())


def build_report(ledger, as_of, zone, view="today", wellness=None):
    if as_of.utcoffset() is None:
        raise ValueError("An offset-aware decision time is required")
    today = as_of.astimezone(ZoneInfo(zone)).date()
    day = today.isoformat()
    if wellness is None:
        wellness = coach_history.wellness_snapshot(ledger, as_of, zone)
    plan = ledger.get_plan(as_of)
    rows = ledger.reconcile(as_of, plan)
    check = ledger.check_in(day, as_of)
    control = ledger.control_state(as_of)
    on_hold = control["paused"] or control["needs_review"] or (check and check.requires_review)
    sessions, unresolved, anchors, observations, prior = [], [], [], [], []
    for row in rows:
        s = row.session
        for a, stamp in zip(row.activities, row.activity_available_at):
            if (today - timedelta(days=84)).isoformat() <= a.date <= day:
                observations.append({"activity_id": a.activity_id, "date": a.date, "available_at": stamp,
                                     "sport": a.sport, "minutes": a.duration_min, "status": row.status,
                                     "session_id": s.session_id if s else None, "tss": a.tss,
                                     "source": a.source, "review_reason": row.review_reason})
            if not s and row.review_reason:
                unresolved.append({"date": a.date, "code": a.sport, "id": a.activity_id,
                                   "reason": row.review_reason})
        if not s:
            continue
        item = {"id": s.session_id, "date": s.local_date, "sport": s.sport,
                "code": s.code, "minutes": s.duration_min, "steps": s.description or None,
                "status": row.status, "reason": row.review_reason}
        if (today - timedelta(days=7)).isoformat() <= s.local_date < day:
            prior.append({**item, **coach_notes.session_notes(row, rows, on_hold),
                          "outcome": asdict(row.outcome) if row.outcome else None,
                          "explanation": coach_review.explanation(row, plan.revision_id)})
        if day <= s.local_date <= (today + timedelta(days=6)).isoformat():
            sessions.append({**item, **coach_notes.session_notes(row, rows, on_hold),
                             "outcome": asdict(row.outcome) if row.outcome else None,
                             "explanation": coach_review.explanation(row, plan.revision_id)})
        if s.anchor and s.local_date >= day:
            anchors.append(item)
        if (s.local_date < day and row.status == "unknown") or (s.local_date <= day and row.review_reason):
            unresolved.append(item)
    sessions.sort(key=lambda x: (x["date"], x["id"]))
    current = [s for s in sessions if s["date"] == day]
    alpha = None
    if wellness and wellness.date == day and wellness.rmssd_today is not None and wellness.rmssd_baseline_mean is not None:
        alpha = wellness.alpha_d
    if control["paused"] or control["needs_review"]:
        action = "Suggestions paused. Review the current plan before resuming."
    elif check and check.requires_review:
        action = "Suggestions paused. Review the reported concern before training."
    elif not plan:
        action = "Import a dated plan to see today's sessions."
    elif unresolved:
        action = "Reconcile missing or ambiguous activity records before adjusting the plan."
    elif not current:
        action = "No session recorded for this date. Check plan coverage."
    elif all(s["status"] == "rest" for s in current):
        action = "Scheduled rest day."
    elif all(s["status"] != "unknown" for s in current):
        action = "Today's sessions are accounted for. Review outcomes."
    elif alpha is not None and alpha < 0.95:
        action = "Review today's workload. The existing readiness rule reduces available time."
    else:
        action = "Review today's scheduled sessions. No changes proposed."
    if not plan:
        next_check = "Confirm the plan's first local date before import."
    elif control["paused"] or control["needs_review"] or (check and check.requires_review):
        next_check = "Review the hold before any changes."
    elif unresolved:
        next_check = "Recheck after reconciliation."
    elif not current or all(s["status"] != "unknown" for s in current):
        next_check = "Review the next scheduled day."
    else:
        next_check = "Record effort and outcome after training."
    history = {str(n): _summary(rows, today, n) for n in (7, 30, 84)}
    extra = {}
    if view == "review":
        events = ledger._events(as_of)
        extra["monday"] = coach_review.monday_review(rows, today, events, zone, history)
        records = coach_history.history_records(ledger, as_of, {"fit", "lifting"})
        extra["trends"] = coach_review.trends(records, events, today)
    return {**extra, "schema_version": 1, "view": view, "as_of": as_of.isoformat(), "timezone": zone,
            "date": day, "plan_id": plan.plan_id if plan else None,
            "revision": plan.revision_id if plan else None, "action": action,
            "check_in": asdict(check) if check else None, "alpha_d": alpha,
            "wellness": asdict(wellness) if wellness and wellness.date == day else None,
            "control": control, "observations": observations, "prior_week": prior,
            "sessions": current if view == "today" else sessions,
            "unresolved": unresolved, "upcoming_anchors": anchors,
            "history": history,
            "limitations": "Logged loads only. Missing uploads can overstate margins. "
                           "Historical adherence uses the selected plan revision.",
            "next_check": next_check}


def render(report):
    lines = [f"{report['date']}  {report['view'].upper()}  {report['plan_id'] or 'No plan'} "
             f"({report['revision'] or 'no revision'})", report["action"],
             "Check-in " + ("recorded" if report["check_in"] else "missing"),
             f"Readiness {report['alpha_d'] if report['alpha_d'] is not None else 'unavailable'}"]
    for s in report["sessions"]:
        lines.append(f"{s['date']}  {s['sport']}  {s['code']}  {s['minutes']:g} min  "
                     f"{s['status']}  [{s['id']}]")
        if s["focus"]:
            lines.append(s["focus"])
        if s["coaching_note"]:
            lines.append("Workout focus · " + s["coaching_note"])
        lines.extend(s["context"])
        if s["strength_steps"]:
            for step in s["strength_steps"]:
                lines.append("  • " + step["name"] + ("  " + step["dose"] if step["dose"] else ""))
        elif s["steps"]:
            lines.append(s["steps"])
        lines.extend("  " + line for line in s["explanation"])
    for s in report["unresolved"]:
        lines.append(f"Review {s['date']} {s['code']} [{s['id']}] — {s['reason'] or 'completion unknown'}")
    if report["view"] == "review":
        lines.extend(report["monday"]["lines"])
        lines.extend(report["trends"]["lines"])
        lines.append("Previous seven days")
        for s in report["prior_week"]:
            outcome = s["outcome"] or {}
            effort = outcome.get("effort")
            lines.append(f"{s['date']}  {s['code']}  {s['status']}  "
                         f"effort {effort if effort is not None else 'unknown'}  "
                         f"{outcome.get('completion_reason') or ''}")
    if report["view"] != "today":
        for n, w in sorted(report["history"].items(), key=lambda item: int(item[0])):
            lines.append(f"{n} days · {w['planned_days']} planned days · {w['logged_days']} days with activities")
            for sport, totals in sorted(w["sport"].items()):
                counts = ", ".join(f"{totals[k]} {k}" for k in ("completed", "shortened", "confirmed_missed", "unknown")
                                   if totals.get(k))
                lines.append(f"  {sport.title()}  {totals.get('planned_min', 0):g} min planned, "
                             f"{totals.get('logged_min', 0):g} min logged, {totals.get('tss', 0):g} TSS  {counts}")
            for key, label in (("zone_min", "Minutes by zone"), ("logged_margin", "48h margin from logged loads"),
                               ("reported_overrides", "Reported overrides")):
                values = ", ".join(f"{k.removeprefix('peak_48h_')} {v:g}" for k, v in sorted((w[key] or {}).items()))
                lines.append(f"  {label}  {values or 'unavailable'}")
        for s in report["upcoming_anchors"]:
            lines.append(f"Anchor {s['date']} {s['code']}")
        lines.append(report["limitations"])
    return "\n".join(lines + [report["next_check"]])


def _cutoff(value, zone, now):
    if not value:
        return now
    if len(value) == 10:
        day = date.fromisoformat(value)
        if day > now.astimezone(zone).date():
            raise ValueError("Future decision date")
        return min(now, datetime.combine(day, time.max, zone).astimezone(timezone.utc))
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.utcoffset() is None or instant > now:
        raise ValueError("Supply a past timestamp with an explicit UTC offset")
    return instant.astimezone(timezone.utc)


def _parser():
    parser = argparse.ArgumentParser(prog="triplan coach", description=__doc__)
    parser.add_argument("--timezone", default="America/Chicago")
    parser.add_argument("--ledger", type=Path, default=DATA_DIR / "coach" / "ledger.sqlite3")
    sub = parser.add_subparsers(dest="cmd", required=True)
    coach_history.add_commands(sub)
    sub.add_parser("web").add_argument("--port", type=int, default=8765)
    test = sub.add_parser("test-date", help="Log a manually verified CP test date only")
    test.add_argument("sport", choices=("bike", "run"))
    test.add_argument("date", type=date.fromisoformat)
    test.add_argument("--protocol", required=True, choices=("two-point", "mlss"))
    test.add_argument("--position", required=True, choices=("running", "aero", "upright"))
    for name in ("today", "week", "review"):
        view = sub.add_parser(name)
        view.add_argument("--as-of", help="Local date or offset-aware timestamp. Excludes unversioned wellness.")
        view.add_argument("--json", action="store_true")
        view.add_argument("--pilot", action="store_true", help="Experimental local interactive review")
    plan = sub.add_parser("import-plan")
    plan.add_argument("csv", type=Path)
    plan.add_argument("--plan-id", required=True)
    plan.add_argument("--first-date", type=date.fromisoformat, help="Week 1 Monday for undated plans")
    sub.add_parser("import-actuals").add_argument("path", type=Path)
    fit = sub.add_parser("import-fit", help="Import a completed FIT activity, optionally resolving its plan link")
    fit.add_argument("path", type=Path)
    fit.add_argument("--session-id")
    check = sub.add_parser("check-in", help="Replace the day's check-in. Omitted fields remain unknown.")
    check.add_argument("--stress", type=int, choices=range(1, 6))
    check.add_argument("--sleep-context")
    check.add_argument("--illness", action=argparse.BooleanOptionalAction, default=None)
    check.add_argument("--pain-site")
    check.add_argument("--pain-severity", type=int, choices=range(11))
    check.add_argument("--stiffness-change", choices=("better", "same", "worse"))
    outcome = sub.add_parser("outcome")
    outcome.add_argument("session_id")
    outcome.add_argument("--date", type=date.fromisoformat, required=True)
    outcome.add_argument("--effort", type=float)
    outcome.add_argument("--reason")
    outcome.add_argument("--override")
    outcome.add_argument("--status", choices=("completed", "shortened", "confirmed_missed"))
    sub.add_parser("export")
    delete = sub.add_parser("delete-feedback")
    target = delete.add_mutually_exclusive_group(required=True)
    target.add_argument("--check-in", type=date.fromisoformat)
    target.add_argument("--outcome")
    control = sub.add_parser("control")
    control.add_argument("action", choices=("pause", "break", "review", "resume", "reject", "undo", "switch"))
    control.add_argument("--reason", required=True)
    control.add_argument("--until", type=date.fromisoformat)
    control.add_argument("--revision")
    return parser


def _execute(args):
    zone = ZoneInfo(args.timezone)
    now = datetime.now(timezone.utc)
    day = now.astimezone(zone).date()
    ledger = CoachLedger(args.ledger)
    if args.cmd in ("import-history", "sync-history", "history-status"):
        return coach_history.execute(args)
    if args.cmd == "web":
        from triplan.control.coach_web import serve
        return serve(ledger, args.timezone, args.port)
    if args.cmd == "test-date":
        ledger.record_test(args.sport, args.position, args.protocol, args.date, args.timezone, now)
        return "Saved test date locally. CP unchanged."
    if args.cmd in ("today", "week", "review"):
        cutoff = _cutoff(args.as_of, zone, now)
        wellness = None if args.as_of else current_wellness(ledger, cutoff, args.timezone)
        report = build_report(ledger, cutoff, args.timezone, args.cmd, wellness)
        if args.pilot:
            if args.as_of or args.json:
                raise ValueError("Use the interactive pilot on a current text view")
            from triplan.control.coach_pilot import interact
            return interact(report, ledger)
        return report if args.json else render(report)
    if args.cmd == "import-plan":
        plan = ledger.import_plan_csv(args.csv, plan_id=args.plan_id, available_at=now,
                                      timezone=args.timezone, first_date=args.first_date)
        return {"revision": plan.revision_id, "sessions": len(plan.sessions)}
    if args.cmd == "import-actuals":
        if not args.path.is_file():
            raise ValueError("Missing ActualsStore JSON")
        store = ActualsStore(args.path, auto_save=False)
        ledger.import_actuals(store, available_at=now, timezone=args.timezone)
        return {"records": len(store)}
    if args.cmd == "import-fit":
        from hashlib import sha256
        from triplan.io.fit_ingest import parse_fit_file

        parsed = parse_fit_file(args.path)
        if not parsed.ok or parsed.start_time is None or parsed.duration_sec <= 0:
            raise ValueError("FIT file lacks a usable completed activity")
        start = parsed.start_time
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        activity = CompletedActivity.from_parsed_activity(
            parsed, activity_id=sha256(args.path.read_bytes()).hexdigest())
        activity.date = start.astimezone(zone).date().isoformat()
        ledger.record_actual(activity, available_at=now, timezone=args.timezone,
                             start_at=start, session_id=args.session_id)
        return {"activity_id": activity.activity_id, "local_date": activity.date}
    if args.cmd == "check-in":
        fields = {k: getattr(args, k) for k in ("stress", "sleep_context", "illness", "pain_site",
                                                "pain_severity", "stiffness_change")}
        if all(v is None for v in fields.values()):
            raise ValueError("Supply at least one observation")
        ledger.record_check_in(CheckIn(day.isoformat(), args.timezone, now, observed_at=now, **fields))
    elif args.cmd == "outcome":
        if args.date > day or not any(v is not None for v in (args.effort, args.status, args.reason, args.override)):
            raise ValueError("Provide an outcome for today or an earlier date")
        ledger.record_outcome(SessionOutcome(args.session_id, args.date.isoformat(), args.timezone, now,
                                             args.effort, args.reason, args.override, args.status))
    elif args.cmd == "export":
        return ledger.export()
    elif args.cmd == "delete-feedback":
        count = (ledger.delete_check_in(args.check_in.isoformat()) if args.check_in
                 else ledger.delete_outcome(args.outcome))
        return {"deleted": count}
    elif args.cmd == "control":
        until = datetime.combine(args.until, time.min, zone) if args.until else None
        ledger.record_control(args.action, available_at=now, reason=args.reason,
                              until=until, revision_id=args.revision)
        return ledger.control_state(now)
    return "Saved locally."


def main(argv=None):
    parser = _parser()
    try:
        result = _execute(parser.parse_args(argv))
        print(result if isinstance(result, str) else json.dumps(result, default=str, sort_keys=True,
                                                               allow_nan=False, indent=2))
    except (ValueError, OSError, KeyError, ZoneInfoNotFoundError) as exc:
        parser.error(str(exc))
