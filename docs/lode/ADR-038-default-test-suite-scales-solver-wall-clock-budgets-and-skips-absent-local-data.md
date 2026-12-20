---
id: ADR-038
type: adr
domain: perf
title: "Default test suite scales solver wall-clock budgets and skips absent local data"
status: ACTIVE # PROPOSED | ACTIVE | SUPERSEDED | DEPRECATED
created_at: 2026-12-20
supersedes: []        # e.g., ["ADR-001", "EXP-002"] -> Automatically marks those nodes SUPERSEDED in SQLite!
validated_by: []      # e.g., ["EXP-005"]
affects_services: ["solver", "tests", "ci"]  # e.g., ["core", "db"]
one_liner: "Default pytest scales HiGHS time limits x2 (TRI_TIME_LIMIT_SCALE), caps xdist at 12 workers, skips absent data/; exactness tests use OPTIMAL-sized budgets."
---

# `ADR-038`: Default test suite scales solver wall-clock budgets and skips absent local data

## 1. Context & Problem
`TASK-086`. On master `python -m pytest -q -x` gave 2 failed, 2 errors, 459 passed with ~29,000 warnings. The failures passed serially. HiGHS `time_limit` is wall-clock, and the suite ran 32 xdist workers (`-n auto`) plus an 11-process stress pool on a 32-core host shared with other work. Measured idle solve times sat on the limit: the carry-in exactness reference took 8.2 s of 10 s, the single-run diagnosis re-solves 1.2 s of 1.5 s (one idle run already returned `TIME_LIMIT_FEASIBLE`). Under load the same model returned a different incumbent or none, so assertions on *which* plan or *which row binds* flipped. Nothing about the model or a guardrail was wrong. Separately, `data/` and `references/` are gitignored, so a clean checkout (CI) fails ~200 tests with `FileNotFoundError` on `data/workout_library.csv`.

## 2. Considered Alternatives
1. **Retries / reruns on failure (Rejected).** Masks real regressions; forbidden by the task.
2. **Loosen thresholds or skip the flaky tests (Rejected).** Weakens `GEMINI.md` 2/3 coverage.
3. **Fixed node budgets everywhere (Rejected for the general case).** `EXP-022` used `mip_max_nodes=128` for one sprint test, but nodes per second differ per model, so one cap does not carry across the 114 time-limited solves (46 tests) without re-calibrating each assertion.
4. **Scale the wall clock in tests, bound the pool, size exactness budgets to optimality, skip absent data (ADOPTED).**

## 3. Decision & Production Invariant
- **Target Component / Path:** `src/triplan/solver/highs_runtime.py::time_limit_scale`, `src/triplan/solver/engine/engine.py::_new_solver`, `tests/conftest.py`, `pyproject.toml` (`addopts`, `filterwarnings`), `.github/workflows/tests.yml`.
- **Locked Parameters / Contract:**
  - `TRI_TIME_LIMIT_SCALE` multiplies every requested HiGHS `time_limit`. Unset means 1.0, so production, the CLI, the timed benchmarks and the `slow` suite are unchanged (`EXP-024` budgets stay 3.5 s per phase). `tests/conftest.py` sets 2 only for the default `-m "not slow"` selection.
  - xdist is capped at `--maxprocesses=12`; the stress fixture's scenario pool is capped at `cpu_count // 4` under xdist.
  - A test whose assertion is exact (equality of plans, which row binds) uses a budget sized for proven optimality (30-60 s; HiGHS stops at optimality, so it is free) and asserts `status == "OPTIMAL"`.
  - A test that dies on `FileNotFoundError` for a path under `data/` or `references/` is reported as skipped with that path. Nothing else is converted, and `TRIPLAN_REQUIRE_DATA=1` disables the conversion.
  - No guardrail threshold, taper ceiling or solver constraint changed.
- **Enforcement Mechanism:** the default suite itself (3 consecutive `-n auto` passes), the CI workflow (`default-suite` on ubuntu and windows; nightly `slow-suite`).

## 4. Empirical Evidence & Validation Lineage
- **Validated By:** see the `TASK-086` PR for the three-run table. `EXP-022` and `EXP-024` are the precedent for separating search work from the wall-clock watchdog.
- **Supersedes:** None.

## 5. Consequences & Trade-Offs
- **Positive:** results in the default suite no longer depend on host load; CI can run on a clean checkout; the ~29,000 fitparse deprecation warnings are gone.
- **Negative / Operational Cost:** the default suite is slower (about 6 min vs 4.6 min) because time-limited season solves now use up to twice their budget. The default suite no longer tests the exact production 3.5 s incumbent; that stays with the `slow` suite. CI without `data/` skips every solver-backed test, so green CI does not replace a local full run. The production single-run diagnostic budget (`SINGLE_RUN_BUDGET_S = 1.0`) is itself load-sensitive (queued under `TASK-086` in `docs/TASKS.md`).
- **When to Revisit:** if HiGHS gains a deterministic work limit, replace the scale with it; if CI gains a private data artifact, drop the skip hook.
