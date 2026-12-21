"""TASK-089: property-based fuzz of the real solver against the independent invariant audit (EXP-025).

The default profile is small and deterministic (derandomized Hypothesis, bounded HiGHS limits; ``TRI_TIME_LIMIT_SCALE=2`` applies under
default pytest, ADR-038). A larger run lives behind ``-m slow``; the full seeded campaign is ``scripts/fuzz_invariants.py``.
Needs the gitignored workout library: skipped when absent.
"""

import pytest

from triplan.perf import invariant_fuzz as fz


def _check(results, min_plans):
    bad = [(r["spec"], r["violations"]) for r in results if r["violations"]]
    assert not bad, f"{len(bad)} case(s) violate the charter; first: {bad[0][1][:3]} spec={bad[0][0]}"
    solved = sum(1 for r in results if r["outcome"] in ("plans", "season"))
    assert solved >= min_plans, f"fuzz is vacuous: only {solved}/{len(results)} cases produced plans"
    for r in results:
        if r["outcome"] == "no_plan":       # an infeasible week is reported honestly, with a reason
            assert r["diagnostics"] or r["status"] == "INFEASIBLE"


def test_week_fuzz_default_profile(default_library):
    results = fz.campaign("week", seed=0, n=12, time_limit=1.0, k=2, derandomize=True)
    assert len(results) >= 12
    _check(results, min_plans=8)


def test_season_fuzz_default_profile(default_library):
    results = fz.campaign("season", seed=0, n=2, time_limit=1.0, derandomize=True)
    _check(results, min_plans=2)
    assert all(r["weeks"] >= 5 for r in results)


@pytest.mark.slow
def test_week_fuzz_extended(default_library):
    _check(fz.campaign("week", seed=20261220, n=150, time_limit=2.0, k=2), min_plans=100)


@pytest.mark.slow
def test_season_fuzz_extended(default_library):
    _check(fz.campaign("season", seed=20261220, n=12, time_limit=2.0), min_plans=12)
