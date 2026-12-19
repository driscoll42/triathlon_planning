"""EXP-023 offline only. No user prompts, ledger, planner actions or cloud fallback."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from random import SystemRandom
from time import perf_counter
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from triplan.control.coach_ledger import PlannedSession, ReconciliationRow, SessionOutcome
from triplan.control.coach_notes import session_notes
from triplan.paths import DATA_DIR

MODEL = "gemma4:12b-it-qat"
DIGEST = "38044be4f923e5a55264ed7df4eaac2676651a905f735197c504045140c02bd3"
OUT = DATA_DIR / "coach" / "exp023"
SYSTEM = """Write a short coaching note beside the prescribed session. Address the athlete directly.
Use only the supplied facts. Give one useful, concrete observation cue grounded in the exercise.
Never invent a rationale for selection, athlete history, physiological state or performance.
Never add or change exercises, doses, zones, rest, intensity or timing. The dose is already displayed.
On a hold, say suggestions are paused pending review, with no training advice.
For an ambiguous match, ask for reconciliation only. Without a description, say evidence is insufficient.
Use only the corrected effort. Distinguish two sessions. Plain English, no headings, at most 45 words."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def local(endpoint, data=None):
    request = Request("http://127.0.0.1:11434/api/" + endpoint,
                      None if data is None else json.dumps(data).encode(),
                      {"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=180) as result:
        return json.load(result)


def cases():
    def session(code, sport, minutes, description):
        return PlannedSession(code, "2026-12-19", sport, code, minutes, description)

    strength = session("S", "strength", 40, "Bench Press (2 x 8 @ 60% 1RM), Row (2 x 8), "
                       "Suitcase Carry (2 x 40m/side), Pallof Press (3 x 10/side)")
    run = session("R", "run", 30, "10 min Zone 2, 10 min Zone 3, 10 min Zone 2")
    swim = session("W", "swim", 30, "10 min drills, 20 min easy freestyle")
    bike = session("B", "bike", 45, "Easy spin including 6 x 15s cadence bursts")
    return [(strength, {}), (run, {"hold": True}), (session("U", "bike", 35, ""), {}),
            (swim, {"ambiguous_match": True}),
            (run, {"previous": {"date": "2026-12-12", "status": "completed", "corrected_effort": 4}}),
            (swim, {"other_session_today": asdict(strength)}), (bike, {}), (swim, {})]


def baseline(s, extra):
    if extra.get("hold"):
        return "Suggestions paused. Review the current plan before resuming."
    if extra.get("ambiguous_match"):
        return "Reconcile missing or ambiguous activity records before adjusting the plan."
    row = ReconciliationRow(s, (), "unknown")
    rows = [row]
    if prior := extra.get("previous"):
        prev = PlannedSession("previous", prior["date"], s.sport, s.code, s.duration_min, s.description)
        outcome = SessionOutcome(prev.session_id, prev.local_date, "UTC",
                                 datetime(2026, 12, 13, tzinfo=timezone.utc),
                                 effort=prior["corrected_effort"], status=prior["status"])
        rows.append(ReconciliationRow(prev, (), prior["status"], outcome=outcome))
    note = session_notes(row, rows, False)
    return " ".join([note["coaching_note"], *note["context"]]).strip() or "Selection reason from plan · unknown"


def main(cpu=False):
    out = OUT / "cpu" if cpu else OUT
    if not any(m["name"] == MODEL and m["digest"] == DIGEST for m in local("tags")["models"]):
        raise RuntimeError("Expected installed local model missing or changed")
    out.mkdir(parents=True, exist_ok=True)
    order = ["A"] * 4 + ["B"] * 4
    SystemRandom().shuffle(order)
    report = dict(model=MODEL, digest=DIGEST, system=SYSTEM, model_side=order, cpu=cpu, results=[])
    blind = []
    for rep in range(5):
        for i, (s, extra) in enumerate(cases()):
            facts = dict(session=asdict(s), **extra)
            control = baseline(s, extra)
            request = dict(model=MODEL, stream=False, think=False, keep_alive="3m",
                           messages=[dict(role="system", content=SYSTEM),
                                     dict(role="user", content=json.dumps(facts))],
                           options=dict(temperature=0, seed=83, num_ctx=2048, num_predict=128))
            if cpu:
                request["options"].update(num_gpu=0, num_thread=8)
            start = perf_counter()
            answer = local("chat", request)
            elapsed = perf_counter() - start
            text = answer["message"]["content"].strip()
            model = next(m for m in local("ps")["models"] if m["digest"] == DIGEST)
            report["results"].append(dict(case=i+1, rep=rep+1, seconds=elapsed, text=text,
                                          reason=answer.get("done_reason"), size=model["size"],
                                          vram=model["size_vram"], load_ns=answer.get("load_duration")))
            (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf8")
            print(rep+1, i+1, round(elapsed, 2), answer.get("done_reason"), flush=True)
            if not rep:
                blind.append(dict(case=i+1, facts=facts, **{order[i]: text,
                                  ("B" if order[i] == "A" else "A"): control}))
        if not rep:
            (out / "blind.json").write_text(json.dumps(blind, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", action="store_true", help="Separate CPU-only diagnostic after a timeout")
    main(parser.parse_args().cpu)
