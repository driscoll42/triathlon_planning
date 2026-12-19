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

The local workflows are implemented for review. Run the human trials for TASK-069 and TASK-074 separately from scripted checks. EXP-016 failed the fallback gate even after corrections. Reconsider omissions and test on untouched seasons under a fresh preregistration before enabling previews. Keep TASK-078 at the fake boundary. EXP-017 through EXP-020 are registered and awaiting reference data.

### TASK-071 — Historical onboarding

Extend the TASK-064 inventory with a dry-run import of Garmin wellness, FIT and lifting history into private coach storage. Show dates, coverage, duplicates, conflicts and exclusions by source. Verify that repeating an import leaves counts and loads unchanged. Preserve actual import times and mark historical reconstruction explicitly. EXP-017 gates any use of inferred loads.

### TASK-072 — Daily ingestion

Reuse 071 for incremental updates. Checkpoint only successful imports and expose last success, stale sources and rejected records. Test overlap, late corrections, interrupted runs and timezone changes. Keep ambiguous matches in review pending EXP-019. A failed sync must leave the last valid snapshot usable.

### TASK-073 — Local mobile dashboard

Render Today, Week and Review from the shared CLI report. Add a Season view showing plan phases, race dates, anchors and coverage gaps where available. Verify phone and desktop layouts against the same fixture, including missing inputs and paused coaching. Keep personal data local and hide unapproved repair actions.

### TASK-074 — Fast feedback

Connect morning and post-session forms to the existing ledger. Preserve unknown fields, session IDs, timestamps and corrections. Check that concerns suspend suggestions. Use ten paired scenarios per form, alternating order against the CLI. Target a median below 20 seconds per form with all intended actions correct. Record human results separately from automation.

### TASK-075 — Workout explanations

Show purpose, plan revision, relevant observations and constraints for each session. Identify the source of each claim. Test that missing solver evidence produces an explicit unknown and that a small margin alone never establishes why a workout was selected.

### TASK-076 — Monday review

Use 072 and 075 to summarize adherence, fatigue signals, prior changes and upcoming priorities by local week. Compare 7, 30 and 84 days and show data gaps. Repeated runs on a frozen snapshot must agree. Verify missed uploads, shortened sessions and race weeks without changing the plan.

### TASK-077 — Protected rescue

Revisit the offline TASK-068 prototype under EXP-016. Include following-week checks during candidate selection and preserve completed work, rest, anchors, taper and race locks. Retain the no-proposal fallback. Keep previews disabled until independent validation clears every gate.

### TASK-078 — Approved calendar handoff

After 077 passes, connect the verified preview to the merged TrainingPeaks adapter using the TASK-070 fake first. Bind explicit approval to the exact diff, revision, expiry and control state. Test concurrent edits, retries, pause, partial failure and structured readback. Keep live writes disabled pending a separate release decision and device delivery unverified without evidence.

### TASK-079 — Longitudinal performance

Build comparable-session trends after 072. Display coverage, units, threshold age and device changes. Require EXP-018 for trend interpretation and EXP-020 for retest prompts. Suppress unsupported conclusions and preserve manual CP.

### Phase 6 study questions

- **EXP-016** Compare the frozen EXP-012 prototype with a disruption penalty and following-week checks, changing one factor at a time. Reuse the eight seasons and original recovery, churn, safety and runtime gates.
- **EXP-017** Mask known days in verified history. Compare reconstruction with the current initialization on load errors, interval coverage and missed safety blocks. Keep inferred days separate from observed rest.
- **EXP-018** Compare within-athlete variation in matched stable sessions with changes confirmed by independent benchmarks. Hold out later blocks and report false trend alerts by sport and device.
- **EXP-019** Compare existing matching and candidate rules against independently reviewed session links. Report precision, recall and abstention for doubles, bricks, duplicates, travel and late uploads.
- **EXP-020** Compare existing retest triggers with submaximal signals against subsequent verified CP tests. Measure lead time, false prompts and missed changes by sport and position. Never update CP automatically.
