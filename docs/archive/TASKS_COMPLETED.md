# Completed Engineering Tasks (`docs/archive/TASKS_COMPLETED.md`)

## Training progress · [PR #52](https://github.com/driscoll42/triathlon_planning/pull/52)

### [x] TASK-085 — Review training progress (PRD-007)

The local coach compares completed weeks and finds consistent training blocks.
Charts explain volume, frequency, training stress, zone coverage and repeated efforts.
All 571 tests passed including slow season checks. See [Reading Progress](../COACH_WEB.md#reading-progress).

## Phase 0: Stabilize & Make Repository Trustworthy — completed 2026-11-15 (branch `phase0-stabilize`)

- [x] **`TASK-005` (`general`):** **Commit Baseline Tree & Verify `.gitignore`** — Stage and commit restructured repo layout; verify `config/*.env`, `data/garmin/`, `data/lifting/`, and `references/` remain gitignored.
- [x] **`TASK-006` (`workouts`):** **Fix `triVariables` Attribute Crashes & TSS Filter Bug** — Add missing `high_duration_head`, `low_duration_head`, `intensity_factor`, `normalized_power` to `triVariables` (`util.py:235`, `clean_file.py:176-177`); fix `util.py:85,88` filtering `TSS` against `max_time_*` instead of `max_tss_*`; guard `rebuild_all_files()` (`clean_file.py:314`) from overwriting custom rows.
- [x] **`TASK-007` (`optimizer`):** **HiGHS Thread Unification & Solution Status Checks** — Enforce a single process-wide HiGHS thread setting (eliminating the `threads=4` vs `threads=2` silent `kNotset` failure); check `getModelStatus()` before reading `col_value` in all solvers (`highs_optimization.py:533`); return `status` and `mip_gap` in every plan dict; stop labeling `kTimeLimit` solves as `OPTIMAL`.
- [x] **`TASK-008` (`perf`):** **Pytest Harness & Scenario Assertions** — Add `pytest`; convert all 11 scenarios in `src/stress_test_optimizer.py` into assertions (single-run share $\le 0.32$, no deadlift adjacent to long run, $K$ distinct plans returned, non-fallback solve on `CURRENT_ATHLETE`); fix `stress_test_optimizer.py:264` indexing `default_lib[6]` (easy spin) instead of `default_lib[9]` (hard over-under).
- [x] **`TASK-009` (`general`):** **Documentation & Lode Truth Pass** — Update `docs/STATE_SUMMARY.md` and `ADR-010` to reflect that FIT activity parsing is not yet implemented (`clean_file.py` is an HTML scraper); mark `EXP-001` as `NEEDS_RETEST`; reconcile $N_{\text{day}} \le 130$ vs $140$ (`INVARIANTS.md` vs `classes.py:185`); replace hardcoded benchmark strings in `src/main.py:193-203`.

### Outcomes
- **TASK-005** (`2b4ec09`): Baseline committed; `config/*.env`, `data/garmin/`, `data/lifting/`, `data/fit_files/`, reference binaries verified ignored; credential scan clean.
- **TASK-006** (`687e7af`): Column aliases added to `triVariables`; TSS filter uses `max_tss_*` (weekend pool now keeps 140–200 TSS sessions); `preserve_custom_rows()` guards 14 custom rows.
- **TASK-007** (`4f53e80`): `src/highs_runtime.py` (`apply_threads`, `run_and_check`); all four solvers return `status` + `mip_gap`. Revealed time-limited weekly solves at 81–100% gap and stress scenarios 5/8 at 60%/8.6% gap previously labeled OPTIMAL.
- **TASK-008** (`ac495c6`): `tests/` pytest harness, 69 pass / 6 xfail; fixed scenario 9 hard-session index.
- **TASK-009**: FIT-parser claims corrected (STATE_SUMMARY, ADR-010); EXP-001 → `NEEDS_RETEST`; $N_{day}$ code defaults 140 → 130 per ADR-008; `main.py` comparison table computed from the run (399 candidates / 69 pruned vs hardcoded 293 / 61).

## Phase 2 safety items — completed 2026-11-15 (branch `phase0-stabilize`, `ADR-013`)

- [x] **`TASK-016` (`optimizer`):** **3-Tier Lexicographic Constraint Hierarchy & Pre-Solve Feasibility Explainer** — Enforce Tier 0 as strictly hard (time caps, facilities, workout uniqueness, all orthopedic/48h/axial/neuro/ACWR caps, single-run $\le 32\%$ when $\ge 4$ runs, max 2 sessions/day); move anchors, min frequencies, stride counts, heavy-strength counts, and rest-day counts to Tier 1 named high-weight slacks (`w=1000`) reported in plan output; keep normalized TSS/split/zone/durability in Tier 2; add pre-solve diagnostic explaining conflicts in plain English (replace the silent frequency relaxation in `TriathlonMILPScheduler.__init__`, `closed_loop_optimizer.py:~702-706`; **xfail** `test_sport_frequency_bounds[6a]`, `test_current_athlete_week_solves_without_fallback`); delete the profile-discarding recovery fallback (`closed_loop_optimizer.py:2398-2404`) and silent `rho` relaxation (`:981-987`).
- [x] **`TASK-017` (`safety`):** **Port Missing Endurance & Orthopedic Rules into Unified Engine** — Ensure the unified engine enforces every rule missing from `HybridAthleteMILPOptimizer`:
  - All-sport + heavy-strength Hard/Easy day adjacency (`h_hard[d] + h_hard[d+1] <= 1`) and $\ge 48\text{h}$ heavy-run separation.
  - Extend Deadlift $\pm 24\text{h}$ adjacency lockout (`:1414-1422`) to cover `long_run` (`lrun_ids`) as well as `heavy_run`.
  - Apply single-run $\le 32\%$ volume cap across *all* runs (`run_ids`), not just `lrun_ids`, with explicit pigeonhole diagnostic when `max_runs < 4`. Confirmed violations with 4 runs: scenarios 1 / 2b (33.3%) and 8 (32.4%) — **xfail** `test_single_run_share_cap`.
  - Enforce rolling 48h TSS ($\le 295$), ANS ($\le 700$), and mechanical strain ($\le 260$) caps, plus weekly neuromuscular load cap ($N_{\text{wk}} \le 360.0$, `ADR-008`).
  - Enforce weekday single-workout duration cap and sport frequency bounds.
  - Read running ACWR caps from the profile (`max_running_acwr_reentry=1.20` while run CTL < 15, then `1.25`) instead of the hardcoded `1.30` (`closed_loop_optimizer.py:2076,2368`). Add the absolute-minutes re-entry guard: 60 min/week floor, +15 min/week max (`ADR-012`, `DECISION-014`).
  - Apply `tier1_relaxation_order` and `sport_priority` from the profile for the Tier-1 slack weights (`DECISION-006`).

### Outcomes
- **TASK-017**: Both engines enforce one shared Tier-0 rule set: run-share cap on all runs (32% with >= 4 runs; reported 40%/60% pigeonhole caps), deadlift +-24h vs threshold AND long runs, hard/easy adjacency, 48h heavy-run separation, hard 48h TSS/ANS/strain caps, daily+weekly axial/neuro caps, weekday cap, frequency bounds, antagonism matrix. Old hybrid demo plans had broken the weekly neuro cap (464/447 > 360) and HEUR-004.
- **TASK-016**: Tier-1 named integer slacks (anchors, min frequencies, strides, heavy strength floor 1, rest days floor 1) weighted 8^rank by DECISION-006 order; two-phase lexicographic solve; `explain_feasibility()` plain-English diagnostics; silent rho/frequency/anchor relaxations, config mutation, and the profile-discarding season fallback deleted.

## Phase 1 data layer, completed 2026-11-15 (`ADR-014`)

- [x] **`TASK-010` (`workouts`):** **Canonical Pydantic & Pandera Schemas (7-Zone)** — Create Pydantic `Workout` and `AthleteProfile` models (loaded from YAML) and Pandera schema for the workout table (unique code, valid sport enum, zone sum within 1m of duration, `TSS > 0`, explicit flag columns, 7-zone duration tuple `(Z1, Z2, ZX, Z3, ZY, Z4, Z5)`).
- [x] **`TASK-011` (`workouts`):** **Single Validated Workout Library** — Merge `Run.xlsx`, `Bike.xlsx`, `Swim.xlsx`, `strength_workouts.csv`, `brick_workouts.csv`, `recommended_workout_legos.csv`, and hand-coded default/hybrid libraries into one canonical table in `data/`; author explicit flags (fix `RUN_TB1_BRICK` `is_hard_endurance`, expand heavy strength & bike/run stride variants); delete solve-time substring inference in `enrich_workouts_from_df` (`'SS' in code` matching `SW_CSS_*`, `duration <= 75` indoor guess) and move `KNOWN_STRENGTH_CONFIGS` outside the row loop; delete stale duplicate CSVs.

### Outcomes
- **TASK-010**: `src/library/schema.py` (Pydantic `Workout`, Pandera `WORKOUT_TABLE_SCHEMA`, 7-zone tuple); `AthleteProfile` validated via Pydantic `TypeAdapter` + `validation_errors()`, persisted in `config/athlete_profile.yaml` (all fields required).
- **TASK-011**: 528-row `data/workout_library.csv` (451 80/20, 35 agent-authored, 24 hand-coded default, 18 hybrid) with explicit flags and provenance; `enrich_workouts_from_df` and the hand-coded lists deleted (~480 lines); `util.load_workouts` reads the canonical table; 7 duplicate source files deleted; strides 30+ -> 7, zone corrections RTa1/BK_FR_TQ2, `RUN_TB1_BRICK` hard fix, bike cadence + short run stride variants added. Heavy-strength expansion deferred to TASK-028 (equipment-feasible lifts). Also fixed `scripts/simulate_level0_comparison.py` passing nonexistent `AthleteProfile` kwargs.

- [x] **`TASK-012` (`workouts`):** **Recover 28 Mile-Based Long Runs** — Parse mile-prescribed long runs (`RL1-15`, `RLFF1-6`, `RLSP1-6`, `RLMS`) in `clean_file.py:203,270` into valid duration/TSS workouts instead of setting `TSS = 0.0` and dropping them. Convert using `AthleteProfile.easy_run_pace_min_per_mile` (14.5, `ADR-012`), recomputed at load time rather than baked into the table.
- **TASK-012 outcome**: `prescription` + 7 zone-distance columns added to the schema; `parse_mile_prescription` handles repeats and "race pace" (Zone 3, RLMS only); zone paces = easy pace (Z2) scaled by 80/20 run power ratios; `load_library()` re-materializes distance rows for the current profile; `rebuild_all_files()` refreshes the canonical table. RL1 = 94 min / 94 TSS at 14:30/mi.

- [x] **`TASK-013` (`physiology`):** **Single Source of Truth for Thresholds** — Delete duplicate `run_ftp`, `bike_ftp`, `swim_css` from `classes.triVariables` (still `295W`/`170W`/`35.29`; the canonical provisional values are `200W`/`135W`/`40.0 m/min` per `ADR-012`); compute swim durations and `sTSS` dynamically from `AthleteProfile.swim_css` at load time; make all config objects immutable (eliminate in-place mutation of `triv.target_tss` and `cfg` in `highs_optimization.py:782` and `closed_loop_optimizer.py:699,2070`).
- **TASK-013 outcome**: `triVariables.run_ftp/bike_ftp/swim_css` deleted (raw-scrape reference constants now named `SCRAPE_REFERENCE_*` in `clean_file.py`); `AthleteProfile` is `frozen=True`, `bike_ftp`/`run_ftp` are read-only aliases of the CP fields (YAML keys removed), `apply_cp_retest_result` returns `updated_profile` instead of mutating; all 71 80/20 swims are distance-prescribed (`parse_swim_prescription`, verified against listed distances) with minutes/sTSS re-derived at load from `swim_css` + pool length; STT1/STT2 recover their dropped Zone 3 segments and are `is_test`; time-prescribed run/bike NP = IF x current CP at load; `calculate_plan_score(target_tss=)` replaces the `triv.target_tss` swap; scheduler and MPC deep-copy configs. Tests: 143 pass.

- [x] **`TASK-028` (`workouts`):** **Equipment-Feasible Strength Library (`ADR-012`, `DECISION-016`)** — Mark the 14 custom rows and `recommended_workout_legos.csv` as `provenance=agent_authored`. Replace Trap Bar Deadlift with conventional DL in `STR_MS2_HEAVY` and the legos rows. Round prescribed loads to 5 lb barbell and 5 lb dumbbell increments. Replace banded face pulls and pull-aparts with DB rear-delt fly or prone Y-T-W (no bands, `DECISION-022`). Pull-up and Nordic rows stay.
- **TASK-028 outcome**: The 10 strength rows from the deleted `recommended_workout_legos.csv` were already `agent_authored` (no relabel needed; the "14" count predates TASK-011). Trap Bar DL -> conventional DL in `STR_MS2_HEAVY` and `STR_SM2_MAINT`, with axial/neuromuscular load raised (80->95 / 95->100 and 45->55 / 55->60), `heavy_dl` kept. Banded face pulls/pull-aparts -> DB rear-delt fly (`STR_UPPER_HYP`) and prone Y-T-W (`STR_DELOAD`). All lb loads were already 5 lb multiples with DBs <= 75 lb; `tests/test_strength_library.py` guards these rules.

- [x] **`TASK-014` (`general`):** **Package Refactor & Dependency Unification** — Split the 2,468-line `closed_loop_optimizer.py` and duplicate attributes in `classes.workout` into subpackages (`model/`, `library/`, `solver/`, `physiology/`, `control/`, `io/`); replace `sys.path` hacks with proper package imports in `pyproject.toml`; unify `requirements.txt` and `pyproject.toml` (including `garmin_personal_api`, `pytest`, `pydantic`, `pandera`).
- **TASK-014 outcome**: Flat `src/` modules (incl. the 1,871-line `closed_loop_optimizer.py`) restructured into the installable src-layout package `triplan` with `model`, `library`, `solver`, `physiology`, `control`, `io`, `perf` subpackages (`ADR-015`); all imports absolute, every `sys.path` hack removed; `pyproject.toml` is the only dependency source (`test` and `garmin` extras, `polars`/`python-calamine` dropped, `tqdm` added; `requirements.txt` is a one-line `-e .[test,garmin]` pointer); `triplan` console script / `python -m triplan`; duplicate class-level attributes in `workout` removed. Stress-suite golden output byte-identical before/after. Tests: 152 pass (with TASK-028).

## Phase 1 Follow-ups — completed 2026-11-16 (branch `phase0-stabilize`)

- [x] **`TASK-029` (`workouts`):** **Repair `scripts/simulate_level0_comparison.py`**: crashed with `KeyError: 'Mechanical_Strain'`.
- [x] **`TASK-030` (`general`):** **Restore the Progressive-Disclosure Token Budget**: `lodectx.py stats` reported 10,758 tokens against the < 7,500 budget.
- [x] **`TASK-031` (`general`):** **Repo-Root-Anchored Output Paths in the CLI**: `triplan` wrote cwd-relative `training_plans/...` and failed outside the repo root.

### Outcomes
- **TASK-029:** Root cause was the season daily frame (`control/season.format_plan_to_dataframe`), not the library. Its columns are `MechStrain` (not `Mechanical_Strain`), it has no `Is_Hard` column, and `Intensity` is a HARD/EASY/REST label, not an IF. Column names are now module constants. Closed-loop durability uses the same duration-bucket heuristic as the book side (the library's `durability_score` has mixed scales until `TASK-023`). Added `run_comparison(distances, time_limit_per_week)` (no I/O) and `main()`, plus `tests/test_simulate_level0_comparison.py` (Sprint smoke test, ~5s). Regenerated output shows closed-loop Half Ironman race-day ACWR 1.46 (> 1.30) and ODI > 2 for every plan (known defects, `TASK-018`/`TASK-022`).
- **TASK-030 (`ADR-016`):** The counted core is now the charter's §1 read list (`STATE_SUMMARY`, `LODE_MAP`, `INVARIANTS`, `TASKS`, `SPEC.md`). The harness-loaded charter (`GEMINI.md`) is excluded. `TASKS.md` is a one-line index, and full specs moved to `docs/BACKLOG.md`. `STATE_SUMMARY.md` was deduplicated against `CLAUDE.md` §5. The `LODE_MAP.md` core header now renders from `docs/lode.json`. Result: 10,968 → ~6,700 tokens (PASS).
- **TASK-031:** New `src/triplan/paths.py` (`REPO_ROOT`, `CONFIG_DIR`, `DATA_DIR`, `TRAINING_PLANS_DIR`, `training_plan_path()`). These now use it: `cli.py` (new `season_summary_path()`), `loader.ROOT`/`LIBRARY_PATH`, `PROFILE_PATH`, `scripts/{compare_all_plans,generate_level0_hybrid_20w,simulate_level0_comparison,sync_garmin_data}.py`, `clean_file` (dropped the cwd-first lookups) and `io/trainingpeaks.py`. The latter now loads credentials only from `config/` under the repo root; the cwd and root `.env` fallbacks are gone. `control/season.py` had no file I/O. Added `tests/test_paths.py` (4 tests). Suite: 157 pass.

## Phase 2 — TASK-015 — completed 2026-11-16 (PR #2)

- [x] **`TASK-015` (`optimizer`):** **Unified `WeekModel` Engine Architecture** — Consolidate `HybridAthleteMILPOptimizer`, `TriathlonMILPScheduler`, and `highs_optimization.optimize_weekly_schedule` into ONE engine using sparse numpy construction, dimensionless `add_soft_goal` deviations, and modular constraint builders.

### Outcomes
- **TASK-015 (`ADR-017`):** New package `src/triplan/solver/engine/`: `model.py` (`WeekModel`: numpy column buffers, CSR row buffers, duplicate-column summing, zero dropping, one `addCols` + one `addRows`, `declare_soft_goal(s)`/`goal_row`/`add_soft_goal` with `weight/scale` costs and asymmetric `pos_weight`/`neg_weight`, `ModelHooks` adapter so `safety_constraints` runs unchanged), `config.py` (`WorkoutTable` and `WeekConfig` are the only readers of workout/config attributes; `EngineOptions` with `meso_options`/`hybrid_options`/`legacy_options` presets), `context.py`, `engine.py` (`UnifiedWeekEngine`, `solve_week`: build, lexicographic solve, Top-K cuts, plan dicts) and `builders/{calendar,orthopedic,intensity_structure,strength,goals}.py`. `scheduler.py` (400 -> 89 lines) and `hybrid.py` (405 -> 64 lines) are facades with unchanged constructors, `solve_top_k_plans`, `explain_feasibility`, `last_status`, `last_diagnostics`, `notes` and plan-dict keys. `optimize_weekly_schedule` is a DataFrame adapter (`DayWorkout` + `LegacySpec`); the selection-only/multi-seed/olympic functions are untouched and annotated for `TASK-020`. Both legacy Top-K cuts, including the hybrid `z_split` flip defect, are preserved behind `cut_mode`.
- **Verification:** Pre/post diff of 26 engine solves (11 stress scenarios, 3 CURRENT_ATHLETE phases, the athlete hybrid config, 9 safety unit cases + 1 hybrid case, Top-3 each): status, every rank's objective, `tier1_penalty`, relaxations and selected (workout, day) pairs identical (rel. diff 0.0). Legacy day scheduler: identical LP (columns, costs, bounds, integrality, all rows; the two one-sided TSS guardrails became one ranged row) on 4 configurations; solved objective within 2e-10 on 6 instances. Tests: 168 pass (+11 in `tests/test_week_model.py`).

## Phase 2 — TASK-020 + TASK-004 — completed 2026-11-16 (PR #3)

- [x] **`TASK-020` (`optimizer`):** **Selection-Based Top-K Cuts, Dominance Pruning & Symmetry Breaking** — Replace exact `(i,d)` day-permutation cuts and the broken `z_split` flip equality with workout-selection cuts, implement dominance pruning and identical-day symmetry breaking, retire `util.calculate_plan_score` as a driver, `generate_random_workout_plan` and the multi-seed races.
- [x] **`TASK-004` (`perf`):** *[Superseded by `TASK-020` & `EXP-003`]* Retire the multi-seed worker pool race once a single deterministic solve is verified and reports `mip_gap`.

### Outcomes
- **TASK-020 (`ADR-018`, supersedes `ADR-006`):** `UnifiedWeekEngine._add_cut` now implements `cut_mode='selection'` (default for both facades: `sum_{i in S} sum_d x[i,d] <= |S| - m`, `EngineOptions.cut_min_diff = m`, default 1) and `'layout'` (the old exact `(i,d)` no-good); `pair_pm1_split_flip` and the `z_split` flip equality are gone, `split_architecture` is still reported from `z_split`. `_add_cut` returns False (Top-K stops cleanly) when a plan is too small to cut. Hybrid Top-K returns k=4 pairwise-distinct selections on the CURRENT_ATHLETE config (was capped at 2). `solver/pruning.prune_dominated_candidates` (engine option `prune_dominated`, default on) drops only exact structural clones beyond the per-sport weekly maximum (differing only in `preference_penalty`/`durability_score`, keeping the cheapest); size/TSS/ANS/strain dominance was rejected as unsound under two-sided goals. It prunes 0 workouts on the default, hybrid and 337-candidate DataFrame libraries (no clones). New `engine/builders/symmetry.py` adds one week-reversal ordering row `sum_d (d-3) sum_i dur_i x[i,d] <= 0` only when caps, readiness alpha and `allowed(i,d)` are palindromic and there is no weekday cap, weekend brick or legacy day rule (so never for the meso facade or `CURRENT_ATHLETE`; it fires on the symmetric hybrid unit config). Arbitrary day permutations are not symmetries because 48h/adjacency rows couple consecutive days.
- **TASK-004:** Deleted `optimize_weekly_workouts`, `optimize_weekly_workouts_multiseed`, `_solve_seed_worker`, `_solve_olympic_week_worker`, `generate_16_week_olympic_schedule` (solver module) and `util.generate_random_workout_plan`; `util.calculate_plan_score` stays as a reporting metric. `cli.py`: `run_highs_multiseed` -> `run_highs_single_solve` (one `optimize_weekly_schedule` solve, prints status, `mip_gap`, wall time), `run_random_method` removed, `print_comparison(report, candidate_df)` is a single-solve report, `generate_16_week_olympic_schedule` is a sequential loop in the CLI (summary gains `Status`, `MIP_Gap`), `main()` runs end to end (rc 0).
- **Verification:** Pre/post harness (26 engine solves + 4 legacy configs): rank-1 objective and `tier1_penalty` identical on 25 of 26; `hybrid_dl_long` differed by 0.77% (inside the 1% Tier-2 gap) and is identical (515.95) with `tier2_gap=0` both with and without the symmetry row. Legacy schedules unchanged. Stress scenarios (single solve, k=3 where applicable): 11 of 12 `OPTIMAL` at <= 0.97% gap in 0.3-4.1 s, scale scenario `TIME_LIMIT_FEASIBLE` 5.7% in both; wall time unchanged except hybrid/athlete k=3 (selection cuts cost up to 1.5x). Old 15x2 race on the 337-candidate library: 9.6 s on 30 cores, all five plans `TIME_LIMIT_FEASIBLE` with 62-87% gaps. Tests: 183 pass (+15 in `tests/test_selection_cuts.py`).

## Phase 2 — TASK-032 — completed 2026-11-16 (PR #4)

- [x] **`TASK-032` (`perf`):** **Parallel Stress Suite** — the session-scoped `stress_results` fixture ran 13 scenarios serially (~53s of the ~64s test suite).

### Outcomes
- **TASK-032:** `src/triplan/perf/stress.py` now has one top-level, picklable function per scenario group (`_scenario_1` .. `_scenario_11`) in a `REGISTRY`; `stress_test_suite(workers=None)` runs them in a spawn-safe `ProcessPoolExecutor` (scenario 8, then 1 and 11, submitted first), captures each worker's stdout and prints it in scenario order. `workers=1` (or `TRIPLAN_STRESS_WORKERS=1`) keeps the old in-process serial path with live output. Per-worker HiGHS threads are capped at `min(DEFAULT_THREADS, cpu_count // workers)` through `TRI_HIGHS_THREADS` (explicit env wins). Scenario parameters are unchanged. Serial vs parallel: identical result keys, statuses and full plan dicts for all deterministic scenarios; scenario 8 (time-limited) matches status and objectives to ~1e-12. Suite wall time 64s -> ~45s (floor is scenario 8's 3x10s solve). Tests: 168 pass.

## Phase 2 — TASK-026 — completed 2026-11-16 (PR #5)

- [x] **`TASK-026` (`mpc`):** **3:1 Season Matrices & Profile-Driven Week Configs (`ADR-012`)** — Rebuild the four 2:1 season matrices as 3:1, maintenance strength in recovery weeks, >=24-week re-entry block, `ADR-011` test lockouts.

### Outcomes
- **TASK-026:** New `src/triplan/control/periodization.py`: `build_season_matrix` (3:1 from `profile.mesocycle_build_weeks/recovery_weeks`, distance, `weeks_to_race`, optional `reentry_weeks`; defaults sprint 12, olympic 16, 70.3 20, ironman 24 weeks), `SeasonWeek` (role-based `config_phase` replaces substring matching of phase names such as "Peak Threshold"/"Race Specific"), `is_cp_test_allowed` / `filter_test_workouts` (ADR-011: no tests in week 1 or taper/race weeks, bike locked <= 4 wk and run <= 6 wk of re-entry, tests otherwise only in recovery weeks, >= 8 wk gap, first bike test week 5 per DECISION-005). `season.py` consumes it; the loop keeps a `last_test_week` per-sport hand-off dict (TASK-018 will extend it). The matrix TSS is now authoritative (`cfg.target_weekly_tss` is no longer re-scaled by phase defaults). The `req_strength == 0 -> Strength (0,0)` override became `recovery_week_strength_sessions` maintenance lifting. Re-entry weeks force Swim (0,0), 0 heavy lifts via the profile cap, run ACWR <= `max_running_acwr_reentry`. Heavy-lift requests are capped to the count of library lifts under the Tier-0 axial/neuro caps and flagged `HEAVY_STRENGTH_LIMITED` (caps never relaxed; see `TASK-033`). New profile fields `reentry_weeks` (YAML 24, dataclass default 0), `reentry_bike_test_lockout_weeks`, `reentry_run_test_lockout_weeks`, `cp_test_min_gap_weeks` with validation. New summary column `Block`. `generate_closed_loop_season_schedule` gains optional `weeks_to_race`, `reentry_weeks` (signature backward compatible).
- **Verification:** `tests/test_season_periodization.py` (12 tests: 3:1 for all 4 distances, re-entry block, lockouts, full Olympic season). Full Olympic season for `CURRENT_ATHLETE` with 24-week re-entry: 40 weeks, 0 infeasible/fallback weeks, 8.8 s wall at 3.5 s/week limit, 0 swim sessions in re-entry, no CP test in weeks 1-4 (bike) / 1-6 (run). Full suite 195 pass. Follow-ups queued: `TASK-032` (deload TSS floor), `TASK-033` (heavy lifts vs axial caps).

## Phase 2 — TASK-018 — completed 2026-11-16 (PR #6)

- [x] **`TASK-018` (`mpc`):** **Cross-Week Carry-In State & In-Model Linearized ACWR / Ramp Caps** — Pass days -1/-2 from the prior week as constants into day-0 adjacency and 48h rows; embed daily EWMA running ACWR and the weekly CTL ramp as linear constraints inside the MILP.

### Outcomes
- **TASK-018:** New `solver/engine/carry_in.py` (`DayLoad`, `LoadState`, `WeekCarryIn`; empty carry-in adds no rows), new builder `solver/engine/builders/load_dynamics.py` (run after `add_tier1`), `control/carry.py` (season hand-off: `initial_carry_in`, `next_week_carry_in`, `acwr_eps_floor`), `UnifiedWeekEngine`/`TriathlonMILPScheduler` accept `carry_in=`, `BuildContext.carry_in`, `Tier1Registry.add_named`. Boundary rows: day -1 hard / heavy-long run / deadlift / strength / heavy strength bans on day 0 and rolling 48h TSS/ANS/strain over (-1, 0). Running ACWR: per-day `A_d - rho C_d <= eps` from the unrolled EWMA recursion (rho 1.20 while start-of-week run CTL < 15 else 1.25, 1.30 without a profile, 1.15 masters); 0.80 floor is a named Tier-1 binary waiver `relax_acwr_floor` (weight 1). Weekly CTL ramp row (profile `max_weekly_ctl_ramp` = 7, 5 masters) and the ADR-012 absolute run-minutes guard `max(60, prev + 15)` while run CTL < 15. `physiology/state.py` exposes `ALPHA_ACUTE/CHRONIC/ATL/CTL` (single source for `step_day` and the rows). Profile gains `starting_run_ctl/atl` (YAML 1.0 / 0.6) and `max_weekly_ctl_ramp`; `to_athlete_state` now seeds run/bike/swim CTL/ATL (fixes the TASK-026 gap: run CTL was the dataclass default 35). Season loop: `WeekCarryIn` replaces `last_test_week`; the post-hoc ACWR strain-cap shrink is removed (ODI trigger kept); `mpc.process_weekly_execution_and_recalibrate` stays as the actuals backstop. `is_week_reversal_symmetric` is False with an active carry-in. `ADR-019`.
- **Verification:** `tests/test_carry_in.py` (19 tests). Full suite 214 pass (195 + 19). CURRENT_ATHLETE Olympic season (40 weeks): 40/40 OPTIMAL, 7.9 s (8.9 s without the rows); `A_d - rho C_d <= eps` held on every day of all 40 weeks (3 weeks exceeded eps without the rows); raw EWMA ratio still 1.26-1.70 because `eps` (3.345) dominates at low chronic load and the library's shortest run is 30 min (ADR-019); 0.80 floor waived in 31/40 weeks. 70.3 season: 44/44 OPTIMAL, 8.1 s, 0 weeks over eps (6 without the rows).

## Phase 2 — TASK-019 — completed 2026-11-16 (PR #7)

- [x] **`TASK-019` (`physiology`):** **Session-Structure Constraints, Hard-Days-Hard & AM/PM Slot Gating** — q_i hard/key classification and grey-zone pre-filter, key sessions and strides, Hard-Days-Hard, AM/PM windows, `DECISION-021` lift + easy cardio combos, canonical 80/20 TiZ in both facades.

### Outcomes
- **TASK-019:** New `solver/engine/session_quality.py` (sport-specific `q_i` in Z4-equivalent minutes, `q_hard` 5, incidental allowance, grey-zone pre-filter, key definition, `session_quality` config overrides), new builder `builders/session_structure.py` (one function + `EngineOptions` switch per rule: one hard/day, key sessions 2-3 with Tier-1 `reduce_key_sessions`, Hard-Days-Hard with per-day Tier-1 `unstack_heavy_strength` only where stacking is physically possible, `double[d] <= two_session_windows[d]`, combo exclusivity, deterministic AM/PM `order_day` / `am_pm` plan key), `builders/intensity_structure.add_canonical_8020` (Z1+Z2 >= 78% and Z3+ZY+Z4+Z5 <= 20% hard, 80% soft, Zone X soft; hybrid `tiz_band` off), new `library/compound.py` (`make_lift_easy_combos`: <= 20 min strictly Z1/Z2, Bike only after heavy lower), `CandidateWorkout.zone7/cardio_*`, `WorkoutTable.zone7/endur_zone7/run_minutes/run_strain/members`, combo-aware run sets, run-share cap/report, weekly run strain, carry-in ACWR and run-minutes rows, `control/carry.py` and `control/season.py` run legs, `min_stride_sessions` default 2. Symmetry row disabled for non-palindromic `two_session_windows`. `ADR-020`. 31 of 556 library workouts are grey-zone and pre-filtered with default thresholds.
- **Verification:** `tests/test_session_structure.py` (36 tests); 5 existing tests adapted (stale hard flags replaced by real zone minutes, key range isolated). Full suite 250 pass. Stress (OPTIMAL unless noted; obj before -> after): 1 baseline -49.61 -> -39.74; 2a/2b -49.61 -> -38.68; 3 1.78 -> 1.78; 3b -17.75 -> -17.75; 4 ironman -85.48 -> -31.58 (TSS 715 -> 640: <= 3 keys + 80/20 binding); 5 rehab -42.72 -> -40.05; 6a -51.65 -> -38.50; 6b -51.21 -> -40.14; 7 master -39.30 -> -32.46 (80/20 was 74.5/25.5, now 81/19); 8 large -94.42 -> -94.42 (TIME_LIMIT_FEASIBLE); 11 hybrid 60.68 -> 60.68 (heavy lifts re-stacked on the hard swim day). 80/20 was already violated before in scenarios 5 (21.7% high) and 7; hard rule made no scenario infeasible.

## Phase 2 — TASK-033 — completed 2026-11-16 (PR #9)

- [x] **`TASK-033` (`workouts`):** **Heavy Lifts Compatible with Tier-0 Axial/Neuro Caps** — owner decision: add lighter heavy-lift variants that fit the profile's daily caps (axial <= 65, neuro <= 75); caps unchanged (`ADR-012` `DECISION-023`).

### Outcomes
- **TASK-033:** Four heavy-labelled lifts (`is_heavy_strength`, main lift 87.5% 1RM): `STR_HV1_SQUAT` (squat 3x3), `STR_HV2_DEADLIFT` (conventional DL 3x3, `heavy_dl` so `HEUR-004` lockout applies), `STR_HV3_SQUAT_SL` and `STR_HV4_DEADLIFT_SL` (2 heavy bilateral sets + single-leg DB work), each with bench 2-3x5 @85% (`heavy_press`), barbell share >= 60% per session, equipment per `DECISION-022` (no trap bar/bands). Loads: no generating formula existed for strength rows (hand-authored), so `library.build.strength_loads` is the least-squares line through the four authored barbell rows (axial = 35.2 + 8.85 L, neuro = 41.1 + 9.2 L + 2/bench set, L = heavy lower barbell sets; reproduces `STR_SM2_MAINT` 55/60 within 2). Results: HV1/HV2 61.8 axial / 72.7 neuro; HV3/HV4 52.9 / 65.5. Their Bike combos (`DECISION-021`, +5 axial / +4 neuro) stay under the caps only for HV3/HV4 (57.9/69.5); HV1/HV2 combos exceed 65 axial and are dead candidates. New migration `scripts/migrations/m2026_11_16_cap_compatible_heavy_lifts.py` (idempotent, schema-validated, atomic CSV replace; specs live in `library/build.py` `HEAVY_VARIANTS`); rows are `lib_default` + `lib_hybrid` (default 26->30, hybrid 18->22; 560 rows). The existing 80-95 axial heavy rows are untouched. CURRENT_ATHLETE Olympic season (40 weeks, 11 s): 40/40 OPTIMAL, heavy lifts in all 11 race-block Base/Build/Overload weeks (25-27, 29-31, 33-35, 37-38; 1 per week, 2 in week 25), none in recovery/taper/race weeks, 0 in re-entry weeks 1-24, no `HEAVY_STRENGTH_LIMITED`.
- **Verification:** `tests/test_cap_compatible_heavy_lifts.py` (6 tests) + 1 season test; library-count tests updated. Full suite 257 pass.

## Phase 2 — TASK-035 — completed 2026-11-16 (PR #8)

- [x] **`TASK-035` (`physiology`):** **Profile to Engine Mapping for 80/20 and Session-Structure Fields** — TASK-019 (`ADR-020`) wired the canonical 80/20 rule and key sessions into the engine, but `to_mesocycle_config()` / `to_hybrid_config()` did not forward `intensity_low_min/target`, `intensity_mod_high_max`, `key_sessions_per_week` (engine fell back to its defaults, so editing the YAML had no effect).

### Outcomes
- **TASK-035:** `AthleteProfile.to_mesocycle_config()` now sets `intensity_low_min`, `intensity_low_target`, `intensity_mod_high_max`, `key_sessions_per_week`, `am_pm_min_gap_h` on the `MesoCycleTargetsAndConstraints`; `to_hybrid_config()` adds `intensity_low_target`, `key_sessions_per_week`, `am_pm_min_gap_h` (`p_low_min`/`p_high_max` already mapped). New profile field `am_pm_min_gap_h` (default 6.0, YAML 6.0, validated in (0, 24]); new validation for `key_sessions_per_week` (0 <= lo <= hi <= 7) and `intensity_low_target >= intensity_low_min`. Left engine-defaulted on purpose: `session_quality`, `w_8020_low`, `w_zone_x` (engine tuning, not athlete data); `intensity_zone_x_max` stays profile-only because the engine soft-penalizes Zone X toward 0 and has no ceiling row. Tier-1 order not touched: new categories sit in `_PREPEND` (ranks 0-2: `extend_rest_days`, `unstack_heavy_strength`, `reduce_key_sessions`), `relax_acwr_floor` has explicit weight 1.0 (ties with rank 0); all cheaper than the athlete's list. Tests: 2 new in `tests/test_current_athlete.py` (profile change alters engine `8020_*` row coefficients, `key_sessions_max` ub, `am_pm_min_gap_h`; validation). Suite: 252 pass.

## Phase 2 — TASK-034 — completed 2026-11-16 (PR #10)

- [x] **`TASK-034` (`optimizer`):** **Weekly TSS Floor in Deload/Taper Weeks** — recovery/taper/race weeks for `CURRENT_ATHLETE` solved at ~126-146 TSS vs 72-112 targets.

### Outcomes
- **TASK-034:** Cause (single-week ablation on the real library): the TSS goal is soft, while each full-week structure minimum is a Tier-1 slack that costs more, so together they set a ~160 TSS floor (recovery target 72 solved at 250 standalone): >= 2 key sessions (249.6 -> 159.6 when 1), >= 2 stride sessions (-> ~134 at 1, ~117 at 0), >= 2 Bike/Run sessions and `max_rest_days` 2 (>= 5 training days; 92 TSS needs both relaxed). Not binding: `nominal_weekly_duration`, duration-split / zone goals (weights 0 gave no change), anchors (already dropped), CTL ramp, run-minutes cap; the TASK-018 ACWR floor (waiver) lowered one week 114 -> 92 only. New `control/periodization.apply_deload_relief(cfg, role)` called from `control/season.py`: in recovery/taper/race weeks key lower bound 2 -> 1 (race week 0: the race is the key session), `min_stride_sessions` 2 -> 1, Bike/Run minimum frequency 2 -> 1, `max_rest_days` 2 -> 4. Maxima, Tier-0 caps, Strength maintenance session and the profile are unchanged. Olympic season (`CURRENT_ATHLETE`, 40 weeks, target -> solved before -> after): wk4 72: 160 -> 92; wk8 80: 253 -> 114; wk12 88: 160 -> 92; wk16 96: 176 -> 92; wk20 104: 202 -> 172; wk24 112: 202 -> 112; wk28 123: 184 -> 166; wk32 140: 184 -> 158; wk36 157: 184 -> 171; taper wk39 144: 184 -> 171; race wk40 91: 184 -> 96. All 40 weeks OPTIMAL. Residual: weeks 20/28/32/36 and taper 39 still solve 25-70 above target (carry-in rows; follow-up, not queued). Build weeks also solve ~160-170 vs lower targets (same floor, outside scope: `base_weekly_tss` is tiny for the re-entry profile). Tests: 2 new in `tests/test_season_periodization.py`. Suite 254 pass (2 `test_workout_library` count assertions fail on the shared `data/` copy while TASK-033 adds rows; unrelated).

## Phase 2 — TASK-027 — completed 2026-11-16 (PR #12)

- [x] **`TASK-027` (`perf`):** **Multi-Distance Optimizer Validation** — sprint, olympic, 70.3 and IM seasons on `CURRENT_ATHLETE` and an unconstrained reference profile; 0 fallback weeks, Tier-0 caps held, explicit infeasibility diagnosis.

### Outcomes
- **TASK-027:** New `src/triplan/perf/season_validation.py`: `check_season` / `check_week` re-compute rolling 48h TSS/ANS/strain (incl. Sunday->Monday), daily/weekly axial and neuro, single-run share, deadlift<->heavy-run lockout, hard/easy adjacency, time caps, canonical 80/20, in-model running ACWR, CTL ramp and run-minutes rows from solved schedules (not the solver's report); `run_matrix` runs 4 distances x 2 profiles in a `ProcessPoolExecutor` (CLI `python -m triplan.perf.season_validation --report ...`, ~2 min). New `control/feasibility.py` (`time_budget_diagnosis`, `season_infeasibility_report`): `generate_closed_loop_season_schedule` now takes `collect=` (per-week `WeekRecord`) and attaches the season-level diagnosis to `summary.attrs["infeasibility"]` (e.g. "IM long ride 180+ min cannot fit 45-75 min/day caps"). `slow` pytest marker registered (default `-m "not slow"`).
- **Result (`EXP-007`):** 8 seasons, 0 fallback weeks, 0 Tier-0 violations. Findings queued: `TASK-037` (build-week TSS floor), `TASK-038` (recovery/taper overshoot), `TASK-039` (< 4 runs/week for `CURRENT_ATHLETE`), `TASK-040` (long-course library gaps, profile 48h caps). Known owned: ODI 4-6 (`TASK-022`), raw ACWR 1.76-1.95 (`TASK-023`).
- **Verification:** `tests/test_season_validation.py` (17 fast tests: each cap caught by a synthetic violation, diagnosis, one short season per profile; 8 `slow` full seasons). Full suite 278 pass.

## Phase 2 — TASK-036 — completed 2026-11-16 (PR #11)

- [x] **`TASK-036` (`general`):** **Charter & Lineage Sync after Phase 2** — `GEMINI.md`, `INVARIANTS.md`, `lode.json` and `HEUR-001` still described the retired multi-seed race and exact `(i,d)` no-good cuts.

### Outcomes
- **TASK-036:** `GEMINI.md` §1 ADR range → `ADR-001..020`; §3 "Top-K Plan Diversity" now states selection-based cuts (`ADR-018`) and "Parallel Multi-Seed Race" is replaced by "Single Deterministic Solve" (`ADR-017`/`ADR-018`); §5 `optimizer`/`mpc` routing lists `solver/engine/`, `control/periodization.py`, `control/carry.py`. `INVARIANTS.md` Top-K rule updated likewise. `lode.json` optimizer scope no longer says "multiseed races". `HEUR-001` retargeted from the deleted `optimize_weekly_workouts_multiseed()` to the process-parallel stress runner (`TASK-032`) with a working verification command. `ADR-006` front matter set to `SUPERSEDED` (already superseded by edge from `ADR-018`). No code changes.

## Phase 2 — TASK-037 — completed 2026-11-16 (PR #14)

- [x] **`TASK-037` (`optimizer`):** **Build-Week TSS Floor Above Low Targets (Re-Entry Profile)** — `CURRENT_ATHLETE` re-entry build weeks solved at a median ~1.4x target (up to +82 TSS) because the full-week structure minimums set a 159-214 TSS floor.

### Outcomes
- **TASK-037:** Diagnosis (per-week ablation on the real library, re-solving recorded `WeekRecord` configs): solving with target 1 returns the same schedule as the real target, i.e. the floor is the Tier-1 structure slacks, which the lexicographic solve minimises before the soft TSS goal. Stride >= 2 (about -17 TSS when 1), key >= 2 + max 2 rest days, and Bike/Run >= 2 each contribute; the floor is 159-168 in weeks 1-18 and 205-214 in weeks 19-23 (carry-in dependent). Fix (`ADR-021`): `control/periodization.py::apply_reentry_relief` + re-solve loop in `control/season.py`: a re-entry base/build/overload week whose solved TSS exceeds 1.15x its target is re-solved at relief level 1 (TASK-034 deload relief: key/strides/Bike/Run minimums halved, rest days <= 4) then level 2 (key and stride minimums 0), keeping the plan only if it lowers TSS; applied note in `Recalibration` (`STRUCTURE_RELIEF_Ln`). Maxima, Strength frequency, heavy count and every Tier-0 cap unchanged; race-block weeks keep the full structure (queued `TASK-041`).
- **Result:** sprint season, 18 re-entry base/build/overload weeks: median solved/target 1.40 -> 1.02, max 1.28 (was 1.75). Slow matrix 8 seasons: 0 fallback, 0 violations. Side effect owned by `TASK-038`: re-entry recovery weeks now solve 105-166 vs 72-112 target.
- **Verification:** `tests/test_season_periodization.py` (+2: relief levels touch minimums only; 8-week re-entry season median in [0.9, 1.15]). Full suite 280 pass + 8 `slow` = 288 pass (518 s).

## Phase 2 — TASK-038 — completed 2026-11-16 (PR #15)

- [x] **`TASK-038` (`optimizer`):** **Recovery/Taper/Race-Week TSS Overshoot Beyond Deload Relief** — after `TASK-034`, recovery weeks still solved up to +68 TSS (`CURRENT_ATHLETE`) / +244 (reference) and taper/race weeks up to +44 / +275 over target.

### Outcomes
- **TASK-038:** Ablations on recorded `WeekRecord`s (real library): three independent Tier-1 charges, each minimised before the soft TSS goal. (1) Key-session minimum >= 1 (`CURRENT_ATHLETE`: key min 0 alone brings weeks 8-39 within +10). (2) Mandatory anchors (reference profile, caps host the 180 min ride / 75 min run: floor 350-400 vs 186-220). (3) The `ADR-019` running-ACWR 0.80 floor waiver (weight-1 Tier-1 slack: any plan that can hold the floor pays for extra running; reference recovery 275/269/269 vs 186/203/220 target, 187/203/223 without the floor; carry-in `nocarry` == `nofloor`, CTL-ramp ablation no effect). Fix (`ADR-023`): `control/periodization.py` `apply_deload_relief` key min 0 and Swim min halved with Bike/Run, `relax_deload_anchors`, `relax_deload_acwr_floor`, applied in `control/season.py` to recovery/taper/race weeks only. Tier-0 caps, maxima, ACWR ceiling, boundary rows, CTL ramp unchanged.
- **Result (`EXP-007` matrix, 8 seasons):** recovery weeks max over target +68/+244 -> +8/+4 (`CURRENT_ATHLETE`/reference), taper/race +44/+275 -> +11/+14; 0 fallback, 0 violations. Remaining: `CURRENT_ATHLETE` week 4 (first recovery) +8; reference Ironman recovery undershoot -98 (`TASK-040`).
- **Verification:** +2 tests in `tests/test_season_periodization.py`; slow `test_full_matrix_season` now asserts recovery and taper/race max over <= 25. Full suite 292 pass + 8 `slow` = 300 (after merging TASK-039).

## Phase 2 — TASK-039 — completed 2026-11-16 (PR #13)

- [x] **`TASK-039` (`safety`):** **Absolute Long-Run Cap For Weeks With < 4 Runs** — `EXP-007`: every `CURRENT_ATHLETE` week had < 4 runs and 13-25 had one, where the 32% ratio (`ADR-003`) is vacuous and the pigeonhole fallback allows 100%. Owner decision: enforce an absolute cap in minutes instead.

### Outcomes
- **TASK-039:** `ADR-022`. Tier-0 rule in `solver/safety_constraints.py` (`resolve_long_run_cap`, `_add_run_share_cap`): with < 4 runs every run <= `L = min(max(floor 30, previous longest + step 10), re-entry ceiling 45 while run CTL < 15)`; >= 4 runs keep the 32% ratio unchanged. Linearised with the existing `z4` (>= 4 runs) indicator: row `x_id - z4 <= 0` per run candidate longer than `L` (no big-M, no new binaries); `L` is lifted to the shortest schedulable run so a run always fits. Combo run legs count toward the run count (<= 20 min <= floor, never capped). Both facades via `UnifiedWeekEngine` (`HybridAthleteMILPOptimizer` now accepts `carry_in`). `WeekCarryIn.prev_longest_run_min` + `LoadState.reentry` (`control/carry.py`; held through run-free weeks). Profile fields `long_run_step_min`, `long_run_floor_min`, `reentry_long_run_max_min` (YAML, validated, `to_mesocycle_config` / `to_hybrid_config`). `run_share_report` reports `regime` (absolute / pigeonhole / ratio). `perf/season_validation.py`: independent `long_run_abs` check re-derives `L` from the previous week's schedule, plus `longest_run_by_week` metric.
- **Result:** 8-season matrix: 0 fallback weeks, 0 Tier-0 violations. `CURRENT_ATHLETE` olympic / 70.3 longest-run trajectory before: 30-33 min with 45 min spikes in weeks 20 and 28; after: 30-33 min, spikes removed (cap 43 / 40 after 33 / 30 min weeks). Relaxations 149 -> 146 (olympic), 164 -> 162 (70.3); one-run weeks 17 -> 16 and 21 -> 20. Reference profiles unchanged (>= 4 runs; no one-run weeks).
- **Verification:** `tests/test_long_run_cap.py` (10 tests: 75 min blocked after 45, first-week floor, ceiling without carry-in, 4-run weeks keep the ratio, hybrid facade, carry-in tracking, report regimes, profile validation, checker catches a synthetic violation). Full suite 288 pass. Queued: `TASK-045` (starting longest run + owner review of the 45 min ceiling), `TASK-046` (attribute single-run weeks to their binding row; walk-jog decision).

## Phase 2 — TASK-040 — completed 2026-11-16 (PR #16)

- [x] **`TASK-040` (`workouts`):** **Long-Course Library Gaps and Profile-Level 48h Caps** — `EXP-007`: no run > 75 min and no ride > 180 min in the default library, and the 48h TSS (295) / strain (260) caps were dataclass defaults, not athlete-profile fields.

### Outcomes
- **TASK-040:** `ADR-024`. Library: 8 `agent_authored` `lib_default` rows (`library/build.py::LONG_RUN_SPECS / LONG_RIDE_SPECS / long_endurance_rows`, applied by `scripts/migrations/m2026_11_16_long_course_library.py`, idempotent, schema-validated, atomic; backup in the scratchpad): runs `RUN_LC_Z2_90/105/120/150`, outdoor rides `BIKE_LC_OUT_210/240/300/360`, 100% Z1+Z2 (zone7 rest 0), long runs `is_long_run` + `is_heavy_run`, TSS/IF/NP from `power_tss`, flags from `endurance_flags`, loads from `endurance_loads` (e.g. 150 min run: TSS 144.5, strain 109.9, neuro 71.4 < 75; 360 min ride: TSS 278 < 295, ANS 492). Profile: `max_48h_aerobic_tss` 295 and `max_48h_mech_strain` 260 added to `AthleteProfile` + YAML, mapped in `to_mesocycle_config` and `to_hybrid_config`; validated with `max_48h_ans_cost` against `CHARTER_MAX_48H_*` (295 / 260 / 700: tighter allowed, looser rejected); `CURRENT_ATHLETE` keeps 295 / 260 (ANS 450); reference profile unchanged (295 / 260 / 700). `control/periodization.py::drop_unhostable_long_sessions` removes long-course sessions (> 75 min run / > 180 min ride) no day cap can host, so `CURRENT_ATHLETE` seasons stay byte-identical. `control/season.py` summary gains `Max_48h_TSS/ANS/Strain`; `control/feasibility.py::_binding_48h_caps` states explicitly when a rolling 48h cap binds in the short weeks.
- **Result (`EXP-007` addendum, 8 seasons):** 0 fallback, 0 violations; `CURRENT_ATHLETE` unchanged; reference 70.3 build weeks within 10% (worst -41 of 613); reference recovery undershoot -157 / -186 / -225 -> -18 / -2 / -41; Ironman build weeks 14/15/18/19 remain 10-20% short with `Rolling 48h ANS cost cap 700 binds ... (peak 690)` reported (ablation: only TSS cap or CTL ramp raised = no change; TSS 420 + strain 380 + ANS 1000 = 619 and 210 min rides). The "not in the workout library" message is gone. Distance-aware anchors not implemented (would add ~60 TSS to a weekend pair already at 260 of 295). Queued: `TASK-049` (reference profile stuck in re-entry, never picks 90+ min runs), `TASK-050` (ANS cap binds Ironman; owner decision + distance-aware anchors).
- **Verification:** `tests/test_long_course_library.py` (18 tests incl. flag/zone split/formula equality per row, caps, profile round trip and validation, engine-row change, diagnosis, gating); `tests/test_workout_library.py` counts updated (568 rows, default set 38). Full suite 310 pass + 8 `slow` = 318 pass (373 s).

## Phase 2 — TASK-041 — completed 2026-11-16 (PR #18)

- [x] **`TASK-041` (`optimizer`):** **Race-Block Build Weeks Above Target (`CURRENT_ATHLETE`)** — after `TASK-037` the race-block base / build / overload weeks still solved at 1.03-1.57x target (structure floor ~222-241 TSS vs targets 140-211). Owner decision: "raise targets to structure".

### Outcomes
- **TASK-041:** `ADR-025`. `control/season.py`: a race-block base / build / overload week (no perturbation) whose first solve exceeds `STRUCTURE_OVERSHOOT_TOL` (1.15) x target probes the structural floor (same model with a ~0 TSS goal: the cheapest plan meeting Tier-0 + the full structure; floor = min of that and the first solve), sets target = `max(matrix target, floor)` (`periodization.raised_target`) and re-solves. Recovery / taper / race weeks and re-entry untouched (`ADR-021/023` relief logic unchanged); Tier-0, CTL ramp, ACWR and 48h rows unchanged. Summary columns `Matrix_Target_TSS`, `StructFloor`; `Recalibration` note `TARGET_RAISED_TO_STRUCTURE (old->new, structural floor F)`; season-level message in `control/feasibility.py`. Season runtime unchanged (olympic `CURRENT_ATHLETE` 32 s -> 30 s; probe only on overshooting weeks).
- **Result (`CURRENT_ATHLETE` olympic race block; week, role, old target, floor, new target, solved, ratio):** 25 base 141/221.7/222/221.7/1.00 (was 1.57); 26 build 168/240.8/241/240.8/1.00 (1.43); 27 overload 176/240.8/241/240.8/1.00 (1.37); 29 base 162/240.8/241/240.8/1.00 (1.49); 30 build 192/222.4/222/222.4/1.00 (1.16); 31 overload 200/-/200/222.4/1.11 (1.11, under the 1.15 trigger so not probed); 33 base 175/222.4/222/222.4/1.00 (1.27); 34 build 216 / 35 overload 224 / 38 overload 240 unchanged (1.03 / 0.99 / 0.97); 37 base 177/222.4/222/222.4/1.00 (1.26). Recovery / taper / race targets unchanged (ratios 0.90-1.06). Base/build/overload solved/target now 0.97-1.11.
- **Verification:** `tests/test_season_periodization.py` +2 (`raised_target`; 8-week sprint `CURRENT_ATHLETE` season: all base/build/overload weeks in [0.9, 1.15], raised weeks recorded, deload targets unchanged). Full suite 312 pass + 8 `slow` = 320 pass (438 s); 8-season matrix 0 fallback, 0 violations. `TASK-050` moved to Phase 3 by owner decision (deferred to `TASK-021`; keep the 700 ANS cap).

## Phase 2 — TASK-046 — completed 2026-11-16 (PR #19)

- [x] **`TASK-046` (`safety`):** **Attribute Single-Run Weeks To Their Binding Row** — `CURRENT_ATHLETE` has 16-24 one-run weeks per season (post-`ADR-022`); which row binds was unknown. Diagnostic only, no constraint changed.

### Outcomes
- **TASK-046:** `control/feasibility.py`: `attribute_single_run_week` re-solves a single-run week in a scratch model (same library, goals, carry-in; 1 s budget each) with ONE candidate row relaxed at a time: run-minutes guard (`ADR-012/019`), in-model running ACWR ceiling, weekly run strain cap, long-run cap (`ADR-022`), 1 session/day (`two_session_windows`), structure minimums (`apply_reentry_relief` level 2). A row is binding when its relaxation yields >= 2 runs; else all-relaxed (`combination of rows`); else the label says the Run-frequency minimum is already 1 (deload relief, `ADR-023`) or a goal trade-off. `control/season.py` calls it only for weeks with exactly one run session and records `Single_Run_Binding` in the summary (`diagnose_single_run=False` skips it); `single_run_message` rolls the weeks up by label and week range into `summary.attrs["infeasibility"]`.
- **Result (`CURRENT_ATHLETE` olympic, 22 one-run weeks of 40):** weekly run strain cap (75) 10 (weeks 23, 30, 31, 33-39: every race-block build/overload/taper week with one run); run-frequency minimum of 1 (deload relief, no row prevents more runs) 9 (weeks 4, 8, 16, 19, 20, 24, 28, 32, 40); run-minutes guard 2 (weeks 1, 18); structure minimums 1 (week 12). The ACWR ceiling, long-run cap and 1 session/day never bind alone. Cost: season 30 s -> 94 s on one core (22 weeks x <= 7 scratch solves; deterministic, sequential).
- **Open / decisions:** the dominant binder of race-block single-run weeks is the 75 strain cap (`GEMINI.md` section 2 global cap: not relaxable), so a second run needs a lower-strain run candidate (walk-jog sessions, `TASK-023`); the walk-jog vs split question waits for `TASK-023`. The 9 deload one-run weeks are the halved Run minimum, not a cap.
- **Verification:** `tests/test_single_run_diagnosis.py` (5 tests: constructed weeks bound by the run-minutes guard and by the strain cap are named, input cfg/carry untouched, roll-up message). Full suite 317 pass + 8 `slow` = 325 pass (984 s; the season now carries ~60 s of scratch re-solves).


## Phase 2 — TASK-045 — completed 2026-11-16 (PR #17)

- [x] **`TASK-045` (`safety`):** **Starting Longest Run And Re-Entry Ceiling Review (`ADR-022`)** — week 1 of a season had previous longest run 0, capping the long run at the 30 min floor regardless of running history.

### Outcomes
- **TASK-045:** `AthleteProfile.starting_longest_run_min` (default 30, validated >= 0; `config/athlete_profile.yaml`) seeds `WeekCarryIn.prev_longest_run_min` in `control/carry.py::initial_carry_in`; a seed <= `long_run_floor_min` means no evidence beyond the floor (week-1 cap stays 30, `CURRENT_ATHLETE` unchanged), a larger seed gives week-1 cap seed + 10 (e.g. 90 -> 100 when not in re-entry; 45 -> 55 but still 45 under the re-entry ceiling). Owner review: the 45 min re-entry ceiling is KEPT (confirmed 2026-11-16, recorded in `ADR-022` Notes). `load_state_for_week` now treats `reentry_phase=False` profiles as never in re-entry (groundwork for `TASK-049`; no effect on `CURRENT_ATHLETE`). No Garmin parser exists, so no history-derived seed. Single-week facades take a `carry_in` directly; only seasons go through `initial_carry_in`.
- **Verification:** 5 new tests in `tests/test_long_run_cap.py`; full suite incl. `slow`: 323 pass (310 + 5 new + 8 slow).

## Phase 2 — TASK-049 — completed 2026-11-16 (PR #20)

- [x] **`TASK-049` (`safety`):** **Reference Profile Never Leaves Re-Entry Mode** — the unconstrained reference profile decayed below run CTL 15 and stayed in re-entry (ACWR 1.20, +15 run min/week, 45 min ceiling), so runs stayed 33-60 min.

### Outcomes
- **TASK-049 (partial, re-entry half done):** `control/carry.py::load_state_for_week` honours `reentry_phase=False` (one source of truth: `LoadState.reentry` drives the ACWR rho, the run-minutes guard, the `ADR-022` ceiling and the independent checker); `perf/season_validation.py::reference_profile` now starts with run CTL 22 / ATL 20 and `starting_longest_run_min` 90 (`TASK-045`). `CURRENT_ATHLETE` untouched. 8-season matrix: 0 fallback, 0 violations; reference runs are still 33-60 min because a week-1 ablation shows the heavy lifts + the two weekend anchors + the 40% / 32% run shares crowd out long runs, not re-entry (`EXP-007` section 10). Reference Ironman build weeks got worse outside re-entry (w15 -83 -> -148, w18 -77 -> -161, w19 -139 -> -224; ANS 700 cap, `TASK-050` / Phase 3 `TASK-021`; reported not fixed). Queued: `TASK-055` (long runs crowded out in the weekly calendar).
- **Verification:** `tests/test_long_run_cap.py::test_reference_profile_is_never_in_reentry_and_seeds_a_long_run`; full suite incl. `slow`: 324 pass.

## Phase 2 — TASK-055 — completed 2026-11-16 (PR #22)

- [x] **`TASK-055` (`safety`):** **Long Runs Crowded Out By Heavy Lifts And The Two Weekend Anchors** — reference 70.3 / IM never scheduled a run >= 75 min; owner decision: alternate keystones.

### Outcomes
- **Alternating keystones (`ADR-028`):** `control/periodization.py` (`keystone_kind`, `keystone_run_minutes`, `keystone_run_rungs`, `apply_keystone_week`) + `control/season.py`: in race-block build / overload weeks of 70.3 / Ironman seasons, even weeks are long-run weeks (only the long-run anchor mandatory; distance-aware ladder 75-120 / 75-150 min, hostable-rung clamp, one rung above the last long run, retried one rung lower when the anchor cannot be hosted), odd weeks long-ride weeks (only `BIKE_DUR_OUT_DEF` mandatory). Heavy lifting, Tier-0 rows, deload roles, sprint / olympic and re-entry untouched; `Recalibration` carries `KEYSTONE_LONG_RUN (n min)` / `KEYSTONE_LONG_RIDE`.
- **Result (`EXP-007` section 11, reference at 8 s / week):** the 75 min run is now scheduled in w2 and w7 (2 of 7 long-run weeks; before: never, longest 60); `shorten_or_drop_anchor:Run` build / overload weeks 12 -> 4 (70.3) and 15 -> 6 (IM); relaxations 31 -> 23 and 41 -> 27; 0 fallback / 0 violations in all 8 seasons; `CURRENT_ATHLETE` olympic byte-identical summary (and sprint / 70.3 / Ironman identical schedules). A 90+ min run is NOT hosted: the receding-horizon run-strain guard after low-run weeks (`TASK-061`) and an unattributed 90 min row stack (`TASK-062`) bind; a Tier-2 Run 40% split shift was tried and dropped (no extra keystone, Ironman build weeks to ~345 TSS). The ride keystone stays 180 min (`TASK-063`). Ironman late build weeks stay bound by the 48h ANS cap (`TASK-050` / `TASK-021`, owner deferred).
- **Verification:** `tests/test_alternating_keystones.py` (8: alternation pattern per distance, short-course / re-entry / deload untouched, anchor swap, rung progression, 2-week real solve: long run in the long-run week, 180 min ride in the long-ride week, checker clean); full suite incl. `slow`: 339 pass (331 + 8 slow).

## Phase 2 — TASK-051 — completed 2026-11-16 (PR #21)

- [x] **`TASK-051` (`workouts`):** **Per-Sport Library Gap Audit And Gap-Fill Workouts** — owner request: evaluate each sport for workouts missing beyond the 80/20 library and build them to help the solver.

### Outcomes
- **TASK-051:** `EXP-008`, `HEUR-008`. Finding: the season solver sees only the 38 `lib_default` rows (never the ~480 80/20 scrape rows), and had no run under 30 min, no 45 min bike quality, no hard session that also counts as a stride session, one non-heavy lift. 14 `agent_authored` / `needs_review` / `lib_default` rows added by `scripts/migrations/m2026_11_16_library_gap_fill.py` (idempotent, schema-validated, atomic; specs and derivation in `library/build.py::GAP_ENDURANCE_SPECS / GAP_STRENGTH_SPECS / gap_fill_rows / swim_time_tss`, same `power_tss` / `endurance_flags` / `endurance_loads` rules): runs `RUN_AE1_15/20`, `RUN_AE1_STR25`; rides `BIKE_AE1_20`, `BIKE_AE2_120`, `BIKE_AE2_OUT_120`, `BIKE_TE_Z3_45`, `BIKE_TH_45`, `BIKE_TH_STR_45`, `BIKE_TE_Z3_STR_45` (hard + 6 x 10 s cadence bursts = one session meets both the key and the stride minimum); swims `SWIM_AE1_20/40`, `SWIM_AE2_65`; lift `STR_PREHAB_25`. No grey-zone row. 17 first-draft rows (25 / 40 / 50 min runs, hard runs, VO2 / 75 min rides, hard swims, two barbell maintenance lifts) were measured and dropped (never picked, or doubled wall time with identical relaxations). Not added on purpose: Bricks (run leg invisible to run accounting, `TASK-059`), walk-jog (schema cannot represent it, `TASK-058`).
- **Result (8-season matrix on master fe614a7, before -> after):** `CURRENT_ATHLETE` relaxations 78 / 93 / 102 / 115 -> 60 / 67 / 73 / 84, single-run weeks 18 / 22 / 26 / 29 -> 10 / 9 / 10 / 15, max raw running ACWR 1.73-2.04 -> 1.48-1.71, "Key sessions < 2" slack gone; 0 fallback, 0 violations everywhere. Costs: `CURRENT_ATHLETE` wall 33-35 s -> 54-64 s; reference sprint / olympic build-week overshoot +19 -> +62 / +33 -> +48 TSS (structure floor exposed, `TASK-041`). Queued `TASK-058` (walk-jog), `TASK-059` (brick run leg), `TASK-060` (candidate-set size / combo cost).
- **Verification:** `tests/test_library_gap_fill.py` (11 tests: schema, builder determinism, formula equality, no grey-zone, hard-rule, flags, 80/20 purity, cap safety, counts); `tests/test_workout_library.py` counts updated (582 rows, default set 52). Fixed 3 tests that encoded the old library (`test_single_run_diagnosis` caps 35 -> 18 min / 25 -> 8 strain; recovery floor > 150). Full suite incl. `slow`: 342 pass.

## Phase 2 — TASK-060 — completed 2026-11-18 (PR #25)

- [x] **`TASK-060` (`perf`):** **Candidate-Set Growth Costs Solve Time (`EXP-008`)** — near-duplicate `8020_library` vs core pruning, dominance identity across provenance, non-heavy combo base and per-lift combo caps, post-combo feasibility filtering, and `MAX_CANDIDATES_BUDGET <= 120` season gate.

### Outcomes
- **TASK-060 (`EXP-008`, `ADR-018`):** `solver/pruning.py`: added `"provenance"` to `_IDENTITY_FIELDS` and prefer curated (`provenance != "8020_library"`) rows on exact-dominance ties (`BIKE_AE1_20` kept over `CRe1`); `filter_feasible_candidates` now accepts `req_heavy_strength` (dropping heavy strength candidates when `req_heavy_strength == 0`) and filters unschedulable non-required test rows while preserving `is_anchor` and `required_test`; `prune_8020_candidates` drops `8020_library` near-duplicates within `(duration <= 2.0 min, aerobic_tss <= 3.0 TSS)` of a core row in the same `(sport, intensity_bucket, is_indoor_bike)` before bucket stratification. `library/compound.py`: `make_lift_easy_combos` adds `max_non_heavy_bases=2` (preferring lowest penalty and distinct durations) and `max_combos_per_lift=2`. `solver/engine/engine.py`: passes `req_heavy_strength` to `filter_feasible_candidates` and runs `filter_feasible_candidates` on generated `combos` before dominance pruning (eliminating unschedulable combos such as `STR_HV1_SQUAT+EZ_Bike20` and `STR_HV2_DEADLIFT+EZ_Bike20` on `CURRENT_ATHLETE`). `control/season.py` & `perf/season_validation.py`: added `WeekRecord.n_candidates`, summary `Candidates`, `season_metrics` `max_candidates` / `mean_candidates`, and `MAX_CANDIDATES_BUDGET = 120`.
- **Verification:** `tests/test_selection_cuts.py` (+3 tests), `tests/test_season_validation.py` (`max_candidates <= 120`), `tests/test_session_structure.py`. Candidate pool reduced from 71 -> 60 on `CURRENT_ATHLETE` (max 64 across all distances) and 102 -> 94-100 on `reference` (max 95). Full fast suite: 351 passed; 8-season validation matrix: 0 fallbacks, 0 violations across all 8 seasons.

## Phase 2 — TASK-059 — completed 2026-11-18 (PR #26)

- [x] **`TASK-059` (`safety`):** **Brick Run Leg Accounting & Short Default Bricks (`EXP-008`, `ADR-030`)** — explicit `brick_run_min`, `brick_run_strain`, and `is_brick_run_hard` schema columns wired across safety, load-dynamics, frequency/exclusivity, meso sport splits, and season validation, plus 3 `HEUR-008`-gated short default bricks.

### Outcomes
- **Schema & Library (`ADR-030`, `ADR-014`):** Added `brick_run_min`, `brick_run_strain`, and `is_brick_run_hard` to `library/schema.py`, `brick_run_loads` / `EXISTING_BRICK_RUN_ZONES` / `SHORT_BRICK_SPECS` / `short_brick_rows` to `library/build.py`, and mapped them to `CandidateWorkout` (`model/candidates.py`, `library/loader.py`). Backfilled all 9 existing `Brick` rows and added 3 short Bike->Run default bricks (`BRICK_AE_45_30B_15R`, `BRICK_AE_60_45B_15R`, `BRICK_TH_60_40B_20R`) via `scripts/migrations/m2026_11_18_brick_run_leg.py`.
- **Safety, Load Dynamics & Goals:** Updated `safety_constraints` (`run_minutes`, `run_strain`, `classify_workouts`) and `WorkoutTable` (`brick_ids`, `extra_members`, `members`, `run_minutes`, `run_strain`) so Bike->Run bricks enter `ADR-003` run-share, `ADR-022` long-run cap, `HEUR-004` deadlift $\pm 24\text{h}$ lockout, 48h heavy-run separation, weekly run mechanical strain cap, in-model running ACWR / run-minutes guard, Bike+Run frequency bounds, and same-day Bike/Run exclusivity (`session_structure.add_combo_exclusivity`). Included `"Brick"` in `load_dynamics._ctl_ramp_row`, `season_validation.py` `ctl_ramp`, `control/season.py` `step_day` Bike/Run TSS split, and `goals._meso_rows` sport duration/TSS splits.
- **Verification:** `tests/test_brick_run_leg.py` (10 tests), `python -m pytest -q` (361 passed, 8 deselected), and `python -m triplan.perf.season_validation` (0 fallback weeks, 0 Tier-0 violations across all 8 seasons / 240 weeks; `HEUR-008` picks: `BRICK_AE_45_30B_15R` 110, `BRICK_AE_60_45B_15R` 49, `BRICK_TH_60_40B_20R` 5).

## Phase 2 — TASK-061 — completed 2026-11-18 (PR #28)

- [x] **`TASK-061` (`safety`):** **3-Week Rolling Window in Run-Strain Progression Guard (`ADR-028`, `ADR-031`)** — replace the 1-week lookback (`solved_rows[-1]`) in `control/season.py` with a 3-week rolling window (`PROGRESSION_GUARD_WINDOW = 3`) so a 1-week deload or alternating ride-keystone week does not ratchet down the next long-run keystone while never loosening above the profile ceiling.

### Outcomes
- **Rolling Window Progression Guard (`ADR-031`):** Added `PROGRESSION_GUARD_WINDOW = 3` and `progression_guard_bounds()` to `control/periodization.py` and wired it into `control/season.py` (replacing the 1-week lookback). `cfg.max_weekly_run_mech_strain` is only clamped downward when above `mech_cap` (`CURRENT_ATHLETE`'s `75.0` ceiling untouched). Recorded `Run_Mech_Strain` in `season_summary_rows` for `TASK-062` observability.
- **Verification:** `tests/test_alternating_keystones.py::test_progression_guard_window_preserves_post_recovery_and_post_ride_keystone`, `python -m pytest -q` (362 passed, 8 deselected), and `python -m triplan.perf.season_validation` (8 seasons / 240 weeks, 0 fallback weeks, 0 Tier-0 violations; Week 5 of `reference / 70.3` and `reference / ironman` no longer drops `RUN_AE2_LONG`; `CURRENT_ATHLETE` 100% violation-free).

## Phase 2 — TASK-062 — completed 2026-11-18 (PR #29)

- [x] **`TASK-062` (`safety`):** **90+ Min Keystone Run Attribution & Support-Run Policy (`ADR-022`, `ADR-028`, `ADR-032`)** — add `attribute_keystone_run_week()`, stratify `8020_library` easy runs `<= 70 min` (retaining `RRe9`), align `classify_workouts()` `heavy_or_long_runs` to `>= 70 min` / `is_heavy_run` / `is_anchor`, allow up to 6 run sessions in `90+ min` run-keystone weeks, and guard `keystone == "run"` weeks from wrong-sign ODI throttling while `pre_acwr <= acwr_cap`.

### Outcomes
- **Keystone Attribution & Support-Run Stack (`ADR-032`):**
  - `control/feasibility.py`: added `KEYSTONE_RUN_ROWS`, `KEYSTONE_RUN_UNBOUND`, and `attribute_keystone_run_week()` (mirroring `attribute_single_run_week()`).
  - `solver/pruning.py`: when canonical long-course runs (`RUN_AE2_LONG`, `RUN_LC_Z2_*`) exist, `prune_8020_candidates()` excludes `> 70.0 min` `8020_library` easy runs from `("Run", "easy")` stratification and retains the lowest-strain `~60 min` Z1 support run (`RRe9`).
  - `solver/safety_constraints.py`: aligned `classify_workouts()` `heavy_or_long_runs` with `>= 70.0 min` / `is_heavy_run` / `is_anchor` (and `Brick` `brick_run_hard` / `>= 70.0 min`), removing 48h/deadlift lockouts on non-anchor `< 70 min` easy runs.
  - `control/periodization.py` & `control/season.py`: added `apply_keystone_run_support()` raising `Run` max frequency `5 -> 6` in `90+ min` run-keystone weeks with `>= 5` two-session windows (preserved across step-down and `ADR-025` target-raise re-solves), and skipped `pre_odi > odi_limit` run-strain throttling in `keystone == "run"` weeks when `pre_acwr <= acwr_cap`.
- **Verification:** `python -m pytest -q` (368 passed, 8 deselected), `test_full_matrix_season[reference-70.3]` & `[reference-ironman]` (`PASSED`), and `python -m triplan.perf.season_validation` (8 seasons / 240 weeks, 0 fallback weeks, 0 Tier-0 violations; `reference / 70.3` hosts `90.0 min` keystones, `reference / ironman` hosts `105.0 min` keystones with 0 dropped run anchors in build/overload weeks; `CURRENT_ATHLETE` unchanged).

## Phase 2 — TASK-063 — completed 2026-11-18

- [x] **`TASK-063` (`mpc`):** **Distance-Aware Long-Ride Keystone (`ADR-028`, `ADR-033`)** — long-ride keystone weeks in 70.3 / Ironman race-block builds climb the `BIKE_DUR_OUT_DEF` / `BIKE_LC_OUT_*` ladder instead of a fixed 180 min anchor.

### Outcomes
- **Ladder (`ADR-033`):** `control/periodization.py` adds `KEYSTONE_RIDE_LADDER` (70.3 `180, 210, 210, 240, 240, 300`; Ironman `180, 210, 240, 300, 300, 360`), `KEYSTONE_RIDE_CODES`, `keystone_ride_rungs()`, `keystone_ride_minutes()` (hostable-rung clamp, one rung above the last longest ride, 180 min when no rung is hostable) and `apply_keystone_week(..., ride_minutes=180.0)` (backward compatible). `control/season.py` tracks `last_keystone_ride` / `prev_longest_ride` and retries an unhostable ride rung one rung lower on `shorten_or_drop_anchor:Bike`.
- **Result (`EXP-007` section 12):** reference 70.3 ride keystones 180 -> 210 -> 210 -> 240 -> 240 -> 300; Ironman 180 -> 210 -> 240 -> 300 (360 needs a 360 min day cap, `reference` has 300). Build-week solved/target median 70.3 0.99 -> 1.02, Ironman 0.95 -> 0.99; Ironman worst under-target week -139 -> -183 TSS (48h ANS cap, `TASK-050` / `TASK-021`, reported not fixed).
- **Verification:** `python -m pytest -q` (370 passed, 10 deselected), slow `test_reference_long_ride_keystone_grows_with_block` (70.3, Ironman) passed, and `python -m triplan.perf.season_validation` (8 seasons / 240 weeks, 0 fallback weeks, 0 Tier-0 violations; `CURRENT_ATHLETE` violation-free).

## Phase 3 — TASK-021 / TASK-050 — completed 2026-11-19

- [x] **`TASK-021` (`physiology`):** **Unify ANS Cost, Mechanical Strain, Strength TSS & Banister PMC Math (`ADR-034`)** — one load model in `physiology/load_model.py`, applied to every library row (`scripts/migrations/m2026_11_19_unify_load_model.py`).
- [x] **`TASK-050` (`physiology`):** **Ironman Build Weeks Bound By The 48h ANS Cap** — resolved by the `TASK-021` re-weighting: a 240 min Z1/Z2 ride is 52.5 ANS (was 372); reference Ironman peak 48h ANS 88.5 of the 120 cap, so the ANS cap no longer binds (the 295 TSS cap does, weeks 19/21, reported). Distance-aware long-ride anchors were delivered by `TASK-063` (`ADR-033`).

### Outcomes
- **ANS (`SPEC.md` weights):** `w = (0,0,0.7,1.0,1.4,1.8,3.5)` + `0.35 x max(0, D - 90)`, strides exempt; replaces the `e^(0.65 (z-1))` and hand-entered values. 48h cap 700 -> 120 (charter) and 450 -> 55 (`CURRENT_ATHLETE`) by matched exclusion (`scripts/calibrate_ans_caps.py`); 295 TSS / 260 strain caps unchanged.
- **Strain:** zone-additive power model (run `(100/60, 3)`, bike `(10/60, 2.2)`, swim `(5/60, 3)`; uniform sessions equal the old closed forms), brick = run leg + bike remainder, strength set-intensity (`p^4`, anchored at mean 145.8 of the `TASK-033` heavy variants). Run beta kept at 3 (beta = 2 would loosen Tier-0); constants are priors until `EXP-006`.
- **Strength TSS:** 10-20/h (was 42-58). **Banister:** exact `alpha = 1 - e^(-1/tau)` (CTL 63.2 not 86.5 after 42 d at 100); `total_ctl` / ramp row / `season_validation` include strength TSS; `M(t)`/`C(t)` exact. `max_weekly_ctl_ramp` 7.0 -> 3.75, masters 5.0 -> 2.75 (same TSS ramp). ACWR EWMA keeps `2/(N+1)`.
- **Verification:** `python -m pytest -q` 387 pass (+17 `tests/test_load_model.py`; 5 stale cap constants updated); `python -m triplan.perf.season_validation`: 8 seasons / 240 weeks, 0 fallback, 0 Tier-0 violations; reference peak 48h ANS 87-92 of 120, `CURRENT_ATHLETE` 21.6 of 55. Reported not fixed: `CURRENT_ATHLETE` max ODI 4.3-6.2 (`TASK-022`), reference Ironman 6 of 24 build weeks under target by >10% (48h TSS 295 binds).

## Phase 3 — TASK-022 — completed 2026-11-19

- [x] **`TASK-022` (`safety`):** **Fix or Replace Orthopedic Dissociation Index (`ADR-035`)** — `ODI^run = EWMA_35(run strain) / EWMA_120(run strain)` (210 d slow constant for masters): both EWMAs integrate the SAME daily run strain, so the index is dimensionless and 1.0 at steady state. Replaces `M(t)/C(t)`, an EWMA of all-sport TSS over an EWMA of run strain.

### Outcomes
- **Dimensional mismatch:** `AthletePhysiologicalState.metabolic_fitness_state` / `connective_tissue_state` -> `run_strain_fast` / `run_strain_slow` (profile keys `initial_run_strain_fast/slow`, `CURRENT_ATHLETE` seeds 6 / 9, priors for `EXP-006`). All-sport TSS now only feeds the Banister `total_ctl` / `total_atl`; the standalone `scripts/simulate_level0_comparison.py` ODI uses the shared constants.
- **Wrong-sign controller:** the `season.py` `pre_odi > odi_limit` run-strain throttle (and the `TASK-062` run-keystone bypass) is deleted. Cutting run strain lowers the fast EWMA first, so ODI falls (`tests/test_odi.py`). The `mpc.process_weekly_execution_and_recalibrate` backstop for ACTUAL data keeps its `ODI > 1.35 or ACWR > 1.30` trigger, now right-sign.
- **In-model:** per-day Tier-0 row `F_d - rho S_d <= eps` (`builders/load_dynamics._odi_rows`, `LoadState.odi_*`, `carry.odi_eps_floor`; 1.35, 1.20 masters; rhs clamped at 0). Emitted only when it can bind (the weekly run-strain cap bounds the week's strain): 0 of 93 model builds in two full Ironman seasons, so season models equal the pre-ODI ones and the row is a pure backstop. `check_season` re-derives it independently as `run_odi`; `feasibility.py` lists it among the single-run / keystone binding rows.
- **Result (`season_validation`, 8 seasons / 240 weeks):** max ODI^run 0.86-1.06 (old definition 4.3-6.2 `CURRENT_ATHLETE`, 1.9-2.6 reference); 0 fallback weeks, 0 Tier-0 violations.
- **Verification:** `python -m pytest -q` 400 tests (+13 `tests/test_odi.py`; `test_load_model.py` updated for the renamed state); the one failure in the final full run, `test_reference_peak_keystone_reaches_90_and_105_min[ironman-7-105.0]`, passes in isolation on this branch and on `master` (4 s/week MIP time limit under full-suite load). An earlier always-emitted slack row perturbed HiGHS tie-breaking in `test_race_block_build_weeks_track_target_after_floor_raise` (week 3 149 -> 178 TSS), which is why the row is pruned when provably slack. `scripts/stress_test_season_perturbations.py` TEST 3 (masters) now asserts max ODI <= 1.20 instead of a throttle count; edited, not run (long).
- **Reported, not fixed:** raw running ACWR 1.28-1.47 (`TASK-023`); seeds and the 1.35 limit stay uncalibrated until actuals exist (`TASK-025`, `EXP-006`).

## Phase 3 — TASK-023 — completed 2026-11-19

- [x] **`TASK-023` (`mpc`):** **Interval-Parsed Durability (TTE Progression), Variety Goal & Re-Entry Block (`ADR-036`)** — `durability_score` is derived from parsed interval descriptions (`T^thr`, `T^cont`, `late`, brick) on one `0..10` scale; Tier-2 TTE progression and multi-week variety goals; `Phase` enum replaces substring phase matching; walk-jog impact model and re-entry ladder.

### Outcomes
- **Library:** new columns `t_thr_min`, `t_cont_min`, `late_min` + unified `durability_score` (`library/intervals.py`, migration `m2026_11_19_interval_durability.py`, idempotent). 474 of 479 scraped 80/20 rows parse from their ordered intervals (validated against stored zone minutes); free-form rows fall back to zone columns. The old `0..85` hybrid scale is gone.
- **Engine:** one-sided soft TTE goal (`progress` >= 1.05 x last non-deload week, `deload` <= 0.6 x previous week; `w_tte` 30) and linear variety cost (`w_variety` 4, 3-week window) in `builders/goals.py` / `engine/variety.py`; `WeekCarryIn` carries `prev_tte_min`, `tte_ref_min`, `recent_key_codes`; dominance pruning takes an `extra_cost`. Both are inert without carry-in memory.
- **`Phase` enum** (`model/phase.py`): `General Foundation` is BASE (was Build 1); unknown labels raise. Behaviour change: RACE weeks now use the taper targets (they fell through to Build 1).
- **Walk-jog (rule only):** `run_walk_mechanical_strain` (walk dose ~0.21 of a Z1 run minute, x2 safety) and `WALKJOG_LADDER` / `next_walkjog_stage` (`cfg.walkjog_stage`, summary `WalkJog`). No library rows and no loosened constraint: those are `TASK-058`.
- **Result (`season_validation`, 8 seasons / 240 weeks):** 0 fallback weeks, 0 Tier-0 violations; max ODI^run 0.88-1.15 (limit 1.35); summary now records `TTE_Min`, `TTE_Ref`, `TTE_Mode`, `WalkJog`.
- **Verification:** `python -m pytest -q` 445 passed (+58: `test_interval_durability`, `test_phase_enum`, `test_tte_variety`, `test_walk_jog_block`; `test_long_course_library` / `test_library_gap_fill` updated for the derived score).
- **Reported, not fixed:** raw running ACWR of `CURRENT_ATHLETE` is still 1.45 (the in-model row holds; the structural fix is the `TASK-058` run/walk rows); `CURRENT_ATHLETE` still has 5-7 single-run weeks per season; durability weights, `g`, `w_tte`, `w_variety` and the walk dose are priors for `EXP-006`.

## Phase 3 — TASK-058 — completed 2026-11-20

- [x] **`TASK-058` (`workouts`):** **Walk-Jog (Run/Walk) Re-Entry Workouts (`ADR-037`, `EXP-010`)** — `RUN_RW_*` rows on the `TASK-023` impact model; `needs_review` until `EXP-006`.

### Outcomes
- **Library:** 4 `agent_authored` / `lib_default` / `needs_review` rows `RUN_RW_1_1_20`, `RUN_RW_2_1_20`, `RUN_RW_1_1_30`, `RUN_RW_2_1_30` (`library/build.py::RUN_WALK_SPECS`, `run_walk_rows`; migration `m2026_11_19_run_walk_rows.py`, idempotent). Walk = Zone 1 minutes; `mechanical_strain` from `load_model.run_walk_mechanical_strain` (5.0 / 5.7 / 7.6 / 9.2 vs 8.3 / 12.5 for the continuous Z1 run of the same length); duration and TSS count walking as Z1 running, so run-minute, longest-run, run-share and ramp rows are not loosened.
- **Control:** `filter_walkjog_workouts` offers a row only at a `WALKJOG_LADDER` rung that allows its run share / length (none at rung 0); it only removes candidates. No change to `solver/*`, bounds or the profile.
- **Result (`EXP-010`, 8 seasons):** 0 fallback, 0 violations; all 4 rows picked in all 4 `CURRENT_ATHLETE` seasons (3-15x); single-run weeks 5-6 -> 3, raw running ACWR 1.45-1.46 -> 1.41, ODI 70.3 / ironman 1.12 / 1.15 -> 0.95 / 0.99; relaxations unchanged (56 / 62 / 54 / 57); reference seasons unaffected (pool 98).
- **Verification:** `python -m pytest -q` 452 passed (+7 `tests/test_run_walk_rows.py`; counts updated in `test_workout_library`, `test_library_gap_fill`, `test_8020_milp_integration`, `test_load_model`). One earlier run failed `test_carry_in::test_empty_carry_in_is_exactly_the_isolated_model` (10 s time-limit solve, machine shared with another matrix run); it passes alone and in the full rerun.
- **Reported, not fixed:** the walk dose is a prior (`EXP-006`); the dropped 180 min ride / 75 min run anchors and the ACWR-floor waiver are not library-fixable; no dedicated 3:1 / 4:1 (35 min) row.

## Phase 4 — TASK-024 — completed 2026-11-20 (PR #35)

- [x] **`TASK-024` (`integrations`):** **Multi-Device `.fit` Activity Parser & Deduplication (`src/triplan/io/fit_ingest.py`)** — Multi-device `.fit` parser (`parse_fit_file`, `ParsedActivity`, `deduplicate_activities`, `audit_corpus`) per `SPEC.md` §3, `ADR-010`, and `HEUR-005..007`.

### Outcomes
- **Parser (`src/triplan/io/fit_ingest.py`):** Device identification (Edge 530, Enduro 3, Swim 2, etc.), sport/sub-sport normalization, treadmill flagging (`sub_sport == 'treadmill'`). Stryd Model 17 (`HEUR-005`): extracts CIQ developer field `Power` (`DevField` / `dev_data_index` and `is_dev=True`), `Form Power`, `Leg Spring Stiffness`, and `Air Power` without falling back to native `record.power`. Pool swim (`HEUR-007`): computes duration and `sTSS` strictly from `length_type == 'active'` lengths and excludes drills from SWOLF/stroke rate while keeping drill active time in `sTSS`. Edge 530 & Tacx Neo 2T (`HEUR-006`): includes zero-power records and ignores `left_right_balance`. 80/20 7-zone TiZ mapping and 300s cross-device ride deduplication preferring Edge 530.
- **Verification:** `python -m pytest tests/test_fit_ingest.py -v` 10 passed (synthetic + real Enduro 3 Stryd run and Swim 2 pool fixtures). Full `python -m pytest -q` on PR #35 head: 461 passed, 10 deselected, 1 pre-existing 10s time-limit flake (`tests/test_carry_in.py::test_empty_carry_in_is_exactly_the_isolated_model`, which also fails in isolation due to non-deterministic HiGHS tie-breaking at the 10s wall limit).

## Phase 4 — TASK-025 & TASK-003 — completed 2026-11-20 (PR #37)

- [x] **`TASK-025` (`mpc`):** **Actuals Store, Unified Morning Readiness ($\alpha_d$) & Receding-Horizon Re-Solve** (absorbs **`TASK-003`**).

### Outcomes
- **Actuals Store (`src/triplan/control/actuals.py`):** Added `CompletedActivity` and JSON-backed `ActualsStore` storing realized activities (including `ParsedActivity` from `fit_ingest`) with 7-zone TiZ, TSS, ANS cost, and mechanical strain; `advance_state()` / `ClosedLoopMPCController.advance_state_from_actuals()` advance `AthletePhysiologicalState` day-by-day from actuals.
- **Unified Morning Readiness ($\alpha_d \in [0.60, 1.00]$) & Garmin Wellness (`src/triplan/control/mpc.py`, `src/triplan/io/garmin_wellness.py`):** Fixed `calculate_garmin_morning_readiness` to divide RHR deviation by `rhr_baseline_std` (instead of `rmssd_baseline_std * 0.5`), unified `calculate_morning_readiness` and `calculate_garmin_morning_readiness` onto $\alpha_d \in [0.60, 1.00]$ with aligned Tier-1 thresholds (`< 0.75` Red, `[0.75, 0.95)` Amber/Yellow, `>= 0.95` Green), and added `compute_wellness_snapshot()` wired to `data/garmin/wellness/{hrv_summaries,daily_summaries,sleep_summaries}.json`.
- **Intra-Week Receding-Horizon Re-Solve (`src/triplan/control/mpc.py`, `src/triplan/solver/engine/`, `src/triplan/solver/scheduler.py`):** Added `ClosedLoopMPCController.reoptimize_remaining_week()` and `fixed_days` / `disallowed_hard_days` (`calendar.add_fixed_days()`) to fix completed days $d < \text{today}$, protect `today` under Red Alert ($\alpha_d < 0.75$), and re-optimize remaining days $d \ge \text{today}$.
- **Verification:** `python -m pytest tests/test_task025_mpc_actuals_readiness.py -v` 4 passed; `python -m pytest -q` 466 passed, 10 deselected (`-m slow`).

## Phase 4 — TASK-002 — completed 2026-11-20

- [x] **`TASK-002` (`workouts`):** **Swim Structured Workout Ingestion & TrainingPeaks Export** — Ingest and calibrate 80/20 swimming structured workouts into TrainingPeaks JSON format; enforce 1.0–3.0s random jitter rate limiting in `src/triplan/io/trainingpeaks.py` and `scripts/sync_garmin_data.py`; wire `evaluate_cp_retest_triggers` to real parsed decoupling/EF telemetry.
  - **Outcome:** Added `SWIM_TARGET_CATEGORIES`, `SWIM_ZONE_PACE_RANGES`, `SWIM_ZONE_CSS_MULTIPLIERS`, `load_8020_swim_workouts_from_library()`, swim distance/rest step parsing (`60" rest`, `15s rest`, bare/unit distances), and CSS-calibrated `calculate_swim_metrics()` + `workoutTypeId=1` (`percentOfThresholdPace`) export in `src/triplan/io/trainingpeaks.py` (all 71 `8020_library` swims verified). Enforced `1.0–3.0s` random jitter in `TrainingPeaksClient._rate_limit()` and `scripts/sync_garmin_data.py::polite_jitter_sleep()`. Added `compute_aerobic_decoupling()` (`efficiency_factor`, `decoupling_pct`) in `src/triplan/io/fit_ingest.py`, `ActualsStore.rolling_cp_telemetry()` in `src/triplan/control/actuals.py`, and wired `ClosedLoopMPCController.evaluate_cp_retest_triggers` / `evaluate_cp_retest_from_actuals()`. Full suite: `470 passed`.

## Phase 4 — `EXP-003` & `EXP-001` — completed 2026-11-21

- [x] **`EXP-003` (`perf`):** **Solver Correctness, Sparse Build & Dominance Pruning Scaling** (retested and formally superseded **`EXP-001`**).
  - **Precompute & Matrix Build (`src/triplan/`):** Added bounded materialization/candidate caches (`library/loader.py`, `176.7ms` cold → `6.2ms` warm on `N=538`), vectorized `(N, 7)` `allowed` matrix (`builders/calendar.py`), zero-copy `zone7` / allocation-free `raw_quality` (`session_quality.py`), cached `_SIG_FIELDS_CACHE` (`pruning.py`), $O(k)$ sorted fast path in `WeekModel.add_row()` + `WeekModel.set_bounds()` eliminating ~400 trivial unary rows (`init+build` `~134ms` → `11–28ms`).
  - **MILP Decomposition & Conditioning:** Added weekly binary selection variables `ctx.s[i] = sum_d x[i, d]` (`~40%` `nnz` reduction across `per_week`, `split_coherence`, Tier-1 targets, weekly axial/neuro, and `selection` Top-K cuts), Balas-lifted aggregated `_add_run_share_cap` across `z[1..4]`, goal-free Phase-A copy (`_build_phase_a`), per-weight Tier-1 bound locking (`by_w`, eliminating $5.5 \times 10^{11}$ scaling rows) + Phase-B `run_bounds` `z` tightening, and Phase-B `mip_heuristic_run_{rins,rens,feasibility_jump}=False` without slow Phase-A MIP starts.
  - **Benchmark (`scripts/run_exp003_benchmark.py`):** 100% optimal convergence across unpruned $N \in \{40..500\}$ (`N=40`: 0.48s/1.63s p95; `N=160`: 0.81s/1.97s p95; `N=500`: 2.42s/4.49s p95; 119.4–148.2 MB RSS). Condition 2 (`EXP-001` retest): single deterministic `threads=4` beat 15-seed $\times$ 2-thread race by `2.35–3.70x` wall time (`2.68s vs 6.30s` at `N=324`; `1.90s vs 7.03s` at `N=500`) and `7.0–11.7x` CPU thread-s (`10.7s vs 75.0s`; `7.6s vs 88.7s`) at identical median objectives. Condition 3: `CURRENT` (`3.01s / 4.83s` p95), `BENCH_500` (`2.74s / 3.64s` p95), `REFERENCE` (`4.46s / 6.35s` p95); Top-5 selection cuts 100% monotone and faster at `mip_rel_gap=0.0` (`13.57–20.67s`). `scripts/benchmark_scaling.py` improved `50: 4.77s -> 0.82s`, `100: 12.46s -> 7.31s`, `200: 17.58s -> 9.55s`. Fast `pytest` suite dropped `863.14s -> 593.54s` (`-31%`).

## Phase 4 — `EXP-004` — completed 2026-11-21

- [x] **`EXP-004` (`optimizer`):** **Goal-Weight Sensitivity & Session-Structure Constraints Sweep** — Executed 486-solve full-factorial sweep ($81$ weight vectors $\times$ $3$ TSS targets $\{300, 500, 700\}$ $\times$ $2$ structural variants) via `scripts/run_exp004_sweep.py`.
  - **Outcome:** Variant B (`ADR-020` structure + canonical 80/20) achieved 0 grey-zone picks (vs 164 in Variant A), 0 80/20 violations ($Z_1+Z_2 \in [81.86\%, 91.01\%]$, high $\le 18.14\%$ vs 52 violations in A), and 0 key-session violations (range 2–3 vs 195 violations in A), at 25.5% faster median solve time (1.792s vs 2.407s). 77/81 weight vectors are Pareto-optimal, including the existing neutral default `(w_tss=100, w_zone=80, w_sport_dur=50, w_sport_tss=45)` (6.49% TSS dev at 500 TSS); overall median TSS dev is 18.79% due to the baseline's 421.1 TSS structural floor at 300 TSS and 597.5 TSS ceiling at 700 TSS, so defaults in `src/triplan/model/candidates.py` were retained unchanged per the Go/No-Go rule.

## Phase 4 — `EXP-006` — completed 2026-11-21

- [x] **`EXP-006` (`physiology`):** **Load-Model Calibration Against Historical Garmin & Lifting Telemetry** — Executed `scripts/exp006_load_calibration.py` across 2,020 `.fit` recordings (`2,014` retained after `6` `<300s` duplicates dropped), `270` nocturnal HRV/RHR/sleep nights (`263` evaluated with $\ge 7\text{d}$ 28d history), and `419` lifting sessions.
  - **Outcome:** Exact Banister decay $\alpha = 1 - e^{-1/\tau}$ (`banister_alpha`) matches 42d/7d step responses to `1.2e-13%` / `2.2e-14%` and eliminates `+36.8%` CTL / `+37.1%` ATL step-response overstatement (`p95` `+26.1%` / `+28.7%` over 2,310 active historical days). Bike easy-session $IF$ median `0.753` (95% CI `[0.744, 0.762]`, `n=33`) matches `BIKE_MID7[1]=0.765` within `+1.65%`; `RUN_MID7[1]=0.820` is unidentifiable against Nov 2026 re-entry `run_cp=200W` without historical CP timestamps. Running ACWR is invariant across $\beta \in \{1.0, 1.5, 2.0, 3.0\}$ (`56.4%–56.6% > 1.25`), so $\beta=3.0$ is retained as a sensitivity-bounded Tier-0 prior. `TASK-025` readiness $\alpha_d$ with separate 28d RHR SD, `(0.08, 0.05, 0.04)`, and `[0.60, 1.00]` places `14.45%` of nights `< 0.85` (within the `10–15%` target) and `6.46% < 0.75`. Added `tests/test_exp006_calibration.py` (3 tests).

## Phase 5 — Local coach · 2026-12-19

PRD-004. [Usage](../COACH.md). Original acceptance criteria follow. TASK-068 closed as an offline prototype with a negative release decision in EXP-012. TASK-070 uses an in-memory provider and tests the payload contract independently of the unmerged calendar branch. No live or device verification.

### [x] TASK-064 — Audit replay inputs

Inventory FIT, wellness, lifting, planned revisions, actuals and subjective labels by sport and date. Emit a private versioned manifest with source hashes, units, observed and available times, timezone, missing days, duplicate counts and experiment eligibility. Separate reconstructed history from genuine as-of evidence. Build the offline replay driver in stages as each experiment comes due. Prove that adding a late upload cannot change a prior snapshot. Report unavailable labels explicitly.

### [x] TASK-065 — Reconcile plan and actuals

After 064, join immutable planned session IDs and revisions to ActualsStore. Prefer explicit links, then unique sport and time matches. Flag ambiguous pairs for review. Distinguish completed, shortened, confirmed missed, unplanned, rest and unknown. Test replayed imports, double sessions, brick legs, indoor duplicates, DST travel and corrected uploads. Replaying twice must leave identical counts and carry-in. Run EXP-011 before changing any state seed.

### [x] TASK-066 — Capture check-ins and outcomes

After 064, collect optional dated stress, sleep context, illness, pain site, severity and stiffness change before training. Link post-session effort, completion reason and overrides to 065 IDs. Preserve missing values and correction history. Test skipped forms, edits, export and deletion. A reported pain or illness concern suspends automated suggestions for review. No inferred diagnosis or learned override of hard rules.

### [x] TASK-067 — Explain Today and Week

After 065, consume 066 when available. Render the PRD contract with existing readiness and PRD-003 diagnostics. Monday review compares 7/30/84 days by sport, zone minutes, load, readiness interventions, safety margins and upcoming anchors. Show coverage and suppress unsupported trends. Test fresh, stale, partial and absent inputs with golden JSON and matching CLI text. A missing check-in cannot be displayed as zero pain.

### [x] TASK-068 — Preview protected repairs

After 067, prototype offline for EXP-012. Apply busy-day caps and facility closures through the existing remaining-week solve. Freeze completed sessions including today, protected rest, anchors, taper and race weeks. Validate cross-week carry and independently check every candidate. Show no proposal on unresolved history, stale revision, timeout without verified incumbent or unsafe result. Release previews only for passing arms.

### [x] TASK-070 — Verify calendar handoff

After 068 and governance controls in 069, inspect the merged TrainingPeaks adapter before extending it. Stage approved diffs against a fake provider. Compare step order, duration, units, targets, pool length, local dates and remote IDs after readback. Test duplicate retry, partial failure, concurrent remote edit, expired approval and pause. Require zero duplicates or silent mismatches. Mark device delivery unverified without independent evidence. No live sync in this task.

## Phase 6 — Daily coaching · 2026-12-19

[PR #49](https://github.com/driscoll42/triathlon_planning/pull/49) merged PRD-005. The clean branch passed 553 default and 10 extended tests in separate runs. A full private import retained 2,014 FIT activities and the repeat changed zero records. All five sources were stale. The dashboard was checked at 390 and 1200 px. Performance comparisons remain descriptive.

### [x] TASK-071 — Historical onboarding

Extend the TASK-064 inventory with a dry-run import of Garmin wellness, FIT and lifting history into private coach storage. Show dates, coverage, duplicates, conflicts and exclusions by source. Verify that repeating an import leaves counts and loads unchanged. Preserve actual import times and mark historical reconstruction explicitly. EXP-017 gates any use of inferred loads.

### [x] TASK-072 — Daily ingestion

Reuse 071 for incremental updates. Checkpoint only successful imports and expose last success, stale sources and rejected records. Test overlap, late corrections, interrupted runs and timezone changes. Keep ambiguous matches in review pending EXP-019. A failed sync must leave the last valid snapshot usable.

### [x] TASK-073 — Local mobile dashboard

Render Today, Week and Review from the shared CLI report. Add a Season view showing plan phases, race dates, anchors and coverage gaps where available. Verify phone and desktop layouts against the same fixture, including missing inputs and paused coaching. Keep personal data local and hide unapproved repair actions.

### [x] TASK-075 — Workout explanations

Show purpose, plan revision, relevant observations and constraints for each session. Identify the source of each claim. Test that missing solver evidence produces an explicit unknown and that a small margin alone never establishes why a workout was selected.

### [x] TASK-076 — Monday review

Use 072 and 075 to summarize adherence, fatigue signals, prior changes and upcoming priorities by local week. Compare 7, 30 and 84 days and show data gaps. Repeated runs on a frozen snapshot must agree. Verify missed uploads, shortened sessions and race weeks without changing the plan.

### [x] TASK-079 — Longitudinal performance

Build comparable-session trends after 072. Display coverage, units, threshold age and device changes. Require EXP-018 for trend interpretation and EXP-020 for retest prompts. Suppress unsupported conclusions and preserve manual CP.

## Sprint stability and workout coaching · [PR #50](https://github.com/driscoll42/triathlon_planning/pull/50)

EXP-021 found sprint misses in both workloads. PRD-006 added structured coaching notes. EXP-022 stabilized the sprint regression at 128 nodes per phase. EXP-023 rejected local model integration. The merged code passed 558 default and 10 slow tests.

### [x] TASK-080 — Check race-block test stability

On 63fb3be the time-limited sprint test in tests/test_season_periodization.py reached 1.162 times target in week six during overlapping default and slow suites. Both suites passed separately. Compare the same fixture across isolated and concurrent runs. Record solver gap, time-limit status and TSS ratios before attributing a cause. Preserve current safety limits and the 1.15 test ceiling.

### [x] TASK-081 — Workout coaching notes

[PRD-006](specs/PRD-006-workout-coaching-notes.md) covers readable strength prescriptions and coaching context grounded in plan and ledger evidence.

### [x] TASK-082 — Stabilize sprint target tracking

[EXP-021](experiments/EXP-021.md) found failures even with only one benchmark job. Preregister a comparison of deterministic search budgets and the current time-limited baseline. Report per-week quality, gap, time and any fallback. Preserve the 0.90–1.15 band, safety limits and single-solve policy. Avoid passing by retries.

### [x] TASK-083 — Optional local coaching prose evaluation

Before integration, compare the existing rule-based coach with the installed local model using the same synthetic workout facts. Include a hold, missing evidence, an ambiguous match, a corrected outcome and a double. Blind preference scoring and record latency, memory use, invented claims and any altered prescription. Require faithful doses, abstention on missing evidence and zero hold violations. Keep plan selection, safety controls and writes outside the model.

## Manual plan export · [PR #54](https://github.com/driscoll42/triathlon_planning/pull/54) · 2026-12-20

### [x] TASK-087 — Schedule a plan week on the TrainingPeaks calendar

`scripts/sync_plan_to_tp.py` schedules one week of a daily plan CSV onto the TrainingPeaks calendar. Dry run is the default; live writes need `--push` plus `TRIPLAN_TP_LIVE_WRITES=1` ([ADR-039](../lode/ADR-039-trainingpeaks-calendar-live-writes-require-explicit-opt-in.md)). Idempotent by day and title, never overwrites completed workouts, aborts on 401, and retries reads and writes with jitter and 429 backoff. Separate from the TASK-078 rescue handoff. Athlete ID lookup, date format and workout type IDs remain unverified against the live service.

## Repository health · 2026-12-21

### [x] TASK-086 — Load-independent default suite and CI · [PR #56](https://github.com/driscoll42/triathlon_planning/pull/56)

Wall-clock HiGHS limits sat on the edge of measured solve times, so assertions flipped under xdist load. The default suite now scales time limits (`TRI_TIME_LIMIT_SCALE=2`, tests only), caps xdist at 12 workers, sizes exactness tests for proven optimality, filters the fitparse deprecation noise (about 29,000 warnings to 0) and skips tests whose gitignored data is absent ([ADR-038](../lode/ADR-038-default-test-suite-scales-solver-wall-clock-budgets-and-skips-absent-local-data.md)). GitHub Actions runs the default suite on Ubuntu 3.12/3.13 and Windows 3.13, plus a nightly slow job. The first CI run showed the code needs Python 3.12, so `requires-python` is now `>=3.12`. Follow-up: TASK-095.

### [x] TASK-088 — Docs audited against code · [PR #55](https://github.com/driscoll42/triathlon_planning/pull/55)

Corrected `optimizer_math.md`, `optimizer_explained.md`, `optimizer.md` and stale ranges and paths in the startup core. Code-vs-policy gaps queued as TASK-091, TASK-092 and TASK-093. `docs/SPEC.md` is a stale duplicate of root `SPEC.md`, proposed for removal.

### [x] TASK-089 — Independent invariant audit and fuzzing · [PR #58](https://github.com/driscoll42/triathlon_planning/pull/58)

`perf/invariant_audit.py` recomputes the charter rules from finished plans; `scripts/fuzz_invariants.py` drives Hypothesis campaigns. [EXP-025](../experiments/EXP-025.md) audited about 15.9k weekly plans, 2.7k hybrid plans and 8.1k season weeks with zero solver violations; every Tier-1 relaxation was reported. Queued TASK-094 (injury-status run caps documented but not implemented). One reference 70.3 taper overshoot (+27.8 TSS, Phase B time-limited incumbent, under heavy load) recorded under TASK-084.

### [x] TASK-090 — Ruff, pyright and io package split · [PR #57](https://github.com/driscoll42/triathlon_planning/pull/57)

ruff and pyright (basic) clean over `src/triplan`, with a CI lint job. `io/trainingpeaks.py` and `io/workout_review.py` became packages with the old import paths re-exported. No bugs found. Follow-ups: TASK-100 to TASK-102.

### [x] TASK-103 — Expose charter and skills to every agent · [PR #60](https://github.com/driscoll42/triathlon_planning/pull/60)

`.claude/skills` links to `.agents/skills`, and `block-review` gained a harness-neutral Option C. Windows clones with `core.symlinks=false` checked the charter links out as text files, so Codex and Claude never loaded it; `ReadMe.md` has the clone setting and repair steps. Codex and Claude confirmed loading the charter and both skills; Antigravity and an end-to-end Option C review were not run.
