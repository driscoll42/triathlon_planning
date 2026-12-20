"""Shared pytest fixtures (TASK-008).

The ``triplan`` package is importable via ``pip install -e ".[test]"`` (or pytest ``pythonpath=["src"]``).
"""
import contextlib
import io
import os

import pytest

if os.environ.get("PYTEST_XDIST_WORKER"):
    os.environ.setdefault("TRI_HIGHS_THREADS", "1")



def pytest_configure(config):
    """Deterministic-budget policy for the default suite (TASK-086, ADR-038).

    HiGHS ``time_limit`` is wall-clock, so on a loaded machine a solve that needs ~1.2 s of CPU can be cut off by a
    1.5 s limit and return a different incumbent. The default suite therefore doubles every requested limit
    (``TRI_TIME_LIMIT_SCALE``) while the ``slow`` suite keeps production budgets (EXP-024). An explicit env value wins.
    """
    expr = getattr(config.option, "markexpr", "") or ""
    if "not slow" in expr or not expr:
        os.environ.setdefault("TRI_TIME_LIMIT_SCALE", "2")


# --------------------------------------------------------------------- gitignored local data (TASK-086)
# data/ (personal telemetry, workout library) and references/ are never committed, so a clean CI checkout lacks them.
# A test that dies because one of those files is absent is *skipped with a reason*; every other failure, and every
# test when the data is present, behaves exactly as before. Set TRIPLAN_REQUIRE_DATA=1 to turn the skips back into
# failures (e.g. to prove a developer machine still has its data).
def _local_data_roots():
    from triplan.paths import DATA_DIR, REPO_ROOT

    roots = (DATA_DIR, REPO_ROOT / "references")
    return tuple({os.path.normcase(os.path.abspath(r)) for r in roots} | {os.path.normcase(str(r.resolve())) for r in roots})


def _missing_local_data(exc: BaseException):
    """Return the absent path when ``exc`` is a FileNotFoundError for a file under data/ or references/."""
    if not isinstance(exc, FileNotFoundError):
        return None
    text = os.path.normcase(str(getattr(exc, "filename", "") or "") or str(exc))
    if any(root in text for root in _local_data_roots()):
        return getattr(exc, "filename", None) or text
    return None


def skip_without_library() -> None:
    """Skip (unless TRIPLAN_REQUIRE_DATA is set) when the gitignored canonical workout library is absent."""
    from triplan.library.loader import LIBRARY_PATH

    if not os.path.isfile(LIBRARY_PATH) and not os.environ.get("TRIPLAN_REQUIRE_DATA"):
        pytest.skip("needs data/workout_library.csv (gitignored, not present)")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if not report.failed or call.excinfo is None or os.environ.get("TRIPLAN_REQUIRE_DATA"):
        return
    missing = _missing_local_data(call.excinfo.value)
    if missing is not None:
        report.outcome = "skipped"
        report.longrepr = (str(item.path), (item.location[1] or 0) + 1,
                           f"Skipped: needs gitignored local data that is not present ({missing})")


@pytest.fixture(scope="session")
def stress_results():
    """Run the 11-scenario stress suite once per session (~60s) with stdout suppressed.

    Under xdist the other workers are solving at the same time, so the scenario pool is capped (at most a quarter of
    the cores) instead of one process per scenario: oversubscription starves HiGHS' wall-clock budgets (TASK-086).
    """
    skip_without_library()
    from triplan.perf import stress as st

    workers = max(2, (os.cpu_count() or 4) // 4) if os.environ.get("PYTEST_XDIST_WORKER") else None
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        results = st.stress_test_suite(workers=workers)
    return results


@pytest.fixture(scope="session")
def default_library():
    skip_without_library()
    from triplan.library.candidates import build_default_candidate_library

    return build_default_candidate_library()
