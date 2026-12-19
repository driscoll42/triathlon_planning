"""Loopback-only, server-rendered coaching journal (TASK-073/074)."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby
import secrets
from threading import Lock
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from .coach import build_report, current_wellness
from .coach_ledger import CheckIn, SessionOutcome
from .coach_web_style import CSS
from . import coach_progress

VIEWS = ("today", "week", "progress", "review", "season")


def _esc(value):
    return escape(str(value))


def _hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{_esc(value)}">'


def _field(values, name, label, choices=None, kind="text"):
    value = values.get(name)
    value = "" if value is None else str(value)
    if choices:
        control = f'<select name="{name}">'
        if value and value not in {str(option) for option, _ in choices}:
            choices = [*choices, (value, value)]
        for option, title in [("", "Unknown"), *choices]:
            selected = " selected" if value == str(option) else ""
            control += f'<option value="{_esc(option)}"{selected}>{_esc(title)}</option>'
        control += "</select>"
    else:
        bounds = ' min="0" max="10" step="any"' if kind == "number" else ""
        control = f'<input name="{name}" type="{kind}" value="{_esc(value)}"{bounds}>'
    return f'<label>{label}{control}</label>'


def _form(report, token, session=None):
    morning = session is None
    values = (report["check_in"] if morning else session.get("outcome")) or {}
    title = "Morning check-in" if morning else "Workout outcome"
    meta = dict(token=token, day=report["date"], revision=report["revision"] or "",
                version=values.get("available_at", ""))
    if morning:
        fields = [
            _field(values, "stress", "Stress · 1 low to 5 high", [(n, n) for n in range(1, 6)]),
            _field(values, "illness", "Feeling ill?", [(False, "No"), (True, "Yes")]),
            _field(values, "pain_site", "Pain location"),
            _field(values, "pain_severity", "Pain · 0 to 10", [(n, n) for n in range(11)]),
            _field(values, "stiffness_change", "Stiffness", [(s, s.title()) for s in ("better", "same", "worse")]),
            _field(values, "sleep_context", "Sleep notes"),
        ]
    else:
        meta.update(session_id=session["id"], date=session["date"])
        fields = [
            _field(values, "status", "Result", [("completed", "Completed"), ("shortened", "Shortened"),
                                                ("confirmed_missed", "Missed")]),
            _field(values, "effort", "Effort · 0 to 10", kind="number"),
            _field(values, "completion_reason", "Reason"),
            _field(values, "override", "What changed?"),
        ]
    hidden = "".join(_hidden(k, v) for k, v in meta.items())
    state = "Edit" if values else "Add"
    return (f'<details><summary>{state} · {title}</summary><form action="/{report["view"]}" '
            f'method="post" autocomplete="off">{hidden}{"".join(fields)}'
            '<small>Blank fields stay unknown. Saving replaces this entry in the current view.</small>'
            '<button>Save locally</button></form></details>')


def _sessions(items, report, token):
    cards = []
    for item in items:
        sport = _esc(item["sport"].title())
        form = ""
        if report["view"] in ("today", "review") and item["sport"] != "rest":
            form = _form(report, token, item)
        status = item["status"].replace("_", " ")
        if status == "unknown":
            status = "Scheduled" if item["date"] > report["date"] else "No result yet"
        title = _esc(item.get("focus") or sport)
        cards.append(f"""<article>
          <small>{sport} · {_esc(item['code'])} · {_esc(status)}</small>
          <div class="row"><strong>{title}</strong><b>{item['minutes']:g} min</b></div>
          {_explain(item)}{_prescription(item)}
          <details><summary>Plan and activity evidence</summary>{_facts(item.get("explanation", []))}</details>
          {form}</article>""")
    return "".join(cards) or "<p>No sessions recorded.</p>"


def _explain(item):
    note = item.get("coaching_note")
    context = "".join(f"<p>{_esc(line)}</p>" for line in item.get("context", []))
    if note:
        return f'<div class="focus"><strong>Why this session?</strong><p>{_esc(note)}</p>{context}</div>'
    return context


def _prescription(item):
    steps = item.get("strength_steps")
    if not steps:
        return f"<p>{_esc(item['steps'] or '')}</p>"
    rows = []
    for step in steps:
        name = _esc(step["name"])
        if step["dose"]:
            rows.append(f'<li><strong>{name}</strong><span>{_esc(step["dose"])}</span></li>')
        else:
            rows.append(f'<li class="instruction">{name}</li>')
    return '<ol class="lifts" aria-label="Strength prescription">' + "".join(rows) + "</ol>"


def _facts(data):
    if isinstance(data, dict):
        return "<dl>" + "".join(f"<dt>{_esc(k.replace('_', ' ').capitalize())}</dt><dd>{_facts(v)}</dd>"
                                 for k, v in data.items()) + "</dl>"
    if isinstance(data, (tuple, list)):
        return "<ul>" + "".join(f"<li>{_facts(v)}</li>" for v in data) + "</ul>"
    return _esc(data) if data is not None else "Unknown"


def _season(plan):
    if not plan or not plan.sessions:
        return "<p>Import a dated plan to see the season.</p>"
    days = defaultdict(list)
    for session in plan.sessions:
        days[date.fromisoformat(session.local_date)].append(session)
    ordered = sorted(days)
    gaps = [(a + timedelta(days=1), b - timedelta(days=1))
            for a, b in zip(ordered, ordered[1:]) if (b - a).days > 1]
    races = [s for s in plan.sessions if s.race]
    anchors = [s for s in plan.sessions if s.anchor]

    def landmarks(sessions):
        return "".join(f"<p>{s.local_date} · {_esc(s.code)}</p>" for s in sessions) or "<p>None marked</p>"

    result = [f"<h2>{ordered[0]} – {ordered[-1]}</h2>",
              f"<article><strong>Race dates</strong>{landmarks(races)}</article>",
              f"<article><strong>Anchors</strong>{landmarks(anchors)}</article>",
              "<article><strong>Coverage gaps</strong>",
              "".join(f"<p>{a} – {b}</p>" for a, b in gaps) or "<p>None within the plan</p>",
              "</article><h2>Training phases</h2>"]
    for phase, grouped in groupby(ordered, key=lambda d: ", ".join(sorted({s.phase for s in days[d] if s.phase}))):
        dates = list(grouped)
        minutes = sum(s.duration_min for d in dates for s in days[d])
        result.append(f"<article><strong>{_esc(phase or 'Phase unknown')}</strong>"
                      f"<p>{dates[0]} – {dates[-1]} · {len(dates)} planned days · {minutes:g} min</p></article>")
    return "".join(result)


def render_page(report, plan, token, saved=False, dashboard=None):
    view = report["view"]
    day = date.fromisoformat(report["date"])
    nav = "".join(f'<a href="/{v}" aria-current="{"page" if view == v else "false"}">{v.title()}</a>'
                  for v in VIEWS)
    alpha = report["alpha_d"]
    score = "Unavailable" if alpha is None else f"{alpha:.2f}"
    body = []
    if view == "progress":
        body.append(dashboard or "")
    elif view == "today":
        body.extend([f'<article>{_form(report, token)}</article>', "<h2>On the plan</h2>",
                     _sessions(report["sessions"], report, token)])
    elif view == "week":
        for n in range(7):
            d = day + timedelta(days=n)
            body.append(f"<h2>{d:%A · %b %d}</h2>")
            body.append(_sessions([s for s in report["sessions"] if s["date"] == d.isoformat()], report, token))
    elif view == "review":
        for key in ("monday", "trends"):
            if report.get(key):
                body.append(f"<article><details><summary>{key.title()}</summary>{_facts(report[key]["lines"])}</details></article>")
        body.append("<h2>Trailing days</h2>")
        for n, window in report["history"].items():
            body.append(f"""<article><strong>{n} days</strong>
               <p>{window['planned_days']} planned · {window['logged_days']} logged</p>
               <details><summary>Activity breakdown</summary>{_facts(window)}</details></article>""")
        body.append(f'<p>{_esc(report["limitations"])}</p><h2>Previous seven days</h2>')
        for d, grouped in groupby(report["prior_week"], key=lambda s: s["date"]):
            body.extend([f"<h3>{_esc(d)}</h3>", _sessions(grouped, report, token)])
    else:
        body.append(_season(plan))
    unresolved = "".join(f'<p>{_esc(s["date"])} · {_esc(s["code"])} · '
                         f'{_esc(s["reason"] or "completion unknown")}</p>' for s in report["unresolved"])
    notice = '<p role="status">Saved locally.</p>' if saved else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{view.title()} · Triplan</title><style>{CSS}</style></head>
    <body><header><strong>◢ TRIPLAN</strong><small>{day:%a, %b %d, %Y}</small></header>
    <nav>{nav}</nav><main class="{view}"><aside><small>{_esc(report['plan_id'] or 'No plan')}</small>
    <h1>{view.title()}</h1><p>{_esc(report['action'])}</p>
    <div class="row">Readiness<b>{score}</b></div>
    <div class="row">Check-in<b>{'Saved' if report['check_in'] else 'Missing'}</b></div>
    <p>{_esc(report['next_check'])}</p></aside>
    <section>{notice}{''.join(body)}
    <article><details><summary>Needs review · {len(report['unresolved'])}</summary>
    {unresolved or '<p>No unresolved records.</p>'}</details></article></section></main>
    <footer>Local journal · {_esc(report['timezone'])} · Revision {_esc(report['revision'] or 'unknown')}</footer>
    </body></html>"""


