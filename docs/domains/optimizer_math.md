# Optimizer Mathematical Specification

This document provides the complete mathematical formulation of the weekly training optimization model: pre-solve candidate filtering, decision variables, objective functions across all operating profiles, Tier-0 hard constraints, Tier-1 lexicographic slacks, cross-week dynamical constraints, symmetry breaking, and Top-$K$ plan extraction.

> **Audited against code (TASK-088).** Every formula below was checked against `src/triplan/solver/engine/` (the unified `WeekModel` engine, `ADR-017`), `src/triplan/solver/safety_constraints.py`, `src/triplan/solver/pruning.py` and `src/triplan/control/{carry,periodization,season}.py`. Where this text and the code disagree, the code is the truth and this text is a bug. Open ADR/INVARIANTS-vs-code disagreements are tracked as tasks in `docs/TASKS.md` (TASK-091, TASK-092, TASK-093), not resolved here. Plain-English companion: [optimizer_explained.md](optimizer_explained.md). Narrative and module map: [optimizer.md](optimizer.md).

### Implementation map (constraint family to code)
Paths are relative to `src/triplan/solver/`. `engine/` builders run in the fixed order of `engine/engine.py:UnifiedWeekEngine.build_model`.

| Family | Where |
| :--- | :--- |
| Pre-solve pipeline (grey-zone drop, hard reclassification, feasibility filter, 80/20 pruning, combos, dominance) | `engine/engine.py:UnifiedWeekEngine.__init__`; `engine/session_quality.py`; `pruning.py:{filter_feasible_candidates, prune_8020_candidates, prune_dominated_candidates}`; `../library/compound.py:make_lift_easy_combos` |
| Columns, uniqueness `s_i`, unary gating, day caps, session partition / per-sport cap, fixed days | `engine/builders/calendar.py:{make_allowed, add_variables, add_uniqueness, add_fixed_days, add_duration_caps, add_day_counts, add_session_partition, add_session_links}` |
| Tier-0 safety: axial/neuro caps, rolling 48h, hard/easy, antagonism, deadlift lockout, 48h run spacing, non-consecutive strength, single-run share, absolute long-run cap | `safety_constraints.py:{add_tier0_safety, _add_run_share_cap, resolve_long_run_cap}` (wired by `engine/builders/orthopedic.py:add_safety`) |
| Meso-only adjacency rows and weekly run-strain cap | `engine/builders/orthopedic.py:{add_meso_adjacency, add_weekly_run_strain_cap}` |
| Tier-1 slacks (anchors, frequencies, strides, heavy-strength count, rest days) and lexicographic weights | `safety_constraints.py:{Tier1Registry, add_tier1_targets}` |
| Key sessions, Hard-Days-Hard, window gating, combo/brick exclusivity, AM/PM order | `engine/builders/session_structure.py` |
| Canonical 80/20 (hard bounds, soft target, Zone X) | `engine/builders/intensity_structure.py:add_canonical_8020` |
| Split coherence, movement linking, barbell share | `engine/builders/strength.py` |
| Tier-2 costs and soft goals (meso / hybrid / legacy, TTE) | `engine/builders/goals.py`; `engine/model.py:WeekModel.declare_soft_goals` |
| Carry-in boundary rows, running ACWR, run-strain ODI, CTL ramp, run-minutes guard | `engine/builders/load_dynamics.py`; state in `engine/carry_in.py`; constants in `control/carry.py:load_state_for_week`, `physiology/state.py` |
| Week-reversal symmetry row | `engine/builders/symmetry.py:add_reversal_symmetry` |
| Two-phase solve and Top-K cuts | `safety_constraints.py:lexicographic_solve`; `engine/engine.py:{solve, _add_cut}` |
| Outer season policies (progression guard, deload relief, re-entry relief, race floor) | `control/periodization.py`, `control/season.py` |

---

## 1. Problem Scope & Operating Profiles

The optimizer formulates one 7-day training week (Monday through Sunday) as a **Mixed-Integer Linear Program (MILP)** solved deterministically under a strict **three-tier hierarchy**:

1. **Tier 0 (Hard Constraints):** Physiological, orthopedic, biomechanical, calendar, and intensity-distribution boundaries that are **never** relaxed.
2. **Tier 1 (Lexicographic Target Slacks):** Named integer relaxation variables ($\sigma$) for minimum structural and frequency targets, minimized strictly before any Tier-2 goal in **Phase A** and locked for **Phase B**.
3. **Tier 2 (Soft Goals & Costs):** Dimensionless normalized goal deviations and per-workout / daily-structure objective terms, minimized in **Phase B**.

Three operating profiles (`EngineOptions` presets in `engine/config.py`: `meso_options`, `hybrid_options`, `legacy_options`) share this unified formulation. They are reached through the facades `solver/scheduler.py:TriathlonMILPScheduler`, `solver/hybrid.py:HybridAthleteMILPOptimizer` and `solver/highs_optimization.py:optimize_weekly_schedule`:
- **Mesocycle Scheduler (`meso`):** Partition-and-brick daily session model (allowing weekend Bike+Run bricks to share a window alongside a third session), normalized weekly TSS / 5-zone / sport-duration / Bike-Run TSS-split / TTE-progression goals, canonical 80/20 bounds, and selection-based Top-$K$ extraction.
- **Hybrid Athlete (`hybrid`):** Per-sport daily cap model ($\le 2$ workouts/day, $\le 1$ per sport/day), strength split-architecture coherence, Olympic barbell set share, movement-pattern set targets, asymmetric per-sport TSS / set-count goals, canonical 80/20 bounds, and selection-based Top-$K$ extraction.
- **Legacy Day Scheduler (`legacy`):** Single-workout-per-day model with exact weekly workout count, hard/easy and long-run adjacency, sport count bounds, weekly TSS tolerance band, weekly high-intensity ceiling, and single-solve ($K=1$) ratio goal programming.

---

## 2. Sets, Indices, and Parameters

### 2.1 Index Sets
| Symbol | Definition |
| :--- | :--- |
| $D = \{0, 1, 2, 3, 4, 5, 6\}$ | Calendar days of the planning week (Mon $= 0, \dots,$ Sun $= 6$) |
| $D_{\text{wd}} = \{0, 1, 2, 3, 4\}$, $D_{\text{we}} = \{5, 6\}$ | Weekdays and weekends |
| $\mathcal{S} = \{\text{Swim}, \text{Bike}, \text{Run}, \text{Strength}\}$ | Core training sports |
| $\mathcal{S}_{\text{end}} = \{\text{Swim}, \text{Bike}, \text{Run}, \text{Brick}\}$ | Endurance disciplines |
| $\mathcal{M} = \{\text{Posterior\_Chain}, \text{Anterior\_Chain}, \text{Push}, \text{Pull}\}$ | Strength movement patterns |
| $\mathcal{Z}_7 = \{\text{Z1}, \text{Z2}, \text{ZX}, \text{Z3}, \text{ZY}, \text{Z4}, \text{Z5}\}$ | Canonical 80/20 7-zone intensity scale |
| $\mathcal{Z}_5 = \{1, 2, 3, 4, 5\}$ | Legacy 5-zone view ($\text{ZX}$ folded into Z3; $\text{ZY}$ folded into Z4) |
| $W = \{0, \dots, N-1\}$ | Candidate workout pool remaining after pre-solve filtering |

### 2.2 Candidate Workout Attributes ($i \in W$)
For each candidate workout $i$:
- **Scalar loads & costs:** duration $D_i$ (min), aerobic $\text{TSS}_i$, mechanical strain $S^{\text{mech}}_i$, autonomic nervous system cost $\text{ANS}_i$, durability score $\text{Durab}_i \in [0, 10]$, threshold-or-harder minutes $t^{\text{thr}}_i$, schedule friction penalty $p^{\text{fric}}_i \in [0, 1]$, axial spinal load $X_i$, central/peripheral neuromuscular load $N_i$, Olympic barbell sets $\text{BB}_i \in \mathbb{Z}_{\ge 0}$, dumbbell/bodyweight sets $\text{DB}_i \in \mathbb{Z}_{\ge 0}$, and movement-pattern sets $\text{sets}_{i,\mu} \in \mathbb{Z}_{\ge 0}$ ($\mu \in \mathcal{M}$).
- **Provenance:** $\text{ANS}_i$, $S^{\text{mech}}_i$ and strength TSS are computed from zone minutes by `physiology/load_model.py` (`ans_cost`, `zone_strain`; `ADR-034`) when the library is built, never typed in; $\text{Durab}_i$ and $t^{\text{thr}}_i$ come from the interval parse in `library/intervals.py` (`ADR-036`). The solver only reads these columns (`engine/config.py:WorkoutTable`).
- **Zone minutes:** 5-zone vector $(t^{(5)}_{i,1}, \dots, t^{(5)}_{i,5})$, 7-zone vector $(t_{i,\text{Z1}}, \dots, t_{i,\text{Z5}})$, and **endurance-only 7-zone vector**:
  $$t^{\text{end}}_{i,z} = \begin{cases} t_{i,z} & \text{if } \text{sport}_i \in \mathcal{S}_{\text{end}} \\ t^{\text{cardio}}_{i,z} \text{ for } z \in \{\text{Z1}, \text{Z2}\},\; 0 \text{ otherwise} & \text{if } i \text{ is a lift + easy cardio combo} \\ 0 & \text{if } i \text{ is plain Strength} \end{cases}$$
