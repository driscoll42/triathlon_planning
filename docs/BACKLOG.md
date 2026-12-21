# Engineering Backlog — Full Task Specifications (`docs/BACKLOG.md`)

> **On-demand, not part of the startup core.** `docs/TASKS.md` is the one-line queue index; this file holds each open task's full specification (line references, formulas, acceptance criteria). Read the entry for a task before starting it. When a task closes, delete its entry here and archive it to `docs/archive/TASKS_COMPLETED.md`.
> **Architectural Directive:** The three MILP solvers are consolidated into **ONE unified engine** (`src/triplan/solver/engine/`, `ADR-017`, `TASK-015`). New rules are builder modules on that engine.
> Line references predate the `ADR-015` package split unless noted (`closed_loop_optimizer.py` → `src/triplan/{solver,control,physiology}/`).

## Phase 3: Physiology Calibration & Periodization

## Phase 4: Telemetry, Readiness & Closed-Loop Integrations

*(No open tasks; `TASK-002` archived to `docs/archive/TASKS_COMPLETED.md`.)*

## Phase 5 — Deterministic coach

[Usage](COACH.md) · [PRD-004](specs/PRD-004-deterministic-coach-and-plan-review.md) · [Implemented scope](archive/TASKS_COMPLETED.md#phase-5--local-coach--2026-12-19)

The offline repair prototype failed EXP-012. Revisit only under a new preregistration that limits unrelated changes and includes following-week checks during candidate selection. The calendar fake is independent of live sync.

### TASK-069 — Pilot local review UI

After 067, reuse report JSON for Today, Week and Review. Hide repair actions until 068 passes. Compare CLI and local prototype on ten paired morning scenarios in alternating order. Retain the UI only if median check-in time is under 20 seconds, faster than CLI and all ten identify the correct action. Test pause, dated resume, indefinite break, plan switch, rejection and undo. Resume requires fresh review. Preserve prior versions and log reasons locally.

The opt-in terminal pilot passes ten scripted action comparisons. Human speed and interpretation remain unmeasured. See the [paired trial instructions](COACH.md#opt-in-pilot-and-validation).

## Coach replay protocol

[EXP-011](experiments/EXP-011.md) and [EXP-012](experiments/EXP-012.md) gate initial decisions. [EXP-013](experiments/EXP-013.md), [EXP-014](experiments/EXP-014.md) and [EXP-015](experiments/EXP-015.md) wait for their labels. See each experiment for observed coverage, findings and limitations. Numerical cutoffs are proposed decision criteria, not measured performance.

- Pin commit, profile, library, solver version, gap, threads, timeouts, input hashes and seed. Change one factor per comparison. Run idle, separate cold starts from warm runs, alternate arms and repeat five times. Record median, mean, IQR and p95. Repeats measure timing and determinism only.
- Use expanding historical windows ending the prior day plus only information available at decision time. Freeze models and operating points before scoring. Hold actual workouts fixed for forecasts. Keep simulated plan comparisons separate from observed outcomes.
- Report paired 95% intervals by resampling independent seasons, episodes or contiguous weekly blocks as appropriate. Record denominators, missingness and exclusions. Insufficient data or unresolved uncertainty means no promotion. Publish aggregate results only.
- Reject any hard-rule regression. For solver changes rerun all 11 stress scenarios, season perturbations and EXP-007. Record negative results and require a separate decision record before changing defaults.

## Phase 6 — Daily coaching

[PRD-005](specs/PRD-005-daily-coach.md) · [Local imports](COACH_HISTORY.md) · [Dashboard and paired trials](COACH_WEB.md)

The local workflows merged in [PR #49](https://github.com/driscoll42/triathlon_planning/pull/49). Run the human trials for TASK-069 and TASK-074 separately from scripted checks. EXP-016 failed the fallback gate even after corrections. Reconsider omissions and test on untouched seasons under a fresh preregistration before enabling previews. Keep TASK-078 at the fake boundary. EXP-017 through EXP-020 are registered and awaiting reference data.

### TASK-074 — Fast feedback

Connect morning and post-session forms to the existing ledger. Preserve unknown fields, session IDs, timestamps and corrections. Check that concerns suspend suggestions. Use ten paired scenarios per form, alternating order against the CLI. Target a median below 20 seconds per form with all intended actions correct. Record human results separately from automation.

### TASK-077 — Protected rescue

Revisit the offline TASK-068 prototype under EXP-016. Include following-week checks during candidate selection and preserve completed work, rest, anchors, taper and race locks. Retain the no-proposal fallback. Keep previews disabled until independent validation clears every gate.

### TASK-078 — Approved calendar handoff

After 077 passes, connect the verified preview to the merged TrainingPeaks adapter using the TASK-070 fake first. Bind explicit approval to the exact diff, revision, expiry and control state. Test concurrent edits, retries, pause, partial failure and structured readback. Keep live writes disabled pending a separate release decision and device delivery unverified without evidence.

### TASK-084 — Reference Ironman taper overshoot

[PR #50](https://github.com/driscoll42/triathlon_planning/pull/50) merged after 558 default and 10 slow tests passed. [EXP-024](experiments/EXP-024.md) traced the original 3.5-second budget alone and under load and rejected a longer limit. The old +48.7 TSS result could be week 23 or 24. Its two Phase B warnings lack week IDs. On recurrence, retain the failing week's trace from the slow suite and identify which phase supplied the plan. Keep the 25 TSS ceiling, safety checks and no-retry policy. Recurred in [EXP-025](experiments/EXP-025.md) during a loaded slow run (14 fuzz workers, 4 xdist workers, other desktop load): reference 70.3 week 18, Taper 1, target 379, solved 406.8 (+27.8). Phase A was OPTIMAL in 0.52 s; Phase B ran the 3.5 s limit with 43 nodes and returned a feasible incumbent with a relative gap of 3.68, so Phase B supplied the plan, with no empty phase in that week. Week 13 of the same run left Phase B empty and returned Phase A. Same class as EXP-024, different distance; load-contaminated, so it supports the time-budget explanation and does not fix it.

## Phase 7 — Docs and code disagreements (TASK-088 audit)

### TASK-091 — Phase-B MIP start

[ADR-029](lode/ADR-029-include-8020-endurance-library-options-in-default-and-hybrid-milp-pools.md) lists `h.setSolution` in `lexicographic_solve` as a Phase-B MIP start. `safety_constraints.py:lexicographic_solve` has none; Phase B restarts from the model with RINS, RENS and feasibility jump disabled. Decide whether to implement the warm start (measure Phase B time on EXP-009 seasons) or amend ADR-029. Also settle ADR-019's "weight 1, cheaper than every ranked relaxation" for `relax_acwr_floor`: `extend_rest_days` also has weight 8^0 = 1, so they tie.

### TASK-092 — Strength invariants in season solves

GEMINI.md §3 and INVARIANTS §2 call the 60% Olympic barbell set share, the 10 sets per movement pattern and the `z_split` archetype non-negotiable. `engine/config.py:meso_options` (the season engine) sets `barbell_share=False` and `split_coherence=False`, and `goals.py` treats the 10-set target as a soft goal in `hybrid` only. Decide per rule: enforce in `meso`, document as hybrid-only, or make the 10-set floor Tier-1 in `hybrid`. Amend the charter wording if the rule is hybrid-only. Do not loosen any number.

### TASK-094 — Injury-status run caps

`docs/domains/safety.md` B says a non-HEALTHY `orthopedic_status` tightens the single-run share to 0.25 / 0.20. [EXP-025](experiments/EXP-025.md) found no such code: `AthleteProfile.to_mesocycle_config` only caps weekly run strain at 180, sets Run frequency (2, 3) and the bike/run split for `ACHILLES_REHAB` and `RESTRICTED_RUN`, and `PATELLAR_GUARD` (listed in the profile comment) changes nothing. The share cap stays 0.32. Reproduction: `AthleteProfile(orthopedic_status="ACHILLES_REHAB").to_mesocycle_config("build", 300.0).max_single_run_vol_ratio == 0.32`; strict xfail `tests/test_invariant_audit.py::test_orthopedic_status_tightens_the_single_run_share`. Decide with the athlete: implement 0.25 / 0.20 (then remove the xfail) or amend `safety.md` and the profile comment. Do not loosen any number.

### TASK-093 — Recovery-week reduction

ADR-005 and INVARIANTS §3 state a 15-25% recovery-week reduction. `control/periodization.py` sets `RECOVERY_RATIO = 0.70` (step label "Recovery Deload (-30%)"). Confirm the intended value with the athlete, then change the code or the two documents. Do not edit INVARIANTS without a decision.

## Phase 8 — Tooling follow-ups (TASK-090)

### TASK-100 — Typing modernization
ruff ignores UP006/UP007/UP035/UP045 (`typing.List/Optional` to builtins and `X | None`, about 1,200 sites) and B905 (`zip(strict=)` changes behaviour on ragged input). Apply per package with `ruff --fix` and review the zip sites, then drop the ignores.

### TASK-101 — Type the suppressed modules
pyright basic suppresses diagnostics in `library/{build,loader,schema,clean_file,intervals}.py`, `solver/highs_optimization.py`, `control/{coach_web,coach_ledger,feasibility}.py` and `cli.py` (pandas/pandera objects, ad-hoc attribute classes). It excludes `control/season.py` because inferring `generate_closed_loop_season_schedule` (about 400 lines) takes over ten minutes. Split that function, annotate the rest, remove the entries from `[tool.pyright]`.

### TASK-102 — Rule-set tightening
Revisit the ruff ignores for C408 (`dict()` calls), SIM108 and per-file E701/UP042 (`class X(str, Enum)` to `StrEnum` changes `str()`); consider `ruff format` once the team accepts the diff.

### Phase 6 study questions

- **EXP-016** Compare the frozen EXP-012 prototype with a disruption penalty and following-week checks, changing one factor at a time. Reuse the eight seasons and original recovery, churn, safety and runtime gates.
- **EXP-017** Mask known days in verified history. Compare reconstruction with the current initialization on load errors, interval coverage and missed safety blocks. Keep inferred days separate from observed rest.
- **EXP-018** Compare within-athlete variation in matched stable sessions with changes confirmed by independent benchmarks. Hold out later blocks and report false trend alerts by sport and device.
- **EXP-019** Compare existing matching and candidate rules against independently reviewed session links. Report precision, recall and abstention for doubles, bricks, duplicates, travel and late uploads.
- **EXP-020** Compare existing retest triggers with submaximal signals against subsequent verified CP tests. Measure lead time, false prompts and missed changes by sport and position. Never update CP automatically.

## Phase 9 — Follow-ups from TASK-086

### TASK-095 — Load-independent single-run diagnosis

`SINGLE_RUN_BUDGET_S = 1.0` in `control/feasibility.py` bounds each scratch re-solve of `attribute_single_run_week` by wall clock, but those re-solves take about 1.2 s on an idle core. The production diagnosis can therefore name a different binding row, or none, depending on machine load. TASK-086 ([ADR-038](lode/ADR-038-default-test-suite-scales-solver-wall-clock-budgets-and-skips-absent-local-data.md)) hardened only the tests. Size the budget for proven optimality or bound by search work (see EXP-022), report the solve status with the diagnosis, and add a test that fails when a non-optimal re-solve is used for attribution.

