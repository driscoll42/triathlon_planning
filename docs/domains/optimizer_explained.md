# How the Optimizer Works: ELI5, ELI15 & Visual Guide

> **Companion Document:** This guide explains the weekly schedule optimizer in plain English and visuals, without code references. For the formal equations, exact matrix notation and the module (`file:function`) behind every constraint, see [optimizer_math.md](optimizer_math.md); that file is the authority when the two differ. Narrative and module map: [optimizer.md](optimizer.md). Audited against the code in TASK-088.

---

## Quick Navigation

- **[Part 1: ELI5 — The Coach's Lego Box](#part-1-eli5--the-coachs-lego-box)** *(2-minute intuition)*
- **[Part 2: ELI15 — How the Weekly Puzzle Solver Actually Works](#part-2-eli15--how-the-weekly-puzzle-solver-actually-works)** *(complete plain-English breakdown of every goal and constraint)*
- **[Part 3: Visual Slide Deck (Slides 1–10)](#part-3-visual-slide-deck-slides-110)** *(diagrams, priority charts, and conflict maps)*

---

# Part 1: ELI5 — The Coach's Lego Box

Imagine you have a giant toy box full of **workout cards**—some are swims, some are bike rides, some are runs, and some are weightlifting sessions. On your table is an empty **7-day calendar** (Monday through Sunday).

Every workout card can only be used **once** this week. Your job is to pick the best cards and snap them onto the days of the week.

To make sure you build an awesome, safe training week, the optimizer follows a strict **3-Step Priority Ladder**:

### 1. The Electric Fence (Tier 0 — Never Cross It)
Before you even think about picking cool workouts, there is an electric fence around the calendar. **You are never allowed to touch the fence**, no matter how badly you want extra points:
- You can't put a workout on a day if you don't have enough time or if the pool is closed.
- You can't do two super-hard days in a row.
- You can't do heavy deadlifts on the same day—or the day before or after—a hard or long run (protect your lower back!).
- You can't let one giant Sunday run be way bigger than the rest of your week's running.
- At least **78%** of your endurance minutes have to be easy, and at most **20%** can be hard.

### 2. The Must-Have Checklist (Tier 1 — Try to Check Every Box)
Next is a checklist of things a good week *should* have:
- Do your big weekend "anchor" workout (like your long ride or long run).
- Hit your minimum number of swims, bikes, runs, and strength days.
- Include quick alactic strides and required heavy lifts.
- Keep your rest days within bounds.

If the Electric Fence makes it impossible to check every single box, the solver doesn't crash—it **drops the least important box first** (for example, dropping strides before dropping a strength session) and writes you a note telling you exactly what it gave up and why.

### 3. The Scoreboard (Tier 2 — Make the Week as Good as Possible)
Once the fence is respected and the checklist is locked in, the solver tries to rack up the best score on the scoreboard:
- Hit your target weekly workload (**TSS**).
- Nail your **80% easy / 20% hard** balance and avoid "junk-mile" Zone X.
- Split time cleanly across Swim, Bike, Run, and Strength.
- Pick workouts that build **durability** (staying strong when tired) and avoid repeating the exact same key workout week after week.

### What About Plan B and Plan C? (Top-K Plans)
If you ask the solver for 3 different plans, it doesn't cheat by just swapping Tuesday and Wednesday and calling it a "new" plan. Instead, it takes a rule like *"You must drop at least 1 workout card you used in Plan A"* and solves the whole puzzle again, so Plan B and Plan C give you **genuinely different workouts**.

---

# Part 2: ELI15 — How the Weekly Puzzle Solver Actually Works

Under the hood, the optimizer is a **Mixed-Integer Linear Program (MILP)**. Unlike random trial-and-error, it uses exact math to guarantee that no better legal schedule exists within its optimality tolerance (default **1%**).

## 1. Three Operating Modes (Presets)
The same mathematical engine runs in three modes depending on what kind of plan is needed:
1. **Mesocycle Mode (Standard Triathlon Season):** Allows 0, 1, or 2 sessions per day (plus up to 3 legs on a weekend Bike+Run brick day). Optimizes overall weekly TSS, 5-zone balance, sport splits, Bike/Run TSS split, TTE progression, durability, and 80/20 intensity.
2. **Hybrid Athlete Mode (Triathlon + Strength Focus):** Caps every day at $\le 2$ sessions and $\le 1$ session per sport. Forces strength sessions into a consistent weekly split (**Upper/Lower** or **Full-Body HLM**), requires $\ge 60\%$ of strength sets on an Olympic barbell, and tracks targets per sport and per muscle pattern (Squat/Anterior, Hinge/Posterior, Push, Pull).
3. **Legacy Day Mode:** Simple 1-workout-per-day scheduler with an exact total workout count and pure normalized ratio goals.

---

## 2. Step Zero: Cleaning the Library Before Building the Math
Before creating a single decision variable, the solver cleans and trims the workout pool so it solves in fractions of a second without losing good options:

1. **Measuring Real "Quality" ($q_i$) & Dropping Grey-Zone Junk:**
   Instead of using crude Intensity Factor (which makes easy Zone 2 swims look "hard" because swim pace scales start near 80% CSS), the solver converts zone minutes into **Z4-equivalent quality minutes**:
   - Z1 & Z2 = `0` quality per min | ZX = `1/6` | Z3 = `1/3` | ZY = `2/3` | Z4 & Z5 = `1` (alactic strides $\le 20\text{ s}$ count `0`).
   - Long easy sessions get a tiny surge allowance ($2 + 1\text{ min/hr}$) so a few uphill surges don't mislabel an easy ride as hard.
   - Any endurance workout with **between 0 and 5 quality minutes** ($0 < q_i < 5$) is "grey zone"—too tiring to be truly easy, too mild to be a real breakthrough—so it is **dropped before solving** (anchors and tests are exempt).
   - Workouts with $q_i \ge 5$ become **hard endurance** sessions. A **key session** is any hard endurance session, anchor, or long session (Run $\ge 70\text{ min}$, Bike $\ge 120\text{ min}$).
2. **Dropping Impossible Workouts:** Any non-anchor, non-required-test workout that cannot fit on *any* single day (too long for daily/weekday time caps, pool closed all week, or higher than daily axial/neuro caps) is removed immediately.
3. **Thinning Look-Alike 80/20 Library Workouts:** Curated workouts, anchors, tests, and stride sessions are always kept. Near-duplicate 80/20 library workouts (within $\pm 2\text{ min}$ and $\pm 3\text{ TSS}$ of a curated workout) are dropped, and the rest are thinned to evenly spaced representatives (up to **6 easy, 4 tempo, 4 high-intensity** per sport, always preserving a low-strain ~60 min easy support run when long-course runs exist).
4. **Creating "Lift + Short Easy Cardio" Combos:** Strength sessions can spawn compound candidates by tacking on $\le 20\text{ min}$ of easy 50/50 Z1/Z2 Bike (or Bike/Run after non-heavy lifts). They count as **one session in one time window** while crediting the cardio piece to running/cycling volume and 80/20 math.
5. **Exact-Clone Dominance Pruning:** If multiple workouts are 100% identical in every load, zone, flag, and set count, only the best copies (lowest friction, least recently repeated, highest durability) are kept.

---

## 3. The Two-Phase Solve (Why Safety & Must-Haves Beat TSS)

The solver runs in **two back-to-back phases** so a soft scoreboard target (like hitting 500 TSS) can **never** bribe the solver into skipping a higher-priority commitment:

- **Phase A (Minimize Tier-1 Compromises):**
  Every Tier-1 minimum (anchors, sport frequencies, strides, heavy lifts, rest days, key sessions, stacking heavy lifts on hard days, ACWR floor) gets an integer slack variable. These slacks are weighted by powers of **8** ($8^0 = 1,\; 8^1 = 8,\; 8^2 = 64,\; 8^3 = 512, \dots$) in your relaxation priority order. Because no category has more than 7 units, a higher-priority rule is *mathematically guaranteed* to beat any combination of lower-priority ones.
- **Phase B (Lock Tier 1, Optimize Tier 2):**
  The solver locks every Tier-1 slack to the minimum found in Phase A (usually zero!), zeroes out their objective costs, and then minimizes the **Tier-2 Scoreboard** to within a 1% optimality gap.

---

## 4. What Is in the Objective Function? (The Tier-2 Scoreboard)

Every soft goal in Tier 2 is **dimensionless**: deviations are divided by a reference scale (like `target_weekly_tss` or `nominal_weekly_duration`), so a 10% miss on TSS is compared cleanly against a 10% miss on zone balance without mixing units like minutes and TSS points.

### A. Mesocycle Mode Scoreboard (Minimize Penalty)
| Goal / Term | Default Weight | What It Pushes the Solver To Do |
| :--- | :---: | :--- |
| **Weekly TSS Target** | `100.0` | Match the week's target TSS (penalizes both over- and under-shooting). |
| **80/20 Low-Intensity Floor** | `80.0` | Reach at least `80%` of endurance minutes in Z1+Z2 (one-sided: only shortfall hurts). |
| **Zone X Penalty** | `80.0` | Push "grey-zone" Zone X minutes as close to `0` as possible. |
| **5-Zone Balance** | `80.0` | Match target percentages across Z1–Z5 duration. |
| **Sport Duration Splits** | `50.0` | Match target % of total weekly minutes for Swim, Bike, Run, and Strength (splitting Brick time between Bike and Run). |
| **Bike / Run TSS Split** | `45.0` | Match target Bike vs. Run TSS ratio. |
| **TTE Progression / Deload** | `30.0` | When carry-in exists: in build weeks, push threshold minutes $\ge 1.05\times$ last non-deload week (shortfall penalized); in recovery weeks, keep $\le 0.60\times$ last week (overshoot penalized). |
| **Durability Bonus** | `-25.0` | Prefer workouts with higher durability scores (normalized to the best workout in the pool). |
| **Schedule Friction** | `5.0` | Prefer lower-friction workouts. |
| **Variety Penalty** | `4.0` | Discourage repeating non-anchor key workouts used in the last 3 weeks (recent weeks cost more: `3/3`, `2/3`, `1/3`; a season with less history uses a shorter window). |
| **Double-Day Aversion** | `0.5` | Gently prefer single-session days when two schedules tie on everything else. |

### B. Hybrid Athlete Mode Scoreboard (Minimize Penalty)
- **Per-Sport TSS & Muscle-Pattern Sets:** Undershooting targets costs `150.0` per fractional miss; overshooting costs `100.0` (so missing a target hurts 1.5$\times$ more than going slightly over).
- **80/20 Low-Intensity & Zone X:** Same `80.0` / `80.0` dimensionless goals as Mesocycle mode.
- **Session & Recovery Trade-offs:** Rewards rest days (`-18.0` each) and Bike+Run brick days (`-4.0` each); penalizes double days (`+5.0`), ANS cost (`+0.20` per unit), variety repeats (`+4.0`), and rewards durability (`-0.35` per point).

---

## 5. Every Constraint Explained (In Plain English)

### Group A: Calendar, Time & Session Structure
- **Use Each Workout At Most Once:** Every workout card can appear on at most one day per week.
- **Daily & Weekday Time Caps:** Total minutes on day $d$ cannot exceed that day's time cap; any single workout on Mon–Fri cannot exceed the weekday single-workout cap.
- **Facility & Modality Gating:** Swims only on pool-open days; outdoor rides only on weekends (or outdoor-bike days); combos require access for both the lift and the cardio sport; bricks require both legs' facilities.
- **Daily Session Caps:**
  - *Mesocycle:* $\le 1$ standalone workout per sport/day; normally $\le 2$ sessions/day (a weekend Bike+Run brick can share one window, allowing a 3rd session).
  - *Hybrid:* $\le 2$ sessions/day and $\le 1$ per sport/day.
  - *Two-Window Gating:* Double-session days are only allowed on days flagged as having two separate $\ge 6\text{h}$ windows.
- **Combo & Brick Exclusivity:** You can't pair a standalone Run with a lift+easy-Run combo or a Bike+Run brick on the same day (same for Bike).
- **Intra-Week Re-Solve Locks:** When re-optimizing mid-week, past days are locked to what actually happened, and today can block all hard/heavy workouts if morning readiness is Red Alert.

### Group B: The Orthopedic & Fatigue Safety Fence (Tier 0 — Unbreakable)
1. **Axial Spinal Load Caps:** $\le 120$ per day and $\le 320$ per week (or tighter profile limits).
2. **Neuromuscular Load Caps:** $\le 130 \times \alpha_d$ per day (scaled down by morning readiness $\alpha_d$) and $\le 360$ per week.
3. **Rolling 48-Hour Multi-Stress Caps:** Across *every* consecutive 2-day pair—Mon+Tue, Tue+Wed, ..., Sat+Sun, **plus Sun(last week)+Mon(this week)**:
   - Aerobic TSS $\le 295.0$
   - Mechanical Strain $\le 260.0$
   - ANS Cost $\le 120.0$ (profiles may tighten further, e.g., $55.0$)
4. **Hard/Easy Principle:** At most **1** hard endurance session per day, and **never** two hard days back-to-back (where "hard" means hard endurance OR heavy strength).
5. **Biomechanical Antagonism Matrix (Same-Day Bans):**
   - Heavy Deadlift vs. Heavy/Long Run: **Banned same day AND $\pm 24\text{h}$ (adjacent days)** to prevent lumbar shear overload. *(Deadlifts pair cleanly with Swimming!)*
   - Heavy Squat vs. High-Torque Bike: **Banned same day.**
   - Heavy Squat vs. Heavy/Long Run: **Banned same day.**
   - Heavy Upper Press vs. CSS Threshold Swim: **Banned same day** (shoulder impingement defense).
   - **Strength Limits:** Max 1 strength session/day, and never on consecutive days. *(In Mesocycle mode, any heavy strength session also has a $\pm 24\text{h}$ buffer from heavy/long runs and shares no day with one.)*
6. **48-Hour Heavy-Run Spacing:** Heavy runs (runs flagged heavy/threshold/interval, runs flagged as long runs that are $\ge 70\text{ min}$ or are the run anchor, or brick run legs that are hard, flagged heavy, or $\ge 70\text{ min}$) can never occur on consecutive days.
7. **Weekly Running Mechanical Strain Cap:** Total running mechanical strain (including combo/brick run legs) $\le 350.0$ (or tighter profile cap).
8. **Single-Run Volume Ceiling (Preventing Bone Stress):**
   - With **$\ge 4$ runs/week**, no single run (or brick run leg) can exceed **32%** of total weekly running minutes.
   - With **2 or 3 runs/week**, explicit **60% / 40%** share caps apply. When the athlete profile enables it (the reference athlete does), an **absolute minute cap** also applies to every week with fewer than 4 runs ($\max(30,\; \text{previous week's longest} + 10)$, and $45\text{ min}$ during re-entry) so a week can't sneak in an oversized long run just by running fewer times.

### Group C: Canonical 80/20 & Strength Architecture (Tier 0)
- **80/20 Intensity Partition:** Counting only endurance minutes (plain strength excluded; combo cardio pieces included):
  - $\text{Z1} + \text{Z2} \ge 78\%$ of endurance minutes.
  - $\text{Z3} + \text{ZY} + \text{Z4} + \text{Z5} \le 20\%$ of endurance minutes.
- **Hybrid Split Coherence & Equipment Partitioning (Hybrid mode only; the Mesocycle mode used for season generation does not apply them):**
  - A single binary switch picks either **Upper/Lower** OR **Full-Body HLM** for the entire week (never a mismatch).
  - At least **60%** of weekly strength sets must be Olympic barbell lifts (keeping $\le 75\text{ lb}$ dumbbells for assistance/hypertrophy).

### Group D: Cross-Week Memory & Physiological Dynamics (Closed-Loop Season)
When solving week-by-week in a season, Sunday's state carries into Monday's MILP as exact constants. These rows exist only in season solves; a single isolated week has none of them:
- **Sunday $\to$ Monday Continuity:** Hard days, heavy/long runs, deadlifts, strength sessions, and Sunday's TSS/ANS/Strain loads all constrain Monday (`48h` caps and `24h` lockouts wrap seamlessly across week boundaries).
- **In-Model Running ACWR (7-day vs. 28-day Strain EWMA):** Every single day $d \in \{0..6\}$ enforces $\text{Acute}_d / \text{Chronic}_d \le \rho_{\max}$ (**1.20** in re-entry, **1.25** after, **1.15** for Masters), with a tiny startup allowance $\varepsilon$ so a detrained athlete can always fit at least one minimal run, and a **Tier-1** soft floor at **0.80** (automatically waived in deload weeks).
- **In-Model Run-Strain ODI (35-day vs. 120-day / 210-day Strain EWMA):** Every day enforces $\text{Fast}_d / \text{Slow}_d \le 1.35$ (**1.20** for Masters) on the *same* daily run strain, keeping cardiovascular volume from outrunning tendon/bone adaptation.
- **Weekly Banister CTL Ramp:** End-of-week all-sport CTL cannot jump by more than **3.75** points (**2.75** for Masters).
- **Re-Entry Run-Minutes Guard:** While run CTL is below the re-entry exit threshold, weekly run minutes cannot exceed $\max(60,\; \text{last week's run minutes} + 15)$.

### Group E: Tier-1 Checklist Slacks & Post-Solve Ordering
- **Tier-1 Minimums (with hard upper bounds):** Anchors, sport minimum frequencies, stride sessions, heavy strength sessions (hard floor of 1 if required $> 0$), rest days (hard floor of 1), key sessions (default 2–3/week), and Hard-Days-Hard stacking (heavy lifts go on hard endurance days when two windows exist).
- **Week-Reversal Symmetry Breaking:** When an isolated week (no carry-in) is completely symmetric Monday$\leftrightarrow$Sunday, one ordering cut removes mirror-image duplicates without losing any optimum. In practice only Hybrid mode qualifies; the Mesocycle weekend-brick model is never symmetric.
- **Deterministic AM/PM Ordering:**
  - *Hard endurance + Strength* $\to$ Hard endurance in **AM**, Strength in **PM** ($\ge 6\text{h}$ gap).
  - *Easy endurance + Strength* $\to$ Strength fresh in **AM**, Easy endurance in **PM** ($\ge 6\text{h}$ gap).
  - *Two endurance sessions* $\to$ Harder session first, then $\text{Swim} \prec \text{Bike} \prec \text{Brick} \prec \text{Run}$.

---

# Part 3: Visual Slide Deck (Slides 1–10)

---

## Slide 1: The Big Picture — From Toy Box to Schedule

```mermaid
flowchart LR
    A["Raw Workout Library"] --> B["1. Clean & Thin Pool\n(Drop grey-zone & impossible)"]
    B --> C["2. Phase A Solve\n(Check Tier-1 Must-Haves)"]
    C --> D["3. Phase B Solve\n(Maximize Tier-2 Scoreboard)"]
    D --> E["4. Add No-Good Cut\n(Hide >= 1 used workout)"]
    E -->|"Repeat for Plan B, C"| C
    D --> F["5. AM / PM Slotting\n(>= 6h AMPK/mTOR gap)"]
```

---

## Slide 2: Pre-Solve Cleaning — Why Grey-Zone Workouts Get Tossed

```mermaid
flowchart TD
    W["Endurance Workout Candidate"] --> Q["Compute Z4-Equivalent Quality Minutes q_i"]
    Q --> N{"q_i <= Surge Allowance?\n(2 + 1 min/hr)"}
    N -->|"Yes"| E["Easy Volume (q_i = 0)\nKEEP"]
    N -->|"No"| H{"q_i >= 5.0?"}
    H -->|"Yes"| K["Hard / Quality Session\nKEEP"]
    H -->|"No (0 < q_i < 5)"| A{"Anchor or Test?"}
    A -->|"Yes"| K2["Protected\nKEEP"]
    A -->|"No"| G["Grey Zone\nDROP BEFORE SOLVING"]
```

---

## Slide 3: The 3-Tier Priority Pyramid

```mermaid
flowchart TD
    T0["TIER 0: THE ELECTRIC FENCE (Unbreakable)\nTime caps, 48h TSS/Strain/ANS, Deadlift lockout,\n32% single-run cap, 80/20 bounds, ACWR & ODI"]
    T1["TIER 1: THE CHECKLIST (Phase A Lexicographic)\nBase-8 priority slacks, cheapest to give up first:\nextra rest, unstacked lifts, fewer key sessions, strides, Swim, Run, Bike, rest floor, heavy lifts, Strength\nOnly relaxed if Tier 0 makes all boxes impossible"]
    T2["TIER 2: THE SCOREBOARD (Phase B Normalized Goals)\nMatch TSS, 80/20 target, Zone splits, Sport splits,\nTTE progression, Durability, Variety, Low Friction"]
    T0 --> T1 --> T2
```

---

## Slide 4: How Phase A and Phase B Work Together

```mermaid
sequenceDiagram
    participant S as MILP Model
    participant A as Phase A (Checklist)
    participant B as Phase B (Scoreboard)
    S->>A: Strip soft goal rows, weight Tier-1 slacks by 8^rank
    A->>A: Find minimum possible Tier-1 compromises
    A->>B: Lock every Tier-1 slack to its Phase-A value
    B->>B: Zero Tier-1 costs, optimize dimensionless Tier-2 goals (1% gap)
    B-->>S: Optimal Weekly Schedule
```

---

## Slide 5: What the Scoreboard Cares About Most (Mesocycle Weights)

```mermaid
xychart-beta
    title "Mesocycle Tier-2 Objective Weights (Dimensionless Scale)"
    x-axis ["TSS", "80/20 Low", "Zone X", "5-Zone", "Sport Dur", "Bike/Run TSS", "TTE", "Durability", "Friction", "Variety", "Double"]
    y-axis "Priority Weight" 0 --> 110
    bar [100, 80, 80, 80, 50, 45, 30, 25, 5, 4, 0.5]
```

> **Why weights are comparable:** Every goal deviation is divided by a scale (like target TSS or nominal weekly minutes). A 10% miss on TSS adds `100 × 0.10 = 10` penalty points, while a 10% miss on Sport Duration Split adds `50 × 0.10 = 5` penalty points.

---

## Slide 6: The Canonical 80/20 Rule (Endurance Time-in-Zone)

```mermaid
flowchart LR
    END["Weekly Endurance Minutes\n(Plain Strength Excluded;\nCombo Easy Cardio Included)"] --> LOW["Z1 + Z2 Easy Aerobic\nHard Floor >= 78%\nSoft Target >= 80%"]
    END --> ZX["Zone X Grey Drift\nPenalized toward 0%"]
    END --> HI["Z3 + ZY + Z4 + Z5 Quality\nHard Ceiling <= 20%"]
```

---

## Slide 7: The Orthopedic Safety Fence — What Cannot Touch What

```mermaid
flowchart LR
    DL["Heavy Deadlift"] ---|"Banned Same Day & +/-24h"| HLR["Heavy / Long Run (>=70m)"]
    SQ["Heavy Squat"] ---|"Banned Same Day"| HLR
    SQ ---|"Banned Same Day"| HTB["High-Torque Bike"]
    HP["Heavy Upper Press"] ---|"Banned Same Day"| CSS["CSS Threshold Swim"]
    HLR ---|"Banned Back-to-Back (>=48h gap)"| HLR
    STR["Any Strength"] ---|"Banned Back-to-Back"| STR
    HD["Any Hard Day"] ---|"Banned Back-to-Back"| HD
```

---

## Slide 8: The 32% Single-Run Ceiling & Low-Run Protection

```mermaid
flowchart TD
    N["How Many Runs This Week?"] -->|"4 or more runs"| R4["32% Ratio Rule\nLongest run <= 32% of weekly run minutes"]
    N -->|"3 runs"| R3["Pigeonhole 40% Cap + Absolute Minute Cap"]
    N -->|"2 runs"| R2["Pigeonhole 60% Cap + Absolute Minute Cap"]
    N -->|"1 run"| R1["Absolute Minute Cap Only"]
    R3 & R2 & R1 --> ABS["Absolute Cap = min(\nmax(30, prev longest + 10),\n45 min if in Re-Entry )"]
```

---

## Slide 9: Cross-Week Memory — How Sunday Talks to Monday & Tendons

```mermaid
flowchart LR
    SUN["Week k: Sunday State"] -->|"Rolling 48h & +/-24h"| MON["Week k+1: Monday"]
    SUN -->|"7d vs 28d Strain EWMA"| ACWR["In-Model ACWR\n<= 1.20 Re-Entry / 1.25 Build / 1.15 Masters"]
    SUN -->|"35d vs 120d Strain EWMA"| ODI["In-Model Run ODI\n<= 1.35 (1.20 Masters)"]
    SUN -->|"42d Banister CTL"| CTL["Weekly CTL Ramp\n<= 3.75 pts (2.75 Masters)"]
    SUN -->|"Key Codes (Last 3 Wks)"| VAR["Variety Penalty\nAvoids repeating same key session"]
```

---

## Slide 10: Top-K Alternatives & AM/PM Daily Ordering

```mermaid
flowchart TD
    P1["Plan A Selected\nChosen Set S = w1, w2, w3, w4, w5"] -->|"Add Selection Cut:\nsum s_i <= |S| - 1"| P2["Plan B Must Drop >= 1 Workout from A\n(Cannot just shuffle days!)"]
    P2 --> SL{"2 Sessions on Same Day?"}
    SL -->|"Hard Endurance + Lift"| AM1["AM: Hard Endurance\nPM: Strength (>= 6h gap)"]
    SL -->|"Easy Endurance + Lift"| AM2["AM: Strength (Fresh)\nPM: Easy Endurance (>= 6h gap)"]
    SL -->|"Weekend Bike + Run Brick"| BRK["Shared Back-to-Back Brick Window"]
```
