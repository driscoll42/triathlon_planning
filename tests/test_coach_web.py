from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from threading import Thread
from urllib.parse import urlencode

from bs4 import BeautifulSoup
import pytest

from triplan.control import coach_web
from triplan.control.actuals import CompletedActivity
from triplan.control import coach_progress
from triplan.control.coach_ledger import CoachLedger


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(coach_web, "current_wellness", lambda *args: None)
    ledger = CoachLedger(tmp_path / "ledger.db")
    with coach_web.make_server(ledger, "UTC", 0) as server:
        thread = Thread(target=server.serve_forever, args=(.01,))
        thread.start()

        def request(path="/", fields=None, **headers):
            host = f"127.0.0.1:{server.server_port}"
            conn = HTTPConnection(host, timeout=10)
            if fields is not None:
                headers.setdefault("Origin", "http://" + host)
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                conn.request("POST", path, urlencode(fields), headers)
            else:
                conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            assert response.getheader("Cache-Control") == "no-store"
            page = BeautifulSoup(response.read().decode(), "html.parser")
            conn.close()
            return response.status, page

        try:
            yield ledger, request
        finally:
            server.shutdown()
            thread.join()


def plan(ledger):
    now = datetime.now(timezone.utc)
    day = now.date()
    path = ledger.path.with_suffix(".csv")
    path.write_text("Date,Session_ID,Code,Sport,Duration_min,Description,Phase,Race,Anchor\n"
                    f"{day - timedelta(days=1)},prior,SWIM,Swim,45,Easy,Base,,\n"
                    f"{day},s1,B1,Bike,60,<script>bad</script>,Build,,true\n"
                    f"{day + timedelta(days=3)},race,R1,Run,90,Road,Race,true,\n")
    ledger.import_plan_csv(path, plan_id="winter", available_at=now - timedelta(hours=2), timezone="UTC")
    return day.isoformat()


def form(page, index=0):
    result = {}
    for item in page.find_all("form")[index].select("input,select"):
        if item.name == "select":
            item = item.select_one("option[selected]") or item.option
            result[item.parent["name"]] = item["value"]
        else:
            result[item["name"]] = item["value"]
    return result


def test_empty_and_paused_views(app):
    ledger, request = app
    assert "Import a dated plan" in request()[1].text
    assert not ledger.path.exists()
    day = plan(ledger)
    ledger.record_control("break", reason="away", available_at=datetime.now(timezone.utc))
    before = ledger.path.read_bytes()
    for view in coach_web.VIEWS:
        status, page = request("/" + view)
        assert status == 200 and "Suggestions paused" in page.text
        assert page.find("script") is None
        assert page.find("meta", attrs={"name": "viewport"})
        if view == "season":
            assert f"{day} · B1" in page.text and "Build" in page.text and " · R1" in page.text
            assert "Coverage gaps" in page.text and "None within the plan" not in page.text
        if view == "week":
            assert "No sessions recorded" in page.text and "R1" in page.text
    assert ledger.path.read_bytes() == before


def test_progress_archive(app):
    ledger, request = app
    now = datetime.now(timezone.utc)
    for a in [
        CompletedActivity("prior", "2020-05-31", "Run", 60),
        CompletedActivity("a", "2020-06-01", "Brick", 60, 40, brick_run_min=15,
                          zones7_min={"Z1": 40, "ZX": 10}),
        CompletedActivity("b", "2020-06-01", "Strength", 30, 12, zones7_min={"Z5": 30}),
        CompletedActivity("c", "2020-06-28", "Run", 30),
        CompletedActivity("later", "2020-06-29", "Run", 500),
    ]:
        ledger.record_actual(a, available_at=now, timezone="UTC")
    before = ledger.path.read_bytes()
    status, page = request("/progress?end=2020-07-01&weeks=4")
    assert status == 200
    assert "2h 00m" in page.text and "+100%" in page.text and "2 / 28" in page.text
    assert "Bike 45m" in page.text and "Run 45m" in page.text
    assert "80% of classified" in page.text and "1 of 2 sessions scored" in page.text
    assert len(page.select(".grid i")) == 28
    assert "2020-06-29" not in page.text
    assert request("/progress?end=active")[0] == 200
    assert ledger.path.read_bytes() == before