- **Effective running component** (incorporating standalone runs, lift+easy-run combos, and Bike$\to$Run brick run legs):
  $$D^{\text{run}}_i = \begin{cases} D_i & \text{if } \text{sport}_i = \text{Run} \\ D^{\text{cardio}}_i & \text{if } \text{cardio\_sport}_i = \text{Run} \\ D^{\text{brick\_run}}_i & \text{if } \text{sport}_i = \text{Brick} \\ 0 & \text{otherwise} \end{cases}, \qquad S^{\text{run}}_i = \begin{cases} S^{\text{mech}}_i & \text{if } \text{sport}_i = \text{Run} \\ S^{\text{cardio}}_i & \text{if } \text{cardio\_sport}_i = \text{Run} \\ S^{\text{brick\_run}}_i & \text{if } \text{sport}_i = \text{Brick} \\ 0 & \text{otherwise} \end{cases}$$

### 2.3 Structural & Biomechanical Candidate Subsets
- $W_s = \{i \in W : \text{sport}_i = s\}$ for $s \in \mathcal{S}$.
- **Extended sport membership** (for combo & brick exclusivity and frequency bounds):
  $$W^+_s = W_s \cup \{i \in W : \text{cardio\_sport}_i = s\} \cup \{i \in W : s \in \{\text{Bike}, \text{Run}\} \land \text{sport}_i = \text{Brick} \land D^{\text{brick\_run}}_i > 0\}$$
- $W_{\text{run}} = \{i \in W : \text{sport}_i = \text{Run} \lor \text{cardio\_sport}_i = \text{Run} \lor (\text{sport}_i = \text{Brick} \land D^{\text{brick\_run}}_i > 0)\}$.
- $W_{\text{heavy\_run}}$: standalone Run workouts marked heavy/threshold/interval, or flagged `long_run` with $D_i \ge 70\text{ min}$ or $\text{anchor}_i = 1$; plus Brick workouts with hard run leg, $D^{\text{brick\_run}}_i \ge 70\text{ min}$, `heavy_run`, or (`long_run` with $D^{\text{brick\_run}}_i \ge 70\text{ min}$ or $\text{anchor}_i = 1$).
- $W_{\text{str}} = W_{\text{Strength}}$; $W_{\text{heavy\_str}} \subseteq W_{\text{str}}$ (heavy lower-body strength, squat, or deadlift sessions).
- **Biomechanical conflict sets:**
  - $W_{\text{dl}} \subseteq W_{\text{str}}$: heavy deadlift sessions (or untagged heavy strength conservatively treated as deadlift-class).
  - $W_{\text{sq}}$: heavy squat sessions.
  - $W_{\text{press}}$: heavy upper-body pressing sessions.
  - $W_{\text{ht\_bike}}$: high-torque cycling sessions.
  - $W_{\text{css}}$: critical swim speed (threshold) swimming sessions.
- **Intensity & key sets:**
  - $W_{\text{hard\_end}} = \{i \in W : \text{sport}_i \in \mathcal{S}_{\text{end}} \land \text{hard\_endurance}_i = 1\}$.
  - $W_{\text{hard}} = W_{\text{hard\_end}} \cup W_{\text{heavy\_str}}$.
  - $W_{\text{stride}}$: stride-bearing sessions; $W_{\text{anchor}}$: mandatory keystone anchor sessions; $W_{\text{key}}$: key sessions.
  - $W_{\text{UL}}, W_{\text{HLM}} \subseteq W$: workouts belonging exclusively to the Upper/Lower or Full-Body HLM split architecture.

---

## 3. Pre-Solve Candidate Preparation & Filtering

Before constructing the MILP matrix, the candidate library undergoes five deterministic transformations, applied in this order by `UnifiedWeekEngine.__init__` (grey-zone drop, hard reclassification, feasibility filter, 80/20 pruning, combo synthesis, dominance pruning). All are disabled in `legacy` mode (`legacy_options`):

### 3.1 Quality Minutes ($q_i$), Grey-Zone Pre-Filter, and Hard/Key Classification
For each endurance candidate $i \in \mathcal{S}_{\text{end}}$, raw Z4-equivalent quality minutes are:
$$q^{\text{raw}}_i = \sum_{z \in \mathcal{Z}_7} w^{\text{qual}}_z \, t_{i,z} - \mathbb{I}[i \in W_{\text{stride}}] \cdot w^{\text{qual}}_{\text{Z5}} \, t_{i,\text{Z5}}, \qquad w^{\text{qual}} = \left(0,\, 0,\, \tfrac{1}{6},\, \tfrac{1}{3},\, \tfrac{2}{3},\, 1,\, 1\right)$$
Alactic Z5 strides ($\le 20\text{ s}$) carry zero quality weight. An incidental surge allowance ($q_{\text{noise}} = 2.0$, $q_{\text{noise/h}} = 1.0\text{ h}^{-1}$) filters noise on long easy sessions:
$$q_i = \begin{cases} 0 & \text{if } i \notin \mathcal{S}_{\text{end}} \text{ or } q^{\text{raw}}_i \le q_{\text{noise},s_i} + q_{\text{noise/h},s_i} \cdot \frac{D_i}{60} \\ q^{\text{raw}}_i & \text{otherwise} \end{cases}$$
(`session_quality.py:{raw_quality, quality}`.) With default hard threshold $q_{\text{hard}} = 5.0$ (per sport, override via the `session_quality` config key) and long-session thresholds $D^{\text{long}}_{\text{Run}} = 70\text{ min}$, $D^{\text{long}}_{\text{Bike}} = 120\text{ min}$ ($\infty$ otherwise):
- **Hard endurance:** $\text{hard\_endurance}_i = 1 \iff i \in \mathcal{S}_{\text{end}} \land q_i \ge q_{\text{hard},s_i}$.
- **Grey-zone exclusion:** Any non-anchor, non-test endurance workout with $0 < q_i < q_{\text{hard},s_i}$ is dropped prior to building the model.
- **Key session:** $i \in W_{\text{key}} \iff i \in \mathcal{S}_{\text{end}} \land (\text{hard\_endurance}_i = 1 \lor i \in W_{\text{anchor}} \lor D_i \ge D^{\text{long}}_{s_i})$.

### 3.2 Unary Tier-0 Feasibility Pre-Filter
Any non-anchor, non-required-test candidate $i$ is dropped if it violates daily axial load ($X_i > X^{\max}_{\text{day}}$) or has zero days $d \in D$ satisfying all unary gates:
$$\text{allowed}(i, d) = 1 \;\land\; \big(d \notin D_{\text{wd}} \lor D_i \le D^{\max}_{\text{wd}}\big) \;\land\; N_i \le \alpha_d \, N^{\max}_{\text{day}}$$
where $\alpha_d \in [0.60, 1.00]$ is the morning readiness scalar (`control/mpc.py`) and $D^{\max}_{\text{wd}}$ is `weekday_single_workout_cap` (`pruning.py:filter_feasible_candidates`). If required heavy strength sessions $= 0$, all $i \in W_{\text{heavy\_str}}$ are dropped. The filter keeps anchors and `required_test` workouts unconditionally.

### 3.3 Stratified 80/20 Library Pruning
Curated core workouts, anchors, test sessions, and stride-bearing workouts are always retained. Within the general `8020_library` provenance pool (`pruning.py:prune_8020_candidates`, `ADR-029`):
1. Near-duplicates within $(|\Delta D| \le 2.0\text{ min}, |\Delta \text{TSS}| \le 3.0)$ of a curated workout matching $(\text{sport}, \text{bucket}, \text{is\_indoor\_bike})$ are removed (where $\text{bucket} \in \{\text{easy}, \text{tempo}, \text{hi}\}$).
2. If canonical long-course runs are present, 80/20-library `easy` runs with $D_i > 70\text{ min}$ are excluded so support-run slots stratify across $\le 70\text{ min}$.
3. Up to $(\text{easy}=6, \text{tempo}=4, \text{hi}=4)$ evenly spaced representatives across $(D_i, \text{TSS}_i)$ are kept per $(\text{sport}, \text{bucket})$, always preserving the lowest-strain $59\text{–}65\text{ min}$ easy Run when available.

