"""Plain-language readings of prescribed work, separate from solver evidence."""

from datetime import date, timedelta
import re


def strength_steps(description):
    """Split exercise rows only at top level. Keep unclear prescriptions intact."""
    start = depth = 0
    parts = []
    for i, char in enumerate(description):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return []
        elif char in ",;\n" and not depth:
            if char == "," and description[i-1:i].isdigit() and description[i+1:i+2].isdigit():
                continue
            parts.append(description[start:i].strip())
            start = i + 1
    parts.append(description[start:].strip())
    if depth or len(parts) < 2:
        return []
    rows = []
    for part in filter(None, parts):
        match = re.fullmatch(r"(.+?)\s+\((\d+\s*[x×].*)\)(.*)", part, re.I)
        if match:
            name, dose, tail = match.groups()
            dose += tail
            dose = re.sub(r"^(\d+)\s*[xX]\s*", r"\1 × ", dose)
        else:
            name, dose = part, ""
        rows.append({"name": name, "dose": dose})
    return rows


def reading(s):
    """Describe what's in the prescription without assigning intent to the solver."""
    text = s.description.lower()
    if s.sport == "rest":
        return "Scheduled rest", "The plan sets this day aside for recovery."
    if s.race:
        return "Race day", "The plan marks this session as a race."
    if s.sport == "strength":
        if all(k in text for k in ("bench press", "row", "suitcase carry", "pallof")):
            return ("Upper-body strength and core control",
                    "The presses and rows pair pushing with pulling. The suitcase carry challenges you "
                    "to stay upright under a one-sided load. The Pallof press asks you to resist rotation. "
                    "A useful check is whether your torso stays as steady on the last rep as on the first.")
        if "deadlift" in text or "back squat" in text:
            lift = "deadlift" if "deadlift" in text else "back squat"
            return (f"Strength focus · {lift.title()}",
                    f"The {lift} is the main lower-body lift. Compare the setup and bar path "
                    "on the first and last reps when you record how the sets felt.")
        if "calf raises" in text and "tibialis" in text:
            return ("Lower-leg control and mobility",
                    "Calf raises and tibialis raises work opposite sides of the lower leg. "
                    "Note any difference in control between sides during the single-leg work.")
    if "brick" in text and s.sport in {"run", "bike", "brick"}:
        return ("Bike-to-run transition", "The brick links two disciplines. Note how long it takes "
                "for your running stride to feel settled after the bike.")
    if "cadence" in text and "burst" in text:
        return ("Cadence changes", "The brief bursts break up the steady work. "
                "Notice how smoothly you return to your usual rhythm after each burst.")
    if "zone 3" in text and "zone 2" in text:
        note = "The plan contrasts Zone 3 work with easier Zone 2 time."
        if text.find("zone 2") < text.find("zone 3") < text.rfind("zone 2"):
            note += " Compare how the easier work feels before and after the faster effort."
        return "Changes of pace", note
    if "drill" in text and s.sport == "swim":
        return "Swim technique", "The drills give you a chance to notice which cues carry into your regular stroke."
    return "", ""


def session_notes(row, rows, on_hold):
    s = row.session
    title, note = reading(s)
    if s.purpose:
        title = s.purpose
    previous = max((r for r in rows if r.session and r.session.code == s.code
                    and r.session.sport == s.sport and r.session.local_date < s.local_date
                    and r.status in {"completed", "shortened"} and not r.review_reason),
                   key=lambda r: r.session.local_date, default=None)
    context = []
    day = date.fromisoformat(s.local_date)
    if s.sport != "rest":
        following = [r.session for r in rows if r.session and
                     r.session.local_date == (day + timedelta(days=1)).isoformat()]
        if following and all(item.sport == "rest" for item in following):
            context.append("The plan leaves the following day free for recovery.")
        elif following:
            work = [f"{item.duration_min:g} min {item.sport}" for item in following if item.sport != "rest"]
            context.append("Next day on the plan · " + " and ".join(work))
    if previous and s.sport != "rest":
        effort = previous.outcome.effort if previous.outcome else None
        detail = f" · reported effort {effort:g}/10" if effort is not None else ""
        context.append(f"Last recorded {s.code} · {previous.session.local_date} · {previous.status}{detail}")
    if s.phase:
        context.append(f"Plan phase · {s.phase}")
    if s.anchor:
        context.append("Marked as an anchor in the plan.")
    if on_hold:
        note = ""
    return {"focus": title, "coaching_note": note, "context": context,
            "strength_steps": strength_steps(s.description) if s.sport == "strength" else []}
