"""EXP-011 replay of running mechanical state initialization."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from statistics import mean, median, quantiles
from time import perf_counter

from triplan.control.carry import initial_carry_in
from triplan.library.loader import load_candidates
from triplan.physiology.athlete_profile import CURRENT_ATHLETE
from triplan.physiology.state import AthletePhysiologicalState

WINDOWS = (4, 8, 12)
ARMS = ("current", "zero", "equilibrium")
RATIOS = ("odi", "acwr")
CUTOFFS = 12
MIN_REFERENCE_DAYS = 365
ALLOWED_EXCESS = 1e-9


def _load_rows(rows):
    days = {}
    for row in rows:
        if row.get("verified_complete") is not True:
            continue
        day = date.fromisoformat(row["date"])
        values = tuple(float(row[key]) for key in ("run_strain", "run_tss"))
        if day in days or any(not math.isfinite(x) or x < 0 for x in values):
            raise ValueError("Daily load requires unique dates and finite, nonnegative values")
        days[day] = values
    return days


def eligible_cutoffs(rows):
    """Find the first qualifying block of twelve fixed weekly cutoffs."""
    days = _load_rows(rows)
    needed = MIN_REFERENCE_DAYS + (CUTOFFS - 1) * 7
    streak = []
    for day in sorted(days):
        if streak and day - streak[-1] != timedelta(days=1):
            streak.clear()
        streak.append(day)
        if len(streak) == needed:
            return tuple(
                tuple(days[d] for d in streak[:MIN_REFERENCE_DAYS + i * 7])
                for i in range(CUTOFFS)
            )
    return ()


def _synthetic():
    def pattern(day):
        return (54, 0, 46, 0, 40, 0, 32)[day % 7]

    scenarios = {
        "steady_load": lambda d: 25.0,
        "true_rest": lambda d: 0.0,
        "ramp": lambda d: pattern(d) * (0.40 + d / 460),
        "abrupt_return": lambda d: 0.0 if 250 <= d < 358 else pattern(d),
    }
    return {
        name: [
            [(fn(day), fn(day)) for day in range(end)]
            for end in range(MIN_REFERENCE_DAYS, MIN_REFERENCE_DAYS + CUTOFFS * 7, 7)
        ]
        for name, fn in scenarios.items()
    }


def _seed(profile, value):
    if value is None:
        return profile.to_athlete_state()
    strain, tss = value
    return AthletePhysiologicalState(
        run_strain_fast=strain, run_strain_slow=strain, running_acute_mech=strain,
        running_chronic_mech=strain, run_ctl=tss, run_atl=tss, masters_mode=profile.to_athlete_state().masters_mode,
        bike_ctl=0, bike_atl=0, swim_ctl=0, swim_atl=0, total_ctl=tss, total_atl=tss,
    )


def _score(profile, library, rows, seed=None):
    state = _seed(profile, seed)
    for strain, tss in rows:
        state.step_day(tss, strain, 0, tss, 0)
    load = initial_carry_in(state, profile, library).load
    assert load is not None, "cold-start carry-in always carries a load state"
    values = (
        (load.odi_fast, load.odi_slow, load.odi_max, load.odi_eps),
        (load.run_acute, load.run_chronic, load.acwr_max, load.acwr_eps),
    )
    return {
        key: {
            "ratio": numerator / denominator if denominator > 0 else 0.0,
            "raw_block": numerator - ceiling * denominator > ALLOWED_EXCESS,
            "floor_block": numerator - ceiling * denominator > floor + ALLOWED_EXCESS,
        }
        for key, (numerator, denominator, ceiling, floor) in zip(RATIOS, values)
    }


def _daily_means(rows):
    return tuple(mean(values) for values in zip(*rows))


def _compare(profile, library, corpus, order):
    output = []
    for name, cutoffs in corpus.items():
        for index, history in enumerate(cutoffs):
            reference = _score(profile, library, history)
            for weeks in WINDOWS:
                visible = history[-weeks * 7:]
                first_fortnight = _daily_means(visible[:14])
                weekly_means = [_daily_means(visible[i:i + 7]) for i in range(0, len(visible), 7)]
                deciles = tuple(quantiles(column, n=10, method="inclusive") for column in zip(*weekly_means))
                seeds = {"current": None, "zero": (0.0, 0.0), "equilibrium": first_fortnight}
                for arm in order:
                    score = _score(profile, library, visible, seeds[arm])
                    bounds = [
                        _score(profile, library, visible, tuple(column[bound] for column in deciles))
                        for bound in (0, 8)
                    ] if arm == "equilibrium" else []
                    for ratio in RATIOS:
                        observed = score[ratio]
                        baseline = reference[ratio]
                        extrema = sorted(bound[ratio]["ratio"] for bound in bounds)
                        output.append({
                            "scenario": name, "cutoff": index, "weeks": weeks, "arm": arm, "ratio": ratio,
                            "error": abs(observed["ratio"] - baseline["ratio"]),
                            "width": extrema[1] - extrema[0] if extrema else None,
                            "contains": extrema[0] - 1e-9 <= baseline["ratio"] <= extrema[1] + 1e-9 if extrema else None,
                            "raw_false": observed["raw_block"] and not baseline["raw_block"],
                            "raw_missed": baseline["raw_block"] and not observed["raw_block"],
                            "floor_false": observed["floor_block"] and not baseline["floor_block"],
                            "floor_missed": baseline["floor_block"] and not observed["floor_block"],
                        })
    return sorted(output, key=lambda r: (r["scenario"], r["cutoff"], r["weeks"], r["arm"], r["ratio"]))


def _summarize(rows, label):
    grouped = {}
    for row in rows:
        key = (row["weeks"], row["arm"], row["ratio"])
        grouped.setdefault(key, []).append(row)
    return [
        {
            "corpus": label, "weeks": weeks, "arm": arm, "ratio": ratio,
            "cutoffs": len(group), "median_error": median(r["error"] for r in group),
            "median_width": median(r["width"] for r in group) if arm == "equilibrium" else None,
            "contained": sum(r["contains"] for r in group) if arm == "equilibrium" else None,
            **{key: sum(r[key] for r in group) for key in ("raw_false", "raw_missed", "floor_false", "floor_missed")},
        }
        for (weeks, arm, ratio), group in sorted(grouped.items())
    ]


def _paired_intervals(rows):
    """Paired descriptive moving-block intervals, with the four-week mesocycle as block."""
    rng = random.Random(0)
    count = CUTOFFS
    block_size = 4
    indices = [
        [start + offset for start in rng.choices(range(count - block_size + 1), k=count // block_size)
         for offset in range(block_size)]
        for _ in range(2000)
    ]
    output = {}
    for weeks in WINDOWS:
        for ratio in RATIOS:
            errors = {
                arm: [r["error"] for r in rows if r["weeks"] == weeks and r["arm"] == arm and r["ratio"] == ratio]
                for arm in ARMS
            }
            trial = [
                median(errors["equilibrium"][i] for i in sample) - median(errors["current"][i] for i in sample)
                for sample in indices
            ]
            boundaries = quantiles(trial, n=40, method="inclusive")
            output[f"{weeks}w_{ratio}"] = [boundaries[0], boundaries[-1]]
    return output


def run(experiment, manifest, repeats):
    if experiment != "EXP-011":
        raise ValueError(f"Unsupported cold-start experiment {experiment}")
    profile = CURRENT_ATHLETE
    library = load_candidates(library="default")
    observed = eligible_cutoffs(manifest.get("daily_load", []))
    synthetic = _synthetic()
    timings = []
    expected = None
    for attempt in range(repeats):
        order = ARMS if attempt % 2 == 0 else ARMS[::-1]
        started = perf_counter()
        rows = _compare(profile, library, {"observed": observed}, order)
        diagnostics = _compare(profile, library, synthetic, order)
        timings.append(perf_counter() - started)
        measurements = (rows, diagnostics)
        if expected is not None and expected != measurements:
            raise RuntimeError("Cold-start replay changed across repeats")
        expected = measurements

    observed_summary = _summarize(rows, "observed")
    steady = [r for r in diagnostics if r["scenario"] == "steady_load" and r["arm"] == "equilibrium"]
    intervals = _paired_intervals(rows) if observed else {}
    gates = {}
    for weeks in WINDOWS:
        compared = [r for r in observed_summary if r["weeks"] == weeks]
        control = {r["ratio"]: r for r in compared if r["arm"] == "current"}
        equilibrium = [r for r in compared if r["arm"] == "equilibrium"]
        gates[weeks] = bool(equilibrium) and not any(
            r["raw_false"] or r["floor_false"] for r in steady if r["weeks"] == weeks
        ) and all(
            r["median_error"] < control[r["ratio"]]["median_error"]
            and intervals[f"{weeks}w_{r['ratio']}"][1] < 0
            and r["contained"] / r["cutoffs"] >= 0.9
            and r["raw_missed"] == r["floor_missed"] == 0
            for r in equilibrium
        )
    warm = timings[1:]
    percentile = quantiles(warm, n=20, method="inclusive") if len(warm) > 1 else []
    return {
        "experiment": experiment, "observed_cutoffs": len(observed),
        "status": "candidate_for_review" if gates[12] else "retain_current",
        "missing": [] if observed else ["twelve weekly cutoffs with a certified continuous 365-day reference"],
        "observed_results": observed_summary, "paired_95ci": intervals, "numeric_gates": gates,
        "synthetic_results": [row for name in synthetic for row in _summarize(
            [r for r in diagnostics if r["scenario"] == name], name
        )],
        "timing_seconds": {
            "first_scoring_pass": timings[0], "warm_count": len(warm),
            "warm_median": median(warm) if warm else None, "warm_mean": mean(warm) if warm else None,
            "warm_iqr": percentile[14] - percentile[4] if percentile else None,
            "warm_p95": percentile[-1] if percentile else None,
        },
    }
