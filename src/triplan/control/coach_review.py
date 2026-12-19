"""Evidence summaries only. No prescription, threshold or schedule writes."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from math import isfinite
from statistics import median
from zoneinfo import ZoneInfo


def explanation(row, revision):
    s = row.session
    role = "race" if s.race else "anchor" if s.anchor else "rest" if s.sport == "rest" else ""
    lines = [f"Plan {revision[:12]} · {s.phase or 'phase unknown'}",
             f"Plan purpose · {s.purpose or role or 'unknown'}",
             f"Selection reason from plan · {s.selection_reason or 'unknown'}",
             f"Session constraints from plan · {s.constraints or 'unknown'}"]
    if row.review_reason:
        lines.append(f"Ledger review · {row.review_reason}")
    elif row.activities:
        minutes = sum(a.duration_min for a in row.activities)
        lines.append(f"Activity log · {minutes:g} of {s.duration_min:g} min recorded")
    if row.outcome:
        lines.append(f"Athlete report · {row.outcome.status or 'status unknown'}"
                     f" · effort {row.outcome.effort if row.outcome.effort is not None else 'unknown'}")
    if not row.activities and not row.outcome and s.sport != "rest":
        lines.append("No linked activity or athlete report.")
    return lines


def monday_review(rows, today, events, zone, windows):
    start = today - timedelta(days=today.weekday())
    previous = (start - timedelta(days=7)).isoformat()
    monday = start.isoformat()
    end = (start + timedelta(days=7)).isoformat()
    last = [r for r in rows if r.session and previous <= r.session.local_date < monday]
    counts = Counter(r.status for r in last if r.session.sport != "rest")
    gaps = 7 - len({r.session.local_date for r in last})
    efforts = [r.outcome.effort for r in last if r.outcome and r.outcome.effort is not None]
    changes = []
    checks = {}
    for event in events:
        if event["kind"] == "check_in" and previous <= event["key"] < monday:
            checks[event["key"]] = event["payload"]
        elif event["kind"] in {"plan", "control"}:
            day = datetime.fromisoformat(event["available_at"]).astimezone(ZoneInfo(zone)).date()
            if previous <= day.isoformat() < monday:
                p = event["payload"]
                label = p["action"] if event["kind"] == "control" else "plan recorded " + p["revision_id"][:12]
                changes.append(f"{day} {label}")
    changes.extend(f"{r.session.local_date} {r.session.code} override {r.outcome.override}"
                   for r in last if r.outcome and r.outcome.override)
    stress = [c["stress"] for c in checks.values() if c.get("stress") is not None]
    def midpoint(values):
        return f"{median(values):g}" if values else "unknown"

    priorities = []
    for row in rows:
        s = row.session
        if s and today.isoformat() <= s.local_date < end and (s.race or s.anchor):
            priorities.append(f"{s.local_date} {'race' if s.race else 'anchor'} · {s.code}")
    lines = [f"Week of {monday} · previous Monday through Sunday",
             f"{counts['completed']} completed · {counts['shortened']} shortened · "
             f"{counts['confirmed_missed']} confirmed missed · {counts['unknown']} unknown",
             f"{gaps} days without plan rows · {len(checks)}/7 check-ins",
             f"Median reported stress (1–5) {midpoint(stress)} · effort (0–10) {midpoint(efforts)}",
             "Recorded changes · " + (", ".join(changes) or "none recorded"),
             "Remaining priorities from plan · " + (", ".join(sorted(priorities)) or "no marked races or anchors")]
    for n, w in windows.items():
        minutes = sum(s.get("logged_min", 0) for s in w["sport"].values())
        lines.append(f"Trailing {n} days · {minutes * 7 / int(n):.0f} logged min/week · "
                     f"{w['logged_days']} days logged · {len(w['unresolved_days'])} unresolved")
    return {"week_start": monday, "previous_start": previous, "counts": dict(counts),
            "plan_gap_days": gaps, "changes": changes, "priorities": sorted(priorities), "lines": lines}


def trends(records, events, today):
    """Group comparable observations. A recorder name cannot establish sensor continuity."""
    groups = defaultdict(list)
    devices = defaultdict(set)
    eligible = Counter()
    coverage = Counter()
    for r in records:
        day = r.get("date")
        if not day or day > today.isoformat() or r.get("duplicate") or r.get("parse_error"):
            continue
        if r["kind"] == "lifting":
            coverage["lifting"] += 1
            used = False
            for lift in r.get("exercises") or []:
                value = lift.get("best_e1rm_lbs")
                if (lift.get("exercise") and lift.get("equipment") and isinstance(value, (int, float))
                        and isfinite(value) and value > 0):
                    key = ("strength", lift["exercise"], lift["equipment"], "estimated 1RM", "lb")
                    groups[key].append((day, value))
                    used = True
            eligible["lifting"] += int(used)
            continue
        sport = (r.get("sport") or "").lower()
        if r["kind"] != "fit" or sport not in {"bike", "run"}:
            continue
        coverage[sport] += 1
        device = r.get("device_name")
        duration = r.get("duration_min")
        watts = r.get("avg_power")
        if device:
            devices[sport].add(device)
        if not device or not duration or duration <= 0 or not watts or watts <= 0:
            continue
        if sport == "run" and not r.get("has_stryd_power"):
            continue
        low = int(duration // 15) * 15
        power = int(watts // 20) * 20
        context = f"{r.get('sub_sport') or 'mode unknown'} · {low}–<{low+15} min · {power}–<{power+20} W"
        used = False
        for field, label, unit in (("efficiency_factor", "efficiency", "W/bpm"),
                                   ("decoupling_pct", "decoupling", "%")):
            value = r.get(field)
            if value is not None and isfinite(value):
                groups[sport, context, device, label, unit].append((day, value))
                used = True
        eligible[sport] += int(used)
    series = []
    for key, points in sorted(groups.items()):
        by_day = defaultdict(list)
        for day, value in points:
            by_day[day].append(value)
        if len(by_day) < 2:
            continue
        values = [(day, round(median(v), 3)) for day, v in sorted(by_day.items())]
        series.append({"group": " · ".join(key[:-1]), "unit": key[-1], "points": values})
    series.sort(key=lambda item: item["points"][-1][0], reverse=True)
    ages = {}
    for event in events:
        if event["kind"] == "test_date":
            p = event["payload"]
            age = (today - date.fromisoformat(p["date"])).days
            key = p["sport"] + "/" + p["position"]
            if age >= 0:
                ages[key] = min(ages.get(key, age), age)
    lines = ["Imported history · descriptive only. Sensor identity and riding position are unverified.",
             "Manual CP test age · " + (", ".join(f"{k} {v} days" for k, v in sorted(ages.items())) or "unknown")]
    for sport, count in sorted(coverage.items()):
        lines.append(f"{sport} · {eligible[sport]}/{count} records with usable metrics")
        if len(devices[sport]) > 1:
            lines.append("Multiple recorders · " + ", ".join(sorted(devices[sport])))
    if not series:
        lines.append("No repeated comparable measurements.")
    for item in series[:6]:
        points = item["points"]
        lines.append(f"{item['group']} · {len(points)} days · {points[0][0]} {points[0][1]:g} → "
                     f"{points[-1][0]} {points[-1][1]:g} {item['unit']}")
    return {"lines": lines, "coverage": dict(coverage), "eligible": dict(eligible),
            "series": series, "test_age_days": ages, "interpretation": None, "retest_prompt": None}