### 3.4 Lift + Easy Cardio Compound Synthesis
When enabled, every plain heavy lower-body lift and up to 2 duration-distinct non-heavy lifts (`max_non_heavy_bases`) spawn up to 2 compound candidates each (`max_combos_per_lift`) by appending $m = 20\text{ min}$ (`combo_cardio_max_minutes`) of strictly $50/50$ Z1/Z2 Bike (for heavy lower-body lifts) or Bike/Run (for other lifts). All loads add to the base lift's loads; the compound retains $\text{sport} = \text{Strength}$ while exposing $\text{cardio\_sport}$ and $\text{cardio\_minutes}$ to cardio and running constraints, and passes through the unary feasibility filter.

### 3.5 Exact-Clone Dominance Pruning
Non-protected workouts in $\mathcal{S}$ that are identical across all structural, load, zone, flag, muscle-set, and split-group attributes are grouped. Within each group, up to $\min(7, \max(1, f^{\max}_s))$ workouts are kept (ranked by lowest `preference_penalty`, lowest variety cost $\nu_i$, highest `durability_score`, and curated provenance preferred over 80/20-library); any candidate dominated across all three cost-only terms is dropped without affecting optimality.

---

## 4. Decision Variables

### 4.1 Assignment & Structural Binaries
| Variable | Domain | Meaning |
| :--- | :--- | :--- |
| $x_{i,d}$ | $\{0, 1\}$ | $1$ if workout $i \in W$ is scheduled on day $d \in D$ |
| $s_i$ | $\{0, 1\}$ | Weekly selection indicator: $s_i = \sum_{d \in D} x_{i,d}$ |
| $y_{s,d}$ | $\{0, 1\}$ | $1$ if sport $s \in \mathcal{S}$ occurs on day $d$ (`meso`, `hybrid`) |
| $\text{double}_d$ | $\{0, 1\}$ | $1$ if day $d$ hosts a multi-window (double) schedule (`meso`, `hybrid`) |
| $\text{rest}_d$ | $\{0, 1\}$ | $1$ if day $d$ is a full rest day (`meso`, `hybrid`) |
| $\text{brick}_d$ | $\{0, 1\}$ | $1$ if day $d$ hosts both Bike and Run (`meso`, `hybrid`) |
| $\text{hard\_day}_d$ | $\{0, 1\}$ | $1$ if day $d$ contains any hard endurance or heavy strength session |
| $u_{\mu,d}$ | $\{0, 1\}$ | $1$ if movement pattern $\mu \in \mathcal{M}$ is trained on day $d$ (`hybrid`) |
| $z_{\text{split}}$ | $\{0, 1\}$ | Split architecture: $1 =$ Upper/Lower, $0 =$ Full-Body HLM (`hybrid`) |

### 4.2 Single-Run Share Auxiliaries (when $W_{\text{run}} \neq \emptyset$)
- $z_1, z_2, z_3, z_{\ge 4} \in \{0, 1\}$: mutually exclusive indicators for $1$, $2$, $3$, or $\ge 4$ runs scheduled in the week.
- $v \in \mathbb{Z} \cap [0, n_{\text{upper}}]$: realized run count when $n_{\text{runs}} \ge 4$ ($0$ otherwise).
- $r_{\text{tot}} \in [0, \sum_{i \in W_{\text{run}}} D^{\text{run}}_i]$ (continuous): total weekly running minutes.

### 4.3 Tier-1 Named Integer Slacks ($\sigma \in \Sigma$)
| Slack Variable | Domain | Meaning |
| :--- | :--- | :--- |
| $\sigma_{\text{anc}, i}$ | $\{0, 1\}$ | $1$ if anchor $i \in W_{\text{anchor}}$ is dropped |
| $\sigma_{\text{freq}, s}$ | $\{0, \dots, f^{\min}_s\} \cap \mathbb{Z}$ | Shortfall below sport-$s$ minimum frequency $f^{\min}_s$ |
| $\sigma_{\text{stride}}$ | $\{0, \dots, n^{\min}_{\text{stride}}\} \cap \mathbb{Z}$ | Shortfall below minimum stride sessions $n^{\min}_{\text{stride}}$ |
| $\sigma_{\text{heavy}}$ | $\{0, \dots, n^{\text{req}}_{\text{heavy}} - 1\} \cap \mathbb{Z}$ | Shortfall below required heavy strength (hard floor of $1$ if $n^{\text{req}}_{\text{heavy}} > 0$) |
| $\sigma_{\text{rest,lo}}$ | $\{0, \dots, \max(r^{\min} - 1, 0)\} \cap \mathbb{Z}$ | Rest-day shortfall below $r^{\min}$ (hard floor of $1$) |
| $\sigma_{\text{rest,hi}}$ | $\{0, \dots, 7 - r^{\max}\} \cap \mathbb{Z}$ | Rest-day excess above $r^{\max}$ |
| $\sigma_{\text{key}}$ | $\{0, \dots, k^{\min}\} \cap \mathbb{Z}$ | Shortfall below key-session minimum $k^{\min}$ |
| $\sigma_{\text{hdh}, d}$ | $\{0, 1\}$ | $1$ if heavy strength on two-window day $d$ is not stacked on a hard endurance day |
| $\sigma_{\text{acwr}}$ | $\{0, 1\}$ | $1$ if the running mechanical ACWR undertraining floor is waived |

### 4.4 Tier-2 Soft-Goal Deviations
For each soft goal $g$, continuous non-negative overshoot and undershoot variables $d^+_g, d^-_g \ge 0$ (bounded above by $10^4$ in `hybrid` mode; unbounded in `meso` and `legacy`).

---

## 5. Objective Functions & Two-Phase Lexicographic Solve

### 5.1 Phase A: Tier-1 Lexicographic Slack Minimization
Each Tier-1 slack category $c$ occupies a unique rank $k(c) \in \{0, 1, \dots\}$ from cheapest to most protected:
1. **Prepended (cheapest):** `extend_rest_days`, `unstack_heavy_strength`, `reduce_key_sessions`
2. **Athlete relaxation order** (default): `drop_stride_count`, `shorten_or_drop_anchor:Swim`, `reduce_frequency:Swim`, `shorten_or_drop_anchor:Run`, `reduce_frequency:Run`, `shorten_or_drop_anchor:Bike`, `reduce_frequency:Bike`, `reduce_rest_days_to_min_1`, `reduce_heavy_strength_count_to_min_1`
3. **Appended (most protected):** `shorten_or_drop_anchor:Strength`, `reduce_frequency:Strength`, `shorten_or_drop_anchor:Brick`, `reduce_frequency:Brick`

Because at most $7$ units of slack can occur in any category, weighting by $B^{k(c)}$ with base $B = 8$ makes the scalarized sum strictly lexicographic:
$$\min \; Z_{\text{Tier-1}} = \sigma_{\text{acwr}} + \sum_{\sigma \in \Sigma \setminus \{\sigma_{\text{acwr}}\}} 8^{k(c(\sigma))} \, \sigma$$
($\sigma_{\text{acwr}}$ carries unit weight $1.0$, equal to $8^0$). Phase A is solved to optimality (`mip_rel_gap = 0`, `mip_abs_gap = 0.5`). On every non-`hybrid` goal profile, the unbounded Tier-2 goal rows (`goal:*`, `8020_low_target`, `8020_zone_x`) are deleted from the Phase A copy of the model (`engine.py:solve._build_phase_a`); `hybrid` keeps them because its deviations are bounded by $10^4$. `legacy` has no Tier-1 layer, so it has no Phase A. The relaxation order is `Tier1Registry` (`safety_constraints.py`); `DEFAULT_RELAXATION_ORDER` there also lists the Tier-2 goal `reduce_weekly_tss`, which is skipped for ranking. The $\sigma_{\text{acwr}}$ waiver has weight $1.0$, the same weight as the cheapest ranked category (`extend_rest_days`, $8^0$), so the two are tied rather than strictly ordered.