def save_feedback(ledger, zone, now, view, fields):
    day = now.astimezone(ZoneInfo(zone)).date().isoformat()
    plan = ledger.get_plan(now)
    if fields.pop("day") != day or fields.pop("revision") != (plan.revision_id if plan else ""):
        raise ValueError("Stale date or plan")
    version = fields.pop("version")
    fields = {k: v.strip() or None for k, v in fields.items()}
    if "session_id" in fields:
        sid, target = fields.pop("session_id"), fields.pop("date")
        if not plan or (view == "today" and target != day) or (view == "review" and not
                1 <= (date.fromisoformat(day) - date.fromisoformat(target)).days <= 7):
            raise ValueError("Invalid date")
        rows = ledger.reconcile(now, plan)
        row = next((r for r in rows if r.session and r.session.session_id == sid
                    and r.session.local_date == target and r.session.sport != "rest"), None)
        if row is None or version != (str(row.outcome.available_at) if row.outcome else ""):
            raise ValueError("Stale outcome")
        if set(fields) != {"status", "effort", "completion_reason", "override"} or not any(fields.values()):
            raise ValueError("Invalid outcome")
        if fields["effort"]:
            fields["effort"] = float(fields["effort"])
        ledger.record_outcome(SessionOutcome(sid, target, zone, now,
                                             observed_at=now if target == day else None, **fields))
    else:
        latest = ledger.check_in(day, now)
        if view != "today" or version != (str(latest.available_at) if latest else ""):
            raise ValueError("Stale check-in")
        required = {"illness", "stress", "stiffness_change", "pain_severity", "pain_site", "sleep_context"}
        if set(fields) != required or not any(fields.values()):
            raise ValueError("Invalid check-in")
        fields["illness"] = {None: None, "True": True, "False": False}[fields["illness"]]
        prior = latest.stiffness_change if latest else None
        if fields["stiffness_change"] not in (None, "better", "same", "worse", prior):
            raise ValueError("Invalid stiffness")
        for key in ("stress", "pain_severity"):
            if fields[key]:
                fields[key] = int(fields[key])
        ledger.record_check_in(CheckIn(day, zone, now, observed_at=now, **fields))


