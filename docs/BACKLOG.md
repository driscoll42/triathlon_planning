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

### TASK-080 — Check race-block test stability

On 63fb3be the time-limited sprint test in tests/test_season_periodization.py reached 1.162 times target in week six during overlapping default and slow suites. Both suites passed separately. Compare the same fixture across isolated and concurrent runs. Record solver gap, time-limit status and TSS ratios before attributing a cause. Preserve current safety limits and the 1.15 test ceiling.

### TASK-081 — Workout coaching notes

[PRD-006](specs/PRD-006-workout-coaching-notes.md) covers readable strength prescriptions and coaching context grounded in plan and ledger evidence.

### TASK-082 — Stabilize sprint target tracking

[EXP-021](experiments/EXP-021.md) found failures even with only one benchmark job. Preregister a comparison of deterministic search budgets and the current time-limited baseline. Report per-week quality, gap, time and any fallback. Preserve the 0.90–1.15 band, safety limits and single-solve policy. Avoid passing by retries.

### TASK-083 — Optional local coaching prose evaluation

Before integration, compare the existing rule-based coach with the installed local model using the same synthetic workout facts. Include a hold, missing evidence, an ambiguous match, a corrected outcome and a double. Blind preference scoring and record latency, memory use, invented claims and any altered prescription. Require faithful doses, abstention on missing evidence and zero hold violations. Keep plan selection, safety controls and writes outside the model.

### TASK-084 — Reference Ironman taper overshoot

Clean f8bcbc3 passed 557 default tests. The separate slow suite on five workers failed only test_full_matrix_season[reference-ironman]. Maximum taper/race overshoot was 48.7 TSS against the 25 TSS limit. Two Phase B timeouts returned Phase A solutions. The log does not identify which weeks. The fixture, production engine and season code are unchanged from master. Identify the affected week and phase, compare isolated and concurrent runs at the original 3.5-second setting, and measure any proposed fix against the whole season matrix. Keep the 25 TSS ceiling, safety checks and no-retry policy. PR #50 remains draft pending verification.

### Phase 6 study questions

- **EXP-016** Compare the frozen EXP-012 prototype with a disruption penalty and following-week checks, changing one factor at a time. Reuse the eight seasons and original recovery, churn, safety and runtime gates.
- **EXP-017** Mask known days in verified history. Compare reconstruction with the current initialization on load errors, interval coverage and missed safety blocks. Keep inferred days separate from observed rest.
- **EXP-018** Compare within-athlete variation in matched stable sessions with changes confirmed by independent benchmarks. Hold out later blocks and report false trend alerts by sport and device.
- **EXP-019** Compare existing matching and candidate rules against independently reviewed session links. Report precision, recall and abstention for doubles, bricks, duplicates, travel and late uploads.
- **EXP-020** Compare existing retest triggers with submaximal signals against subsequent verified CP tests. Measure lead time, false prompts and missed changes by sport and position. Never update CP automatically.