### 5.2 Phase B: Tier-1 Locking & Tier-2 Optimization
After Phase A returns optimal values $\sigma^*$, every weight group $W_w = \{\sigma \in \Sigma : \text{weight}(\sigma) = w\}$ is locked to $v^*_w = \sum_{\sigma \in W_w} \text{round}(\sigma^*)$ (zeroed via bounds if $v^*_w = 0$, fixed via bounds if $|W_w| = 1$, or constrained via $\sum_{\sigma \in W_w} \sigma \le v^*_w + 0.5$ if $|W_w| > 1$), Tier-1 costs are set to $0$, and `run_share` indicators $z_1..z_4$ are tightened to the realized run-count range $[f^{\min}_{\text{Run}} - \sigma^*_{\text{freq,Run}},\, f^{\max}_{\text{Run}}]$. Phase B then minimizes $Z_{\text{Tier-2}}$ to relative gap $1\%$ (the engine's `mip_rel_gap`, default $0.01$) with `mip_abs_gap = 1e-6`, sub-MIP heuristics (RINS, RENS, feasibility jump) switched off, and falls back to the Phase A incumbent if Phase B finds none (`safety_constraints.py:lexicographic_solve`). Later Top-$K$ solves reuse the locked model and run Phase B only. There is no MIP start of the Phase A solution in Phase B (see discrepancy TASK-091).

### 5.3 Tier-2 Objective: Mesocycle Scheduler (`meso`)
$$\min \; Z^{\text{meso}}_{\text{Tier-2}} = \sum_{i \in W} c^{\text{meso}}_i \, s_i + w_{\text{double}} \sum_{d \in D} \text{double}_d + G^{\text{meso}} + G^{\text{80/20}} + G^{\text{TTE}}$$

1. **Per-Workout & Double-Day Costs:**
   $$c^{\text{meso}}_i = -w_{\text{durab}} \frac{\text{Durab}_i}{\max_{j \in W} \text{Durab}_j} + w_{\text{fric}} \, p^{\text{fric}}_i + w_{\text{variety}} \, \nu_i$$
   Defaults: $w_{\text{durab}} = 25.0$, $w_{\text{fric}} = 5.0$, $w_{\text{variety}} = 4.0$, $w_{\text{double}} = 0.5$.
   The multi-week variety recency weight $\nu_i$ (zero for anchors and non-key workouts; `engine/variety.py`) over window $V$ (`variety_window`, default $3$; the carry-in keeps at most `VARIETY_MEMORY_WEEKS` $= 4$ weeks) is, with $L$ the number of remembered weeks and $V' = \min(V, L)$:
   $$\nu_i = \begin{cases} \displaystyle\sum_{k=0}^{V'-1} \frac{V' - k}{V'} \, \mathbb{I}\!\left[\text{code}_i \in K_{w-1-k}\right] & \text{if } i \in W_{\text{key}} \setminus W_{\text{anchor}} \\ 0 & \text{otherwise} \end{cases}$$
   where $K_{w-1-k}$ is the set of non-anchor key workout codes scheduled $k+1$ weeks earlier. The denominator is $V'$, not $V$, so a season with fewer than $V$ weeks of history uses the shorter window (`variety.py:recency_weights`). In the cost, $p^{\text{fric}}_i$ is the workout's `preference_penalty`.

2. **Dimensionless Mesocycle Soft Goals ($G^{\text{meso}}$):**
   With target weekly TSS $T_{\text{TSS}}$ (default $540.0$) and nominal weekly duration $D_{\text{nom}}$ (default $640.0$):
   $$G^{\text{meso}} = \frac{w_{\text{tss}}}{T_{\text{TSS}}}\left(d^+_{\text{tss}} + d^-_{\text{tss}}\right) + \sum_{z \in \mathcal{Z}_5} \frac{w_{\text{zone}}}{D_{\text{nom}}}\left(d^+_{\text{zone},z} + d^-_{\text{zone},z}\right) + \sum_{s \in \mathcal{S}} \frac{w_{\text{sdur}}}{D_{\text{nom}}}\left(d^+_{\text{sdur},s} + d^-_{\text{sdur},s}\right) + \sum_{s \in \{\text{Bike}, \text{Run}\}} \frac{w_{\text{stss}}}{T_{\text{TSS}}}\left(d^+_{\text{stss},s} + d^-_{\text{stss},s}\right)$$
   Defaults: $w_{\text{tss}} = 100.0$, $w_{\text{zone}} = 80.0$, $w_{\text{sdur}} = 50.0$, $w_{\text{stss}} = 45.0$ (`MesoCycleTargetsAndConstraints`, `model/candidates.py`), with default targets $p^{\text{tgt}}_z = (0.25, 0.55, 0.14, 0.05, 0.01)$, $r^{\text{dur}} = (\text{Swim } 0.15, \text{Bike } 0.45, \text{Run } 0.33, \text{Strength } 0.07)$ and $r^{\text{tss}} = (\text{Bike } 0.60, \text{Run } 0.40)$.
   The associated equality rows are:
   - **Weekly TSS:** $\displaystyle\sum_{i \in W} \text{TSS}_i \, s_i - d^+_{\text{tss}} + d^-_{\text{tss}} = T_{\text{TSS}}$
   - **5-Zone Balance ($z \in \mathcal{Z}_5$):** $\displaystyle\sum_{i \in W} \left(t^{(5)}_{i,z} - p^{\text{tgt}}_z D_i\right) s_i - d^+_{\text{zone},z} + d^-_{\text{zone},z} = 0$
   - **Sport Duration Splits ($s \in \mathcal{S}$):** $\displaystyle\sum_{i \in W} \left(D^{\text{split}}_{i,s} - r^{\text{dur}}_s D_i\right) s_i - d^+_{\text{sdur},s} + d^-_{\text{sdur},s} = 0$, where Bike$\to$Run bricks split into $D^{\text{brick\_run}}_i$ for Run and $\max(0, D_i - D^{\text{brick\_run}}_i)$ for Bike
   - **Bike / Run TSS Split ($s \in \{\text{Bike}, \text{Run}\}$):** summed over $I_{\text{BR}} = W_{\text{Bike}} \cup W_{\text{Run}} \cup W^{\text{brick}}_{\text{Run}}$,
     $$\sum_{i \in I_{\text{BR}}} \left(\text{TSS}^{\text{split}}_{i,s} - r^{\text{tss}}_s \text{TSS}_i\right) s_i - d^+_{\text{stss},s} + d^-_{\text{stss},s} = 0$$
     where Bike$\to$Run bricks allocate $\text{TSS}_i \cdot \frac{D^{\text{brick\_run}}_i}{\max(D_i, 10^{-9})}$ to Run and the remainder to Bike.

3. **Canonical 80/20 Soft Goals ($G^{\text{80/20}}$)** (active in both `meso` and `hybrid`):
   Over $I_{\text{end}} = \{i \in W : T^{\text{end}}_i > 0\}$ with $T^{\text{end}}_i = \sum_{z \in \mathcal{Z}_7} t^{\text{end}}_{i,z}$, $\text{Low}_i = t^{\text{end}}_{i,\text{Z1}} + t^{\text{end}}_{i,\text{Z2}}$, and scale $\Gamma_{80/20} = \max(1.0, D^{\text{end}}_{\text{nom}})$, where $D^{\text{end}}_{\text{nom}}$ is the config's `nominal_weekly_duration` (the same key the meso goals use, so $640$ for a `MesoCycleTargetsAndConstraints`; the code default of $480.0$ applies only to a config that does not define it, e.g. a hybrid dict):
   $$G^{\text{80/20}} = \frac{w_{80/20,\text{low}}}{\Gamma_{80/20}} \, d^-_{80/20} + \frac{w_{\text{ZX}}}{\Gamma_{80/20}} \, d^+_{\text{ZX}}$$
   Defaults: $w_{80/20,\text{low}} = 80.0$, $w_{\text{ZX}} = 80.0$, $p^{\text{tgt}}_{\text{low}} = 0.80$:
   - **Low-intensity soft target** (one-sided, only shortfall penalized):
     $$\sum_{i \in I_{\text{end}}} \left(\text{Low}_i - p^{\text{tgt}}_{\text{low}} \, T^{\text{end}}_i\right) s_i - d^+_{80/20} + d^-_{80/20} = 0$$
   - **Zone X soft minimization** (one-sided, only excess penalized; omitted if $\sum_{i \in I_{\text{end}}} t^{\text{end}}_{i,\text{ZX}} = 0$):
     $$\sum_{i \in I_{\text{end}}} t^{\text{end}}_{i,\text{ZX}} \, s_i - d^+_{\text{ZX}} + d^-_{\text{ZX}} = 0$$

4. **Time-to-Exhaustion (TTE) Progression Soft Goal ($G^{\text{TTE}}$)** (active when carry-in is present, `tte_mode` $\neq$ `off`, and reference $> 0$):
   Let $T^{\text{thr}}_w = \sum_{i \in W} t^{\text{thr}}_i \, s_i$, with defaults $w_{\text{tte}} = 30.0$, growth $g = 0.05$, deload ratio $\gamma_{\text{deload}} = 0.60$:
   - **Build / Base / Overload (`progress`):** Penalizes only shortfall below $(1 + g)\, T^{\text{thr}}_{\text{ref}}$ (where $T^{\text{thr}}_{\text{ref}}$ is the last non-deload solved week):
     $$G^{\text{TTE}} = \frac{w_{\text{tte}}}{\max(T^{\text{thr}}_{\text{ref}}, 1.0)} \, d^-_{\text{tte}}, \qquad T^{\text{thr}}_w - d^+_{\text{tte}} + d^-_{\text{tte}} = (1 + g) \, T^{\text{thr}}_{\text{ref}}$$
   - **Recovery (`deload`):** Penalizes only overshoot above $\gamma_{\text{deload}}\, T^{\text{thr}}_{w-1}$:
     $$G^{\text{TTE}} = \frac{w_{\text{tte}}}{\max(T^{\text{thr}}_{w-1}, 1.0)} \, d^+_{\text{tte}}, \qquad T^{\text{thr}}_w - d^+_{\text{tte}} + d^-_{\text{tte}} = \gamma_{\text{deload}} \, T^{\text{thr}}_{w-1}$$

### 5.4 Tier-2 Objective: Hybrid Athlete (`hybrid`)
$$\min \; Z^{\text{hybrid}}_{\text{Tier-2}} = \sum_{i \in W} c^{\text{hybrid}}_i \, s_i + w_{\text{double}} \sum_{d \in D} \text{double}_d - w_{\text{rest}} \sum_{d \in D} \text{rest}_d - w_{\text{brick}} \sum_{d \in D} \text{brick}_d + G^{\text{hybrid}} + G^{\text{80/20}}$$
- **Per-workout cost:**
  $$c^{\text{hybrid}}_i = w_{\text{ans}} \, \text{ANS}_i - w_{\text{durab}} \, \text{Durab}_i + w_{\text{variety}} \, \nu_i$$
  Defaults: $w_{\text{ans}} = 0.20$, $w_{\text{durab}} = 0.35$, $w_{\text{variety}} = 4.0$, $w_{\text{double}} = 5.0$, $w_{\text{rest}} = 18.0$, $w_{\text{brick}} = 4.0$.
- **Asymmetric per-sport TSS & movement-pattern set goals ($G^{\text{hybrid}}$):**
  $$G^{\text{hybrid}} = \sum_{s \in \mathcal{S}} \frac{1}{\max(1, T^{\text{tss}}_s)} \left(w^+_{\text{tss}} d^+_{\text{tss},s} + w^-_{\text{tss}} d^-_{\text{tss},s}\right) + \sum_{\mu \in \mathcal{M}} \frac{1}{\max(1, T^{\text{sets}}_{\mu})} \left(w^+_{\text{sets}} d^+_{\text{sets},\mu} + w^-_{\text{sets}} d^-_{\text{sets},\mu}\right)$$
  Defaults: $w^-_{\text{tss}} = 150.0$, $w^+_{\text{tss}} = 100.0$, $w^-_{\text{sets}} = 150.0$, $w^+_{\text{sets}} = 100.0$; targets $T^{\text{tss}} = (\text{Swim } 100, \text{Bike } 260, \text{Run } 198, \text{Strength } 52)$ and $T^{\text{sets}}_\mu = 10$. The movement-pattern set target is a soft goal, not a hard minimum (see discrepancy TASK-092). The superseded `tiz_band` option is off in both presets.
  Goal rows:
  $$\sum_{i \in W_s} \text{TSS}_i \, s_i - d^+_{\text{tss},s} + d^-_{\text{tss},s} = T^{\text{tss}}_s \quad \forall s \in \mathcal{S}$$
  $$\sum_{i \in W : \text{sets}_{i,\mu} > 0} \text{sets}_{i,\mu} \, s_i - d^+_{\text{sets},\mu} + d^-_{\text{sets},\mu} = T^{\text{sets}}_{\mu} \quad \forall \mu \in \mathcal{M}$$

### 5.5 Tier-2 Objective: Legacy Day Scheduler (`legacy`)
Pure normalized deviation sum (weights $1.0$):
$$\min \; Z^{\text{legacy}}_{\text{Tier-2}} = \sum_{g \in \mathcal{G}_{\text{leg}}} \frac{1}{\Gamma_g} \left(d^+_g + d^-_g\right)$$
over weekly TSS (scale $T_{\text{TSS}}$), Bike/Run/(optional Swim) duration splits (scale $D_{\text{est}} = T_{\text{TSS}} \frac{\sum_i D_i}{\sum_i \text{TSS}_i}$), overall high-intensity share (scale $D_{\text{est}}$), Bike/Run high-intensity shares, and Bike/Run Z3, Z4, Z5 shares (scales $D_{\text{est}} r_{\text{Bike}}$ and $D_{\text{est}} r_{\text{Run}}$).

---

## 6. Complete Constraint Formulation

### 6.1 Calendar, Uniqueness, Gating, and Intra-Week Fixing (Tier 0)

1. **Weekly Selection Linking & Uniqueness:**
   Each candidate workout may be used at most once per week:
   $$\sum_{d \in D} x_{i,d} - s_i = 0 \qquad \forall i \in W$$

2. **Unary Time, Facility, and Weekday Caps:**
   For every $i \in W, d \in D$, if $\text{allowed}(i, d) = 0$ or ($d \in D_{\text{wd}}$ and weekday cap $D^{\max}_{\text{wd}}$ is set and $D_i > D^{\max}_{\text{wd}}$):
   $$x_{i,d} = 0$$
   (emitted as column-bound fixes, not rows, in `safety_constraints.py:add_tier0_safety`). If $\sum_{d \in D} \text{allowed}^{\text{eff}}(i, d) = 0$, then $s_i = 0$.
   Here $\text{allowed}(i, d) = 1$ requires:
   - $D_i \le \text{cap}_d$ (daily duration cap),
   - facility access for the workout's sport(s) (including `cardio_sport` on combos; Bike+Run for run bricks or Swim+Bike for swim bricks),
   - in `meso`: outdoor Bike ($i \in W_{\text{Bike}} \land \neg\text{is\_indoor\_bike}_i$) is forbidden on weekdays $d \in D_{\text{wd}}$,
   - in `hybrid`: pool workouts gated to `pool_open_days`; outdoor bike workouts gated to `outdoor_bike_days`.

3. **Intra-Week Fixed Days & Readiness Overrides** (when receding-horizon re-solve is active):
   - For any past day $d$ with fixed workout set $F_d \subseteq W$: $x_{i,d} = 1$ for $i \in F_d$ and $x_{i,d} = 0$ for $i \notin F_d$.
   - For any day $d$ flagged as `disallowed_hard` (e.g. morning Red Alert readiness): $x_{i,d} = 0$ for every hard-endurance workout and every workout whose `is_heavy_strength` attribute is set (`calendar.py:add_fixed_days`; note this reads the attribute, not the `heavy_dl`/`heavy_sq` flags that define $W_{\text{heavy\_str}}$).

4. **Daily Duration Ceilings:**
   $$\sum_{i \in W} D_i \, x_{i,d} \le \text{cap}_d \qquad \forall d \in D$$

### 6.2 Daily Session-Model Constraints (Tier 0)

- **Mesocycle (`partition_brick`):**
  - Sport occurrence linking ($\le 1$ standalone workout per sport per day):
    $$\sum_{i \in W_s} x_{i,d} - y_{s,d} = 0 \qquad \forall s \in \mathcal{S},\; d \in D$$
  - Daily session partition (at most $2$ sessions/day; a weekend brick may add a 3rd leg):
    $$\sum_{i \in W} x_{i,d} + \text{rest}_d - \text{double}_d - \mathbb{I}[d \in D_{\text{we}}]\,\text{brick}_d = 1 \qquad \forall d \in D$$
    $$\text{rest}_d + \text{double}_d \le 1 \qquad \forall d \in D$$
  - Exact Bike+Run brick indicator ($\text{brick}_d = y_{\text{Bike},d} \land y_{\text{Run},d}$):
    $$y_{\text{Bike},d} + y_{\text{Run},d} - \text{brick}_d \le 1, \qquad \text{brick}_d - y_{\text{Bike},d} \le 0, \qquad \text{brick}_d - y_{\text{Run},d} \le 0 \qquad \forall d \in D$$

- **Hybrid (`per_sport_cap`):**
  $$\sum_{i \in W} x_{i,d} \le 2, \qquad \sum_{i \in W} x_{i,d} - \text{double}_d \le 1, \qquad \sum_{i \in W} x_{i,d} + 2\,\text{rest}_d \le 2, \qquad \sum_{i \in W} x_{i,d} + \text{rest}_d \ge 1 \qquad \forall d \in D$$
  $$\sum_{i \in W_s} x_{i,d} - y_{s,d} = 0 \quad \forall s \in \mathcal{S},\; d \in D; \qquad \text{brick}_d - y_{\text{Bike},d} \le 0, \qquad \text{brick}_d - y_{\text{Run},d} \le 0 \quad \forall d \in D$$

- **Legacy (`single_per_day`):**
  $$\sum_{i \in W} x_{i,d} \le \mathbb{I}[\text{cap}_d > 0] \quad \forall d \in D; \qquad \sum_{i \in W, d \in D} x_{i,d} = N_{\text{wk}}$$

### 6.3 Tier-0 Orthopedic, Biomechanical, and Rolling Multi-Stress Guardrails

All rules below are hard constraints (`meso` and `hybrid`):

1. **Daily & Weekly Axial Spinal Load Ceilings:**
   $$\sum_{i \in W} X_i \, x_{i,d} \le X^{\max}_{\text{day}} \quad \forall d \in D; \qquad \sum_{i \in W} X_i \, s_i \le X^{\max}_{\text{wk}}$$
   (Charter ceilings: $X^{\max}_{\text{day}} = 120.0$, $X^{\max}_{\text{wk}} = 320.0$; athlete profile may tighten.)

2. **Daily & Weekly Neuromuscular Load Ceilings (with Readiness Scaling $\alpha_d$):**
   $$\sum_{i \in W} N_i \, x_{i,d} \le \alpha_d \, N^{\max}_{\text{day}} \quad \forall d \in D; \qquad \sum_{i \in W} N_i \, s_i \le N^{\max}_{\text{wk}}$$
   (Charter ceilings: $N^{\max}_{\text{day}} = 130.0$, $N^{\max}_{\text{wk}} = 360.0$; athlete profile may tighten.)

3. **Rolling 48-Hour Multi-Stress Ceilings:**
   Across every consecutive day pair $(d, d+1)$ for $d \in \{0, \dots, 5\}$:
   $$\sum_{i \in W} \text{TSS}_i \, (x_{i,d} + x_{i,d+1}) \le M^{\max}_{\text{48h,TSS}} \quad (\le 295.0)$$
   $$\sum_{i \in W} \text{ANS}_i \, (x_{i,d} + x_{i,d+1}) \le M^{\max}_{\text{48h,ANS}} \quad (\le 120.0)$$
   $$\sum_{i \in W} S^{\text{mech}}_i \, (x_{i,d} + x_{i,d+1}) \le M^{\max}_{\text{48h,mech}} \quad (\le 260.0)$$
   (Profile values may be tighter, never looser than charter ceilings.)

4. **Hard/Easy Adjacency:**
   With $W_{\text{hard}} = W_{\text{hard\_end}} \cup W_{\text{heavy\_str}}$, linking aggregated over daily caps:
   $$\sum_{i \in W_{\text{hard\_end}}} x_{i,d} \le \text{hard\_day}_d, \qquad \sum_{i \in W_{\text{heavy\_str}}} x_{i,d} \le \text{hard\_day}_d \qquad \forall d \in D$$
   $$\text{hard\_day}_d + \text{hard\_day}_{d+1} \le 1 \qquad \forall d \in \{0, \dots, 5\}$$

5. **Same-Day Biomechanical Antagonism & Strength Daily Cap:**
   For every $d \in D$:
   $$\sum_{i \in W_{\text{dl}} \cup W_{\text{heavy\_run}}} x_{i,d} \le 1 \qquad (\text{Deadlift vs. Heavy/Long Run})$$
   $$\sum_{i \in W_{\text{sq}} \cup W_{\text{ht\_bike}}} x_{i,d} \le 1 \qquad (\text{Squat vs. High-Torque Bike})$$
   $$\sum_{i \in W_{\text{sq}} \cup W_{\text{heavy\_run}}} x_{i,d} \le 1 \qquad (\text{Squat vs. Heavy/Long Run})$$
   $$\sum_{i \in W_{\text{press}} \cup W_{\text{css}}} x_{i,d} \le 1 \qquad (\text{Heavy Upper Press vs. CSS Swim})$$
   $$\sum_{i \in W_{\text{str}}} x_{i,d} \le 1 \qquad (\text{At most } 1 \text{ strength session per day})$$

6. **48-Hour Heavy-Run Spacing, Deadlift $\pm 24\text{h}$ Lockout, and Non-Consecutive Strength:**
   For every $d \in \{0, \dots, 5\}$:
   $$\sum_{i \in W_{\text{heavy\_run}}} (x_{i,d} + x_{i,d+1}) \le 1 \qquad (\ge 48\text{h between heavy/long runs})$$
   $$\sum_{i \in W_{\text{dl}}} x_{i,d} + \sum_{j \in W_{\text{heavy\_run}}} x_{j,d+1} \le 1, \qquad \sum_{i \in W_{\text{heavy\_run}}} x_{i,d} + \sum_{j \in W_{\text{dl}}} x_{j,d+1} \le 1 \qquad (\text{Deadlift-Run } \pm 24\text{h lockout})$$
   $$\sum_{i \in W_{\text{str}}} (x_{i,d} + x_{i,d+1}) \le 1 \qquad (\text{Non-consecutive strength days})$$

7. **Mesocycle Heavy-Strength / Heavy-Run Adjacency** (`meso` only):
   $$\sum_{i \in W_{\text{heavy\_str}} \cup W_{\text{heavy\_run}}} x_{i,d} \le 1 \qquad \forall d \in D$$
   $$\sum_{i \in W_{\text{heavy\_str}}} x_{i,d} + \sum_{j \in W_{\text{heavy\_run}}} x_{j,d+1} \le 1, \qquad \sum_{i \in W_{\text{heavy\_run}}} x_{i,d} + \sum_{j \in W_{\text{heavy\_str}}} x_{j,d+1} \le 1 \qquad \forall d \in \{0, \dots, 5\}$$

8. **Weekly Running Mechanical Strain Ceiling** (`meso` only):
   $$\sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, s_i \le S^{\text{run,wk}}_{\max} \qquad (\text{default } 350.0)$$

9. **Single-Run Volume Ceiling (Exact Balas-Lifted Linearization & Low-Run Minute Cap):**
   Let $W^*_{\text{run}} = \{i \in W_{\text{run}} : \exists d \in D,\, \text{allowed}(i, d) = 1\}$. When $W^*_{\text{run}} \neq \emptyset$:
   - **Run-count regime decomposition** ($n_{\text{upper}} = |W^*_{\text{run}}|$):
     $$z_1 + z_2 + z_3 + z_{\ge 4} \le 1$$
     $$\sum_{i \in W^*_{\text{run}}} s_i = z_1 + 2 z_2 + 3 z_3 + v, \qquad 4 z_{\ge 4} \le v \le n_{\text{upper}}\, z_{\ge 4}$$
   - **Total weekly run minutes:**
     $$r_{\text{tot}} = \sum_{i \in W^*_{\text{run}}} D^{\text{run}}_i \, s_i$$
   - **Conditioned share caps** for $n \in \{4, 3, 2\}$ (where $\rho_4 = 0.32$ by default (`max_single_run_vol_ratio` / `long_run_cap_ratio`, `ADR-003`), $\rho_3 = 0.40$, $\rho_2 = 0.60$ (`pigeonhole_run_share`, `ADR-013`), $\rho_1 = 1.00$):
     $$D^{\text{run}}_i \, s_i - \rho_n \, r_{\text{tot}} - \sum_{m \in \{1,2,3,4\} \setminus \{n\}} D^{\text{run}}_i \max\!\left(0,\, 1 - \frac{\rho_n}{\rho_m}\right) z_m \le 0 \qquad \forall i \in W^*_{\text{run}}$$
   - **Absolute long-run cap for $< 4$ runs** (when active with resolved cap $L$):
     Let $L_{\text{eff}} = \max(L, \min_{i \in W^*_{\text{run}}} D^{\text{run}}_i)$, where:
     $$L = \min\!\Big(\max(L_{\text{floor}},\, D^{\text{prev\_longest}} + \Delta L_{\text{step}}) \text{ [in-season]},\;\; \max(L_{\text{floor}},\, L_{\text{reentry\_max}}) \text{ [if re-entry or isolated]}\Big)$$
     The rule is off unless `long_run_step_min` or `reentry_long_run_max_min` is configured (library default: off; the athlete profile enables it with $L_{\text{floor}} = 30\text{ min}$, $\Delta L_{\text{step}} = 10\text{ min}$, and a re-entry ceiling of $45\text{ min}$ for `CURRENT_ATHLETE`; `ADR-022`). The progression cap needs a carry-in with load state; the re-entry cap also applies to an isolated week. Then for every $i \in W^*_{\text{run}}$ with $D^{\text{run}}_i > L_{\text{eff}}$:
     $$s_i - z_{\ge 4} \le 0$$

### 6.4 Session Structure, Canonical 80/20, and Strength Constraints

1. **At Most One Hard Endurance Session per Day** (Tier 0):
   $$\sum_{i \in W_{\text{hard\_end}}} x_{i,d} \le 1 \qquad \forall d \in D$$

2. **Key Sessions per Week** (upper bound Tier 0, lower bound Tier 1; default $[k^{\min}, k^{\max}] = [2, 3]$):
   $$\sum_{i \in W_{\text{key}}} s_i \le k^{\max}, \qquad \sum_{i \in W_{\text{key}}} s_i + \sigma_{\text{key}} \ge k^{\min}$$

3. **Hard-Days-Hard Heavy-Strength Stacking** (Tier 1):
   For every two-window day $d \in D$ ($\text{two\_windows}_d = \text{True}$) on which at least one $(i, j) \in W_{\text{heavy\_str}} \times W_{\text{hard\_end}}$ is mutually schedulable ($\text{allowed}(i,d) \land \text{allowed}(j,d) \land D_i + D_j \le \text{cap}_d$):
   $$\sum_{i \in W_{\text{heavy\_str}}} x_{i,d} - \sum_{j \in W_{\text{hard\_end}}} x_{j,d} - \sigma_{\text{hdh}, d} \le 0$$

4. **Two-Window Gating & Combo/Brick Exclusivity** (Tier 0):
   $$\text{double}_d \le 0 \quad \forall d \in D \text{ with } \text{two\_windows}_d = \text{False}$$
   $$\sum_{i \in W^+_s} x_{i,d} \le 1 \quad \forall s \in \{\text{Bike}, \text{Run}\},\; d \in D \quad (\text{when combos or run bricks exist})$$

5. **Canonical 80/20 Endurance Time-in-Zone Bounds** (Tier 0, strength excluded):
   Over $I_{\text{end}} = \{i \in W : T^{\text{end}}_i > 0\}$ with $\text{Low}_i = t^{\text{end}}_{i,\text{Z1}} + t^{\text{end}}_{i,\text{Z2}}$ and $\text{High}_i = t^{\text{end}}_{i,\text{Z3}} + t^{\text{end}}_{i,\text{ZY}} + t^{\text{end}}_{i,\text{Z4}} + t^{\text{end}}_{i,\text{Z5}}$:
   $$\sum_{i \in I_{\text{end}}} \left(\text{Low}_i - p^{\min}_{\text{low}} \, T^{\text{end}}_i\right) s_i \ge 0 \qquad (\text{default } p^{\min}_{\text{low}} = 0.78)$$
   $$\sum_{i \in I_{\text{end}}} \left(\text{High}_i - p^{\max}_{\text{high}} \, T^{\text{end}}_i\right) s_i \le 0 \qquad (\text{default } p^{\max}_{\text{high}} = 0.20)$$

6. **Strength Split Coherence, Movement Linking, and Barbell Share** (`hybrid` mode, Tier 0):
   - **Split coherence:**
     $$s_i - z_{\text{split}} \le 0 \quad \forall i \in W_{\text{UL}}; \qquad s_i + z_{\text{split}} \le 1 \quad \forall i \in W_{\text{HLM}}$$
   - **Movement-pattern daily linking** (for $\mu \in \mathcal{M}$, $I_\mu = \{i \in W : \text{sets}_{i,\mu} > 0\}$, $M_\mu = 1$ if $I_\mu$ spans $\le 1$ sport else $2$):
     $$\sum_{i \in I_\mu} x_{i,d} - M_\mu \, u_{\mu,d} \le 0 \qquad \forall d \in D$$
   - **Olympic barbell set share** (default $\beta_{\text{bb}} = 0.60$):
     $$\sum_{i \in W_{\text{str}}} \left(\text{BB}_i - \beta_{\text{bb}}(\text{BB}_i + \text{DB}_i)\right) s_i \ge 0$$

### 6.5 Tier-1 Frequency, Anchor, Stride, and Rest-Day Constraints

Upper bounds are Tier-0 hard; lower bounds carry named Tier-1 slacks:
- **Mandatory Anchors:**
  $$s_i + \sigma_{\text{anc}, i} \ge 1 \qquad \forall i \in W_{\text{anchor}}$$
- **Sport Frequency Bounds** ($s \in \mathcal{S}$, using $y_{s,d}$ plus extra combo/brick members, or $s_i$ directly):
  $$\sum_{d \in D} y_{s,d} + \sum_{i \in W^+_s \setminus W_s} s_i \le f^{\max}_s, \qquad \sum_{d \in D} y_{s,d} + \sum_{i \in W^+_s \setminus W_s} s_i + \sigma_{\text{freq}, s} \ge f^{\min}_s$$
- **Alactic Stride Sessions:**
  $$\sum_{i \in W_{\text{stride}}} s_i \le n^{\max}_{\text{stride}}, \qquad \sum_{i \in W_{\text{stride}}} s_i + \sigma_{\text{stride}} \ge n^{\min}_{\text{stride}}$$
- **Required Heavy Strength Sessions** (if $n^{\text{req}}_{\text{heavy}}$ is specified; $\sigma_{\text{heavy}} \le n^{\text{req}}_{\text{heavy}} - 1$ enforces hard floor $1$ when $n^{\text{req}}_{\text{heavy}} > 0$):
  $$\sum_{i \in W_{\text{heavy\_str}}} s_i \le n^{\text{req}}_{\text{heavy}}, \qquad \sum_{i \in W_{\text{heavy\_str}}} s_i + \sigma_{\text{heavy}} \ge n^{\text{req}}_{\text{heavy}}$$
- **Rest Days** (floor of $1$ via $\sigma_{\text{rest,lo}} \le \max(r^{\min} - 1, 0)$):
  $$\sum_{d \in D} \text{rest}_d + \sigma_{\text{rest,lo}} \ge r^{\min}, \qquad \sum_{d \in D} \text{rest}_d - \sigma_{\text{rest,hi}} \le r^{\max}$$

### 6.6 Cross-Week Carry-In & In-Model Load Dynamics (Closed-Loop Season)

These rows exist only when a `WeekCarryIn` with `is_active` is supplied (a season solve, `control/season.py`); the ACWR, ODI, CTL-ramp and run-minutes rows additionally need `carry_in.load`. An isolated single-week solve has none of them, so the ACWR/ODI invariants hold in-model only for season solves. When carry-in state from week $w-1$ is active, the previous Sunday ($d = -1$) state and end-of-week physiological EWMAs enter directly as constants of the MILP:

1. **Week-Boundary Continuity ($d = 0$, Monday):**
   - If day $-1$ had a hard session: $\sum_{i \in W_{\text{hard}}} x_{i,0} = 0$.
   - If day $-1$ had a heavy/long run: $\sum_{i \in W_{\text{heavy\_run}}} x_{i,0} = 0$ and $\sum_{i \in W_{\text{dl}}} x_{i,0} = 0$ (and $\sum_{i \in W_{\text{heavy\_str}}} x_{i,0} = 0$ in `meso`).
   - If day $-1$ had a deadlift (or heavy strength in `meso`): $\sum_{i \in W_{\text{heavy\_run}}} x_{i,0} = 0$.
   - If day $-1$ had any strength session: $\sum_{i \in W_{\text{str}}} x_{i,0} = 0$.
   - Rolling 48h window $(-1, 0)$ for each stress metric $v \in \{\text{TSS}, \text{ANS}, S^{\text{mech}}\}$ with previous Sunday value $v_{-1} > 0$:
     $$\sum_{i \in W} v_i \, x_{i,0} \le \max\!\left(0,\, M^{\max}_{\text{48h}, v} - v_{-1}\right)$$

2. **In-Model EWMA Running Mechanical ACWR** (every day $d \in D$, when $W_{\text{run}} \neq \emptyset$):
   With $\alpha_a = \frac{2}{7+1} = 0.25$, $\alpha_c = \frac{2}{28+1} = \frac{2}{29}$, and post-Sunday states $A_0, C_0$, the EWMA recursion unrolls linearly:
   $$A_d = (1 - \alpha_a)^{d+1} A_0 + \alpha_a \sum_{k=0}^{d} (1 - \alpha_a)^{d-k} \sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, x_{i,k}$$
   $$C_d = (1 - \alpha_c)^{d+1} C_0 + \alpha_c \sum_{k=0}^{d} (1 - \alpha_c)^{d-k} \sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, x_{i,k}$$
   Let $f_{d,k}(\rho) = \alpha_a(1 - \alpha_a)^{d-k} - \rho\,\alpha_c(1 - \alpha_c)^{d-k}$ and $\text{const}_d(\rho) = (1 - \alpha_a)^{d+1} A_0 - \rho(1 - \alpha_c)^{d+1} C_0$:
   - **Tier-0 ACWR Ceiling** ($\rho_{\max} = 1.20$ in re-entry, $1.25$ post-re-entry, capped at $1.15$ for Masters):
     $$\sum_{k=0}^{d} f_{d,k}(\rho_{\max}) \sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, x_{i,k} \le \max\!\left(\varepsilon_{\text{acwr}} - \text{const}_d(\rho_{\max}),\; 0\right)$$
     where $\varepsilon_{\text{acwr}} = \max(\alpha_a - \rho_{\max}\alpha_c,\, 0) \cdot \min S^{\text{mech}}$ (minimum over the positive-strain Run rows of the whole library, `control/carry.py:acwr_eps_floor`) guarantees admissibility of one minimal-run bump from a detrained baseline.
   - **Tier-1 ACWR Undertraining Floor** ($\rho_{\min} = 0.80$, waived to $0$ in deloads):
     $$\sum_{k=0}^{d} f_{d,k}(\rho_{\min}) \sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, x_{i,k} + M_d \, \sigma_{\text{acwr}} \ge -\text{const}_d(\rho_{\min})$$
     where $M_d = \max\big(0,\; -\text{const}_d(\rho_{\min}) - \sum_{\text{neg}} \text{coef}\big)$ is the tightest non-negative Big-M coefficient.

3. **In-Model Run-Strain Orthopedic Dissociation Index ($\text{ODI}^{\text{run}}$, Tier 0):**
   With $\alpha_f = 1 - e^{-1/35}$, $\alpha_s = 1 - e^{-1/\tau_s}$ ($\tau_s = 120\text{ d}$, or $210\text{ d}$ for Masters), carried-in EWMAs $F_0, S_0$ of daily run strain, and ceiling $\rho_{\text{odi}} = 1.35$ ($1.20$ for Masters):
   $$\sum_{k=0}^{d} \left[\alpha_f(1 - \alpha_f)^{d-k} - \rho_{\text{odi}}\,\alpha_s(1 - \alpha_s)^{d-k}\right] \sum_{i \in W_{\text{run}}} S^{\text{run}}_i \, x_{i,k} \le \max\!\left(\varepsilon_{\text{odi}} - \text{const}^{\text{odi}}_d,\; 0\right) \qquad \forall d \in D$$
   where $\text{const}^{\text{odi}}_d = (1 - \alpha_f)^{d+1} F_0 - \rho_{\text{odi}}(1 - \alpha_s)^{d+1} S_0$ and $\varepsilon_{\text{odi}} = \max(\alpha_f - \rho_{\text{odi}}\alpha_s,\, 0) \cdot \min S^{\text{mech}}$ (library-wide minimum run strain, `control/carry.py:odi_eps_floor`). A day's ODI row is skipped when it provably cannot bind: when spending the whole weekly run-strain cap at that day's largest coefficient still satisfies the right-hand side (`load_dynamics.py:_odi_rows`). There is no ODI floor.

4. **Weekly Banister CTL Ramp Ceiling (Tier 0):**
   With exact Banister decay $\beta = 1 - e^{-1/42}$ and start-of-week all-sport $\text{CTL}_0$:
   $$\sum_{d=0}^{6} \beta(1 - \beta)^{6-d} \sum_{i \in W} \text{TSS}_i \, x_{i,d} \le \Delta\text{CTL}_{\max} + \left(1 - (1 - \beta)^7\right) \text{CTL}_0$$
   (`max_weekly_ctl_ramp`, athlete-profile default $3.75$; Masters $\min(\cdot, 2.75)$, `control/carry.py`). The sum runs over every Bike, Run, Swim, Brick and Strength workout.

5. **Re-Entry Weekly Run-Minutes Guard (Tier 0):**
   Active while re-entry applies ($\text{run\_CTL} < 15$, `reentry_run_ctl_exit`, and the profile has `reentry_phase`), with $R_{\max} = \max(60,\, D^{\text{run}}_{w-1} + 15)$ (`reentry_run_minutes_floor`, `max_weekly_run_minutes_increase`):
   $$\sum_{i \in W_{\text{run}}} D^{\text{run}}_i \, s_i \le R_{\max}$$

### 6.7 Legacy Day-Scheduler Structural Constraints (`legacy` only)
- **No consecutive hard Bike/Run/Brick days:** $\sum_{i \in W_{\text{leg\_hard}}} (x_{i,d} + x_{i,d+1}) \le 1$ for $d \in \{0,\dots,5\}$.
- **No consecutive long runs:** $\sum_{i \in W_{\text{leg\_lr}}} (x_{i,d} + x_{i,d+1}) \le 1$ for $d \in \{0,\dots,5\}$.
- **Sport count bounds:** Integer bounds $[l_s, u_s]$ around $\text{round}(N_{\text{wk}} \cdot r^{\text{dur}}_s) \pm 1$ (Bike includes Brick).
- **Weekly TSS band:** $(1 - \tau_{\text{tss}}) T_{\text{TSS}} \le \sum_{i \in W} \text{TSS}_i \, s_i \le (1 + \tau_{\text{tss}}) T_{\text{TSS}}$.
- **Weekly high-intensity ceiling:** $\sum_{i \in W} \left((t^{(5)}_{i,3} + t^{(5)}_{i,4} + t^{(5)}_{i,5}) - p^{\max}_{\text{high}} D_i\right) s_i \le 0$.

---

## 7. Symmetry Breaking, Top-$K$ Cuts, and Post-Solve Ordering

### 7.1 Week-Reversal Symmetry Breaking
When the entire week is invariant under calendar reversal $d \mapsto 6 - d$ — specifically: no active carry-in, not `partition_brick` and not `legacy`, no weekday-only cap, no fixed/disallowed days, not `layout` cut mode, and palindromic daily caps, `two_windows`, `readiness_alpha`, and $\text{allowed}(i, d) = \text{allowed}(i, 6 - d)$ for all $i \in W, d \in \{0,1,2\}$ — one ordering cut eliminates mirrored duplicates without affecting optimality. Because the `meso` preset uses `partition_brick`, in practice this row can be emitted only for the `hybrid` preset (`symmetry.py:is_week_reversal_symmetric`):
$$\sum_{d \in D \setminus \{3\}} (d - 3) \sum_{i \in W} D_i \, x_{i,d} \le 0$$

### 7.2 Top-$K$ Plan Extraction Cuts
Given incumbent $r \in \{0, \dots, K-2\}$ with selected workout set $S^{(r)} = \{i \in W : s^{(r)}_i = 1\}$ and $(i,d)$ layout $P^{(r)} = \{(i,d) : x^{(r)}_{i,d} = 1\}$:
- **Selection cut (default, parameter $m \ge 1$, default $m = 1$):** Forces the next plan to drop at least $m$ chosen workouts so alternatives differ in session selection rather than day permutations:
  $$\sum_{i \in S^{(r)}} s_i \le |S^{(r)}| - m$$
- **Layout cut (optional, `cut_mode='layout'`; `cut_mode='none'` stops after one plan):** Excludes only the exact $(i, d)$ assignment:
  $$\sum_{(i,d) \in P^{(r)}} x_{i,d} \le |P^{(r)}| - 1$$
Top-$K$ extraction terminates early if the right-hand side becomes negative or the solver becomes infeasible.

### 7.3 Deterministic AM/PM Window Slotting (Post-Solve)
For each day $d$ hosting $\ge 2$ sessions:
1. If a Strength session shares the day with a **hard** endurance session, endurance is placed in **AM** and strength in **PM** ($\ge \Delta h_{\text{gap}}$, default $6.0\text{ h}$).
2. If a Strength session shares the day with an **easy** endurance session, strength is placed fresh in **AM** and easy endurance in **PM** ($\ge \Delta h_{\text{gap}}$).
3. Two endurance sessions are ordered hard-first, then $\text{Swim} \prec \text{Bike} \prec \text{Brick} \prec \text{Run}$.
4. In `meso` on weekends ($d \in D_{\text{we}}$) with $\text{brick}_d = 1$, Bike and Run share one back-to-back window (`WINDOW`, or one slot of `AM`/`PM` if paired with a third session).
5. A lift + easy cardio compound is always one window (lift first).

---

## 8. Outer Season Target-Conditioning Policies

When generating a multi-week closed-loop season, three outer policies adjust the week's MILP inputs prior to or via re-solving (without modifying any Tier-0 constraint):
1. **3-Week Rolling Progression Guard:** $T_{\text{TSS}}$ and $S^{\text{run,wk}}_{\max}$ are bounded above by $r_{\text{ramp}} \cdot \max_{w' \in \{w-3,w-2,w-1\}} \text{Solved\_TSS}_{w'}$ and $\max\!\left(150.0,\; r_{\text{ramp}} \cdot \max_{w' \in \{w-3,w-2,w-1\}} \text{Total\_Mech\_Strain}_{w'}\right)$, with $r_{\text{ramp}} = 1.25$ ($1.15$ Masters).
2. **Deload / Taper / Race Relief:** Sets $k^{\min} = 0$, halves $f^{\min}_s$ for $s \in \{\text{Swim}, \text{Bike}, \text{Run}\}$ ($\lceil f^{\min}_s / 2 \rceil$, floor $1$ if originally $>0$), halves $n^{\min}_{\text{stride}}$, raises $r^{\max} \ge 4$, converts anchors to optional candidates, and sets $\rho_{\min} = 0$.
3. **Build-Week Structural Overshoot Policies** (triggered when solved $\text{TSS} > 1.15 \, T_{\text{TSS}}$):
   - *Re-entry block:* Escalates structure-minimum relief across Level 1 (halved key, stride, Bike, and Run minimums; $r^{\max} \ge 4$) and Level 2 ($k^{\min} = n^{\min}_{\text{stride}} = 0$).
   - *Race block:* Probes the minimum feasible structural TSS floor by solving with $T_{\text{TSS}} = 1.0$, then re-solves with $T_{\text{TSS}} \leftarrow \max\!\big(T_{\text{TSS}},\, \text{round}(\text{TSS}_{\text{floor}})\big)$.