def test_progress_prefers_distinct_days():
    today = datetime(2026, 12, 20).date()
    opts = coach_progress.options("end=active&weeks=4", today)
    assert str(opts["latest"]) == "2026-12-13"
    items = [CompletedActivity(str(i), day, "Run", 30) for i, day in enumerate(
        ["2020-06-01", "2020-06-02", "2020-06-03"] + ["2021-01-01"] * 6)]
    assert str(coach_progress.active_end(items, 4, opts["latest"])) == "2020-06-07"


def test_progress_bad_filters(app):
    ledger, request = app
    for query in ("weeks=0", "weeks=4&weeks=8", "end=9999-01-01", "end=oops", "q=1"):
        assert request("/progress?" + query)[0] == 400
    assert not ledger.path.exists()


def test_private_local_feedback(app):
    ledger, request = app
    day = plan(ledger)
    fields = form(request()[1])
    fields.update(illness="True", stress="3")
    assert request("/", Host="other.test")[0] == 403
    assert request("/today", fields, Origin="http://other.test")[0] == 403
    assert request("/today", dict(fields, token="wrong"))[0] == 403
    assert request("/today", dict(fields, day="2000-01-01"))[0] == 400
    assert request("/today", dict(fields, stress="6"))[0] == 400
    assert request("/today", fields)[0] == 303
    assert request("/today", fields)[0] == 400
    status, page = request("/today?saved")
    assert status == 200 and "Suggestions paused" in page.text and "Saved locally" in page.text
    corrected = form(page)
    assert corrected["illness"] == "True" and corrected["stress"] == "3"
    assert request("/today", dict(corrected, illness="False"))[0] == 303
    check = ledger.check_in(day, datetime.now(timezone.utc))
    assert check.illness is False and check.stress == 3 and check.pain_severity is None
    assert check.observed_at


def test_outcome_dates_and_corrections(app):
    ledger, request = app
    plan(ledger)
    for path, index, key in [("/today", 1, "s1"), ("/review", 0, "prior")]:
        fields = form(request(path)[1], index)
        assert fields["session_id"] == key
        fields.update(status="shortened", effort="4.5")
        assert request(path, dict(fields, session_id="race"))[0] == 400
        assert request(path, dict(fields, revision="other"))[0] == 400
        assert request(path, fields)[0] == 303
        corrected = form(request(path)[1], index)
        assert corrected["effort"] == "4.5"
        assert request(path, dict(corrected, completion_reason="time"))[0] == 303
    outcomes = [r.outcome for r in ledger.reconcile(datetime.now(timezone.utc)) if r.outcome]
    assert len(outcomes) == 2 and all(o.completion_reason == "time" for o in outcomes)


@pytest.mark.parametrize("group", ["morning", "outcome", "pilot"])
def test_timing_sheet_requires_all_pairs_and_correct_actions(tmp_path, group):
    import csv
    import runpy
    from pathlib import Path

    trials = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "coach_trials.py"))
    path = tmp_path / "sheet.csv"
    trials["worksheet"](path, group)
    with pytest.raises(ValueError):
        trials["score"](path, group)
    rows = list(csv.reader(path.read_text().splitlines()))
    assert len(rows) == 21 and rows[1][1] == rows[4][1] == "cli"
    for row in rows[1:]:
        row[2:] = ["21" if row[1] == "cli" else "19", "1"]
    for value, expected in [("1", True), ("0", False)]:
        rows[2][-1] = value
        with path.open("w", newline="") as file:
            csv.writer(file).writerows(rows)
        assert trials["score"](path, group)["passed"] is expected