def make_server(ledger, zone, port):
    ZoneInfo(zone)
    token = secrets.token_urlsafe()
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            pass  # Private local journal.

        def _reply(self, status, content="", location=None):
            data = content.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                             "frame-ancestors 'none'; base-uri 'none'")
            # Keep the Origin header on same-origin browser form submissions.
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Content-Length", str(len(data)))
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(data)

        def _host(self):
            return f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if self.headers.get("Host") != self._host():
                return self._reply(403)
            path = self.path.removesuffix("?saved")
            route, _, query = self.path.partition("?")
            if route == "/progress":
                path = route
            if path not in ("/", *("/" + v for v in VIEWS)):
                return self._reply(404)
            view = path[1:] or "today"
            now = datetime.now(timezone.utc)
            dashboard = None
            if view == "progress":
                try:
                    options = coach_progress.options(query, now.astimezone(ZoneInfo(zone)).date())
                except ValueError:
                    return self._reply(400, '<a href="/progress">Reset date and range</a>')
                dashboard = coach_progress.render(ledger, now, **options)
            report = build_report(ledger, now, zone, "today" if view in ("season", "progress") else view,
                                  current_wellness(ledger, now, zone))
            report["view"] = view
            plan = ledger.get_plan(now) if view == "season" else None
            self._reply(200, render_page(report, plan, token, self.path.endswith("?saved"), dashboard))

        def do_POST(self):
            if (self.headers.get("Host") != self._host() or self.headers.get("Origin") != "http://" + self._host()
                    or self.path not in ("/today", "/review")
                    or self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                return self._reply(403)
            try:
                length = int(self.headers["Content-Length"] or 0)
                if not 0 < length <= 16384:
                    return self._reply(413)
                data = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True,
                                max_num_fields=16, strict_parsing=True, errors="strict")
                if any(len(v) != 1 for v in data.values()) or data.pop("token") != [token]:
                    return self._reply(403)
                with lock:
                    save_feedback(ledger, zone, datetime.now(timezone.utc), self.path[1:],
                                  {k: v[0] for k, v in data.items()})
            except (ValueError, KeyError):
                return self._reply(400, '<p>Nothing saved. Reload and check your entries.</p><a href="/">Today</a>')
            self._reply(303, location=self.path + "?saved")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(ledger, zone, port=8765):
    with make_server(ledger, zone, port) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/ on this device. Ctrl+C stops the journal.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return "Journal closed."
