"""Offline evidence screens and reconstructed sensor challenge. No controller hooks."""

from collections import defaultdict
from datetime import date, timedelta
from math import exp
from random import Random
from statistics import median, pstdev


def _screens(records):
    # Count independent dates, not multiple edits, duplicate activities or repeated trials.
    events = {}
    actual_days = set()
    for row in records:
        if not row.get("available_at") or not row.get("date"):
            continue
        day = date.fromisoformat(row["date"])
        kind = row["kind"]
        if kind == "actual":
            actual_days.add(day)
        key = (kind, row.get("event_key", row["date"]))
        if key not in events or row["available_at"] > events[key]["available_at"]:
            events[key] = row
    mornings, outcomes, symptoms, sick, healthy = set(), set(), set(), set(), set()
    for row in events.values():
        day = date.fromisoformat(row["date"])
        v = row.get("values", {})
        if row["kind"] == "check_in":
            mornings.add(day)
            if v.get("pain_site") and v.get("stiffness_change"):
                symptoms.add(day)
            if v.get("illness") is True:
                sick.add(day)
            elif v.get("illness") is False:
                healthy.add(day)
        if row["kind"] == "outcome" and (v.get("effort") is not None or v.get("completion_reason") == "fatigue"):
            outcomes.add(day)
    paired = mornings & outcomes & actual_days
    weeks = {d.isocalendar()[:2] for d in actual_days if d + timedelta(days=1) in symptoms}
    span = (max(actual_days) - min(actual_days)).days + 1 if actual_days else 0
    episodes = sum(d - timedelta(days=1) in healthy for d in sick)
    return {
        "EXP-013": {"dated_actual_span_days": (span, 365), "candidate_paired_days": (len(paired), 120)},
        "EXP-014": {"check_in_days": (len(mornings), 60), "candidate_labeled_weeks": (len(weeks), 26)},
        "EXP-015": {"confirmed_healthy_days": (len(healthy), 120), "candidate_onsets": (episodes, 5)},
    }


def eligibility(records):
    result = {}
    for experiment, screen in _screens(records).items():
        missing = [f"{k} {n}/{minimum}" for k, (n, minimum) in screen.items() if n < minimum]
        result[experiment] = {"eligible": not missing, "missing": missing,
                              "counts": {k: n for k, (n, _) in screen.items()}}
    return result


def _delay(history, observations, shift, method, threshold):
    """Sequential one-sided detectors. Bayesian model allows one persistent step."""
    baseline = median(history)
    sigma = max(pstdev(history), baseline * .01)
    odds = 0.
    for i, x in enumerate(observations, 1):
        if method == "median":
            statistic = (median(observations[:i]) - baseline) / sigma
        else:
            # Normal likelihood ratio, hazard 1/50 per session.
            log_lr = (x - baseline - shift / 2) * shift / sigma**2
            odds = (odds + .02) / .98 * exp(min(log_lr, 100))
            statistic = odds / (1 + odds)
        if statistic > threshold:
            return i
    return None


def _paired_interval(first, second):
    """Paired moving-block bootstrap over adjacent challenge windows."""
    rng = Random(15)
    differences = [int(bool(b)) - int(bool(a)) for a, b in zip(first, second)]
    n = len(differences)
    draws = []
    for _ in range(2000):
        sample = []
        while len(sample) < n:
            start = rng.randrange(n - 1)
            sample.extend(differences[start:start + 2])
        draws.append(sum(sample[:n]) / n)
    draws.sort()
    return [draws[49], draws[1949]]


def sensor_challenge(records):
    groups = defaultdict(list)
    for r in records:
        if (r["kind"] != "fit" or r.get("duplicate") or r.get("parse_error")
                or not r.get("observed_at") or not r.get("device_name")
                or r["device_name"] == "Unknown" or (r.get("avg_power") or 0) <= 0
                or (r.get("duration_min") or 0) < 20):
            continue
        source = r.get("device_provenance")
        if source in ("stryd", "indoor_cycling"):
            groups[(source, r["device_name"])].append((r["observed_at"], r["avg_power"]))
    results = []
    for (source, device), series in sorted(groups.items()):
        powers = [p for _, p in sorted(series)]
        windows = []
        # Disjoint 8-session baselines + 3-session challenges. No post-onset filtering.
        for i in range(8, len(powers) - 2, 11):
            hist = powers[i-8:i]
            if pstdev(hist) <= .1 * median(hist):
                windows.append((hist, powers[i:i+3]))
        result = {"source": source, "recorder": device, "sessions": len(series),
                  "stable_windows": len(windows), "status": "insufficient_windows"}
        results.append(result)
        if len(windows) < 25:
            continue
        result["status"] = "exploratory_recorder_proxy"
        for method, grid in (("median", (1, 1.5, 2, 2.5, 3, 4, 6)),
                             ("bayes", (.1, .25, .5, .75, .9, .99, .999))):
            def score(pair, scenario, threshold):
                hist, raw = pair
                delta = .04 * median(hist) if source == "stryd" else 15
                if scenario == "step":
                    xs = [x * 1.04 if source == "stryd" else x + 15 for x in raw]
                elif scenario == "gradual":
                    xs = [x + delta * i / 10 for i, x in enumerate(raw, 1)]
                else:
                    xs = raw
                return _delay(hist, xs, delta, method, threshold)
            cutoff = next((t for t in grid if not any(score(w, "clean", t) for w in windows[:-20])), None)
            if cutoff is None:
                result[method] = {"status": "calibration_failed"}
                continue
            delays = [score(w, "step", cutoff) for w in windows[-20:]]
            result[method] = {"threshold": cutoff, "detections": sum(bool(d) for d in delays),
                              "delays": delays, "n": 20,
                              **{mode: sum(bool(score(w, mode, cutoff)) for w in windows[-20:])
                                 for mode in ("clean", "gradual")}}
        if all("delays" in result[m] for m in ("median", "bayes")):
            result["paired_detection_gain_95ci"] = _paired_interval(
                result["median"]["delays"], result["bayes"]["delays"])
    return results


def run(experiment, manifest, repeats):
    records = manifest["records"]
    screen = eligibility(records)[experiment]
    result = {"experiment": experiment, "preflight": screen, "promote": False,
              "status": "needs_label_validation" if screen["eligible"] else "insufficient_labels"}
    if experiment == "EXP-015":
        runs = [sensor_challenge(records) for _ in range(repeats)]
        result.update(sensor=runs[0], deterministic=all(r == runs[0] for r in runs))
    return result
