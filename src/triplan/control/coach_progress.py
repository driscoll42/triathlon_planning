"""Read-only training blocks from currently available observations (PRD-007)."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape
from urllib.parse import parse_qs

from . import coach_history, coach_review

DAY = timedelta(days=1)
WEEK = 7 * DAY
SPORTS = {"Bike": "#157a70", "Run": "#ef9557", "Swim": "#578ed4",
          "Strength": "#9372be", "Other": "#a3b4ae"}
ENDURANCE = {"bike", "run", "swim", "brick"}


def options(query, today):
    args = parse_qs(query, strict_parsing=True, max_num_fields=2)
    if args.keys() - {"weeks", "end"} or any(len(v) != 1 for v in args.values()):
        raise ValueError
    weeks = int(args.get("weeks", ["12"])[0])
    latest = today - DAY * (today.weekday() + 1)
    value = args.get("end", [str(latest)])[0]
    end = latest if value == "active" else date.fromisoformat(value)
    if weeks not in (4, 8, 12) or not date(1901, 1, 1) <= end <= latest:
        raise ValueError
    return dict(weeks=weeks, latest=latest, active=value == "active",
                end=end - DAY * ((end.weekday() + 1) % 7))


def activities(rows, latest):
    unique = {}
    for row in rows:
        if row.review_reason != "possible_duplicate_ride":
            for a in row.activities:
                if a.date <= str(latest) and a.duration_min > 0:
                    unique[a.activity_id] = a
    return list(unique.values())


def active_end(items, weeks, latest):
    """Prefer sustained frequency. Count a double only once per day."""
    days = defaultdict(set)
    for a in items:
        d = date.fromisoformat(a.date)
        if a.sport.lower() in ENDURANCE | {"strength", "lifting"}:
            days[d + DAY * (6 - d.weekday())].add(d)

    def score(end):
        counts = [len(days.get(end - i * WEEK, ())) for i in range(weeks)]
        return sum(n >= 3 for n in counts), sum(counts), end

    fallback = max((date.fromisoformat(a.date) for a in items), default=latest)
    return max(days, key=score, default=fallback + (6 - fallback.weekday()) * DAY)


def duration(minutes):
    h, m = divmod(round(minutes), 60)
    return f"{h}h {m:02}m" if h else f"{m}m"


def split(items):
    totals = Counter()
    for a in items:
        sport = a.sport.title()
        if sport == "Brick":
            run = min(a.duration_min, max(0, a.brick_run_min))
            totals["Run"] += run
            totals["Bike"] += a.duration_min - run
        else:
            if sport == "Lifting":
                sport = "Strength"
            totals[sport if sport in SPORTS else "Other"] += a.duration_min
    return totals


def columns(groups, start, load=False):
    values = []
    for group in groups:
        if load:
            values.append({"TSS": sum(a.tss for a in group
                                      if a.sport.lower() in ENDURANCE and a.tss > 0)})
        else:
            values.append(split(group))
    peak = max(sum(v.values()) for v in values) or 1
    bars = []
    for i, parts in enumerate(values):
        day = start + i * WEEK
        total = sum(parts.values())
        label = f"{total:.0f}" if load else f"{total / 60:.1f}"
        detail = ", ".join(f"{s} {m:.1f}" if load else f"{s} {duration(m)}"
                           for s, m in parts.items() if m)
        blocks = "".join(
            f'<i style="height:{100*m/peak:.3f}%;background:{SPORTS.get(s, "#625aab")}"></i>'
            for s, m in parts.items() if m)
        title = f'{day:%b %d} · {detail or "No data"}'
        bars.append(f'<div title="{title}" aria-label="{title}" role="img">'
                    f'<span>{label if total else "–"}</span>{blocks}<small>{day:%m/%d}</small></div>')
    return '<div class="bars">' + "".join(bars) + '</div>'


def calendar(groups, start):
    cells = []
    for i, group in enumerate(groups):
        by_day = defaultdict(list)
        for a in group:
            by_day[a.date].append(a)
        week = []
        for n in range(7):
            day = start + i * WEEK + n * DAY
            parts = split(by_day[str(day)])
            minutes = sum(parts.values())
            title = ", ".join(f"{s} {duration(m)}" for s, m in parts.items()) or "Unknown"
            shade = 0 if not minutes else 1 + (minutes >= 45) + (minutes >= 90)
            week.append(f'<i class="shade{shade}" title="{day} · {title}"></i>')
        cells.append("<div>" + "".join(week) + "</div>")
    return ('<div class="grid"><div>' + "".join(f"<span>{d}</span>" for d in "MTWTFSS")
            + "</div>" + "".join(cells) + "</div>")


def intensity(items):
    zones = Counter()
    for a in items:
        zones.update(a.zones7_min)
    total = sum(zones.values())
    if not total:
        return "<p>No endurance zone minutes recorded.</p>"
    easy = 100 * (zones["Z1"] + zones["Z2"]) / total
    rows = []
    for zone in ("Z1", "Z2", "ZX", "Z3", "ZY", "Z4", "Z5"):
        percent = 100 * zones[zone] / total
        color = "#157a70" if zone in ("Z1", "Z2") else "#df8849" if zone == "ZX" else "#935586"
        rows.append(f'<div class="zone">{zone}<div><i style="width:{percent}%;background:{color}">'
                    f'</i></div><span>{percent:.1f}%</span>{duration(zones[zone])}</div>')
    return (f'<p><strong>{easy:.0f}% of classified time in Z1–2</strong> · {duration(total)} classified out of '
            f'{duration(sum(a.duration_min for a in items))} endurance time</p>'
            + "".join(rows) + '<p>Check ZX for time just above easy. The weekly plan aims for 80% easy, '
            'but this partial block view cannot verify weekly compliance.</p>')


def comparisons(ledger, now, start, end):
    records = coach_history.history_records(ledger, now, {"fit", "lifting"})
    series = coach_review.trends([r for r in records if str(start) <= (r.get("date") or "") <= str(end)],
                                 [], end)["series"]
    charts = {}
    for item in sorted(series, key=lambda x: -len(x["points"])):
        unit = item["unit"]
        if unit in charts:
            continue
        points = item["points"]
        low, high = min(v for _, v in points), max(v for _, v in points)
        dots = []
        for d, v in points:
            x = 8 + 304 * (date.fromisoformat(d) - start).days / (end - start).days
            y = 74 - 64 * (v - low) / (high - low) if high > low else 42
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4"><title>{d} · {v:g}</title></circle>')
        guide = {"lb": "Compare estimates for the same lift and equipment. Rep ranges can change the estimate.",
                 "%": "Closer to zero means less change in efficiency between halves. Check pacing and heat.",
                 "W/bpm": "Higher means more normalized power per heartbeat. Check conditions and position before drawing conclusions."}
        charts[unit] = f"""<div><strong>{points[0][1]:g} → {points[-1][1]:g} {unit}</strong>
            <p>{escape(item['group'])}</p><small>{len(points)} days · range {low:g}–{high:g}</small>
            <svg viewBox="0 0 320 84" role="img" aria-label="Daily medians from {start} to {end}">
            {''.join(dots)}</svg><small>{points[0][0]} → {points[-1][0]}</small>
            <p>{guide[unit]}</p></div>"""
    return ('<article><h2>Repeated efforts</h2><p>Most frequent matches by measure. '
            'Each dot is a daily median across the selected dates. Sensor identity is unverified.</p>'
            '<div class="efforts">' + "".join(charts.values()) + '</div></article>') if charts else ""


def shift(groups):
    middle = len(groups) // 2
    first, last = [split([a for group in half for a in group])
                   for half in (groups[:middle], groups[middle:])]
    if not first or not last:
        return "Check upload coverage before comparing the two halves."
    sport = max(SPORTS, key=lambda s: abs(last[s] - first[s]))
    return (f"Comparing the first and last {middle} weeks, {sport.lower()} time changed most "
            f"({duration(first[sport])} → {duration(last[sport])}).")


def render(ledger, now, weeks, end, latest, active):
    items = activities(ledger.reconcile(now), latest)
    if active:
        end = active_end(items, weeks, latest)
    start = end - weeks * WEEK + DAY
    groups = [[] for _ in range(weeks)]
    previous = []
    for a in items:
        index = (date.fromisoformat(a.date) - start).days // 7
        if 0 <= index < weeks:
            groups[index].append(a)
        elif -weeks <= index < 0:
            previous.append(a)
    block = [a for group in groups for a in group]
    ranges = "".join(f'<option value="{n}" {"selected" if weeks == n else ""}>{n} weeks</option>'
                     for n in (4, 8, 12))
    controls = f"""<div class="toolbar"><div><small>{'Historical' if end < latest else 'Recent'} · Monday to Sunday</small>
        <h1>{start:%b %d, %Y} – {end:%b %d, %Y}</h1></div>
        <form action="/progress"><select name="weeks" aria-label="Range">{ranges}</select>
        <input aria-label="Through last Sunday on or before" type="date" required name="end"
        min="1901-01-01" max="{latest}" value="{end}"><button>View</button></form></div>
        <div class="links"><a href="/progress?weeks={weeks}">Latest weeks</a>
        <a href="/progress?weeks={weeks}&amp;end=active">Most consistent block</a>
        <small>Dates round back to Sunday. Blank days are unknown.</small></div>"""
    if active:
        controls += ("<p>Ranked by weeks with at least three swim, bike, run or strength days, "
                     "then total training days and recency. Rebuilt from today’s records.</p>")
    if not block:
        return controls + ('<article>No activities in this window. Try the most consistent block.</article>'
                           if items else '<article>No completed weeks with activity yet. '
                           'Use <code>coach import-history</code> to preview local data, then '
                           '<code>coach import-history --apply</code> on this ledger.</article>')
    totals = split(block)
    minutes = sum(totals.values())
    days = len({a.date for a in block})
    prior = sum(a.duration_min for a in previous)
    comparison = (f"{(minutes/prior-1):+.0%} vs prior {weeks} weeks" if prior else "No prior time logged")
    endurance = [a for a in block if a.sport.lower() in ENDURANCE]
    scored = [a for a in endurance if a.tss > 0]
    peak = max(range(weeks), key=lambda i: sum(a.duration_min for a in groups[i]))
    peak_time = duration(sum(a.duration_min for a in groups[peak]))
    legend = "".join(f'<span><i style="background:{color}"></i>{sport} {duration(totals[sport])}</span>'
                     for sport, color in SPORTS.items() if totals[sport])
    return controls + f"""
    <div class="metrics">
      <div>Logged time<strong>{duration(minutes)}</strong><small>{comparison}</small></div>
      <div>Weekly average<strong>{duration(minutes/weeks)}</strong><small>Includes gaps</small></div>
      <div>Active days<strong>{days} / {weeks*7}</strong><small>{len(block)} activities</small></div>
      <div>Endurance TSS<strong>{round(sum(a.tss for a in scored)) if scored else '–'}</strong>
      <small>{len(scored)} of {len(endurance)} sessions scored</small></div>
    </div>
    <div class="panels"><article><h2>Weekly hours</h2><div class="legend">{legend}</div>
    {columns(groups, start)}
    <p>The week of {start + peak*WEEK:%b %d} had the most logged time ({peak_time}).
    {shift(groups)}</p></article>
    <article><h2>Consistency</h2><small>Daily minutes · oldest week first</small>
    {calendar(groups, start)}
    <div class="legend"><span><i class="shade1"></i>Under 45</span>
    <span><i class="shade2"></i>45–89</span><span><i class="shade3"></i>90+</span></div>
    <p>Look for repeated training days. A dark square can be one long session or a double.</p></article>
    <article><h2>Weekly training stress</h2><small>Endurance only · TSS</small>
    {columns(groups, start, True)}
    <p>Compare with hours above. More stress in similar time can reflect harder efforts
    or better recording coverage. Dashes mean no positive score was available.</p>
    <div class="focus">Check thresholds first. Imported FIT stress and zones use the profile
    at import. If thresholds differed at the time, rely on hours and frequency here.</div></article>
    <article><h2>Time in zones</h2>{intensity(endurance)}</article></div>
    {comparisons(ledger, now, start, end)}
    <article><details><summary>Daily activity totals</summary>{daily_table(block)}</details></article>"""


def daily_table(block):
    days = defaultdict(list)
    for a in block:
        days[a.date].append(a)
    return "".join(f'<p>{d} · ' + ", ".join(f"{s} {duration(m)}" for s, m in split(group).items()) + '</p>'
                   for d, group in sorted(days.items()))
