"""Independent safety-invariant audit of finished plans (TASK-089, EXP-025).

Given a finished plan (a week schedule from ``solve_top_k_plans``, a season of ``WeekRecord`` from the closed-loop
runner, or the daily CSV the CLI writes) plus the inputs it was solved under, ``audit_*`` recomputes every checkable
GEMINI.md section 2/3 rule FROM THE PLAN ITSELF and returns structured ``Finding`` objects. It never reads solver
variables, ``SafetyLimits``, ``classify_workouts`` or any builder code: workout classes are re-derived here from the
documented definitions (``docs/domains/safety.md`` E), limits come from the charter constants (a looser configured
cap is itself reported), and the EWMA / CTL state is re-integrated day by day from the profile's start state.
Shared with the solver on purpose: only physiology constants (``triplan.physiology.state`` alphas,
``triplan.control.carry`` limit constants). Per-workout loads (TSS / strain / ANS / axial / neuro / zone minutes) are
the library's values, as the charter's rules are statements about them.

Severity of a finding:
  ``violation``  a hard rule is broken (or a Tier-1 relaxation happened without being reported, ADR-020).
  ``relaxed``    a Tier-1 minimum was relaxed AND reported in the plan's relaxations (allowed, listed for the record).
  ``policy_gap`` a charter rule the code documents as not enforced in this scope (TASK-092): never a solver bug.
  ``input``      the configured inputs are looser than the charter (the plan is still audited against the charter).
  ``info``       an allowance the documented formulation grants (e.g. the ACWR epsilon), recorded for transparency.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from triplan.control.carry import GLOBAL_ODI_MAX, MASTERS_ACWR_MAX, MASTERS_CTL_RAMP, MASTERS_ODI_MAX
from triplan.physiology.state import ALPHA_ACUTE, ALPHA_CHRONIC, ALPHA_CTL, ALPHA_ODI_FAST, alpha_odi_slow

TOL = 1e-6
OK_STATUSES = ("OPTIMAL", "TIME_LIMIT_FEASIBLE")
DAYS = range(7)
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# GEMINI.md section 2 charter numbers (the ceiling a configured value may tighten but never loosen).
CHARTER: Dict[str, float] = dict(
    single_run_share=0.32, tss48=295.0, ans48=120.0, strain48=260.0, axial_day=120.0, axial_week=320.0,
    neuro_day=130.0, neuro_week=360.0, low_min=0.78, high_max=0.20, min_gap_h=6.0, combo_max_min=20.0,
    acwr_reentry=1.20, acwr_post=1.25, acwr_floor=0.80, reentry_run_ctl=15.0, barbell_share=0.60,
    sets_per_pattern=10.0, long_run_floor=30.0, long_run_step=10.0, reentry_long_run=45.0,
)
RULE_TASK092 = ("barbell_share", "pattern_sets", "split_coherence")
# Rule ids the audit evaluates (for coverage reporting).
RULES_CHECKED = (
    "run_share", "run_share_pigeonhole", "long_run_abs", "deadlift_run_lockout", "heavy_run_gap", "antagonism",
    "heavy_strength_run_buffer", "48h_tss", "48h_ans", "48h_strain", "daily_axial", "weekly_axial", "daily_neuro",
    "weekly_neuro", "hard_hard", "one_hard_per_day", "strength_per_day", "strength_consecutive", "sessions_per_day",
    "windows_gating", "sport_per_day", "am_pm_gap", "combo_rule", "hard_days_hard", "daily_time_cap",
    "weekday_single_cap", "8020_low", "8020_high", "weekly_run_strain", "tier1_sport_freq", "tier1_anchor",
    "tier1_strides", "tier1_rest_days", "tier1_heavy_strength", "report_mismatch", "plan_honesty", "limit_loosened",
    "run_acwr", "run_acwr_floor", "run_odi", "ctl_ramp", "run_minutes_guard", "state_drift",
    "barbell_share", "pattern_sets", "split_coherence",
)


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    week: int
    message: str
    day: Optional[int] = None
    value: float = 0.0
    limit: float = 0.0
    ref: str = ""

    def __str__(self) -> str:
        where = f" {DAY_NAMES[self.day]}" if self.day is not None else ""
        return f"week {self.week}{where} [{self.rule}/{self.severity}] {self.message}"


@dataclass
class WeekPlan:
    """One finished week: the schedule plus everything the plan reported about itself."""
    week: int
    schedule: Dict[int, List[Any]]
    cfg: Any = None
    relaxations: Sequence[Dict[str, Any]] = ()
    am_pm: Optional[Dict[int, List[Dict[str, Any]]]] = None
    status: Optional[str] = "OPTIMAL"
    solved: bool = True
    plan: Optional[Dict[str, Any]] = None       # reported totals (total_tss, max_single_run_ratio, ...)
    library: Optional[Sequence[Any]] = None     # the week's candidate pool (anchors, stacking possibility)
    is_deload: bool = False
    carry_state: Optional[Dict[str, float]] = None   # the solver's week-start EWMA hand-off (state_drift cross-check)


def violations(findings: Iterable[Finding]) -> List[Finding]:
    return [f for f in findings if f.severity == "violation"]


def by_rule(findings: Iterable[Finding]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for f in findings:
        out[f.rule] = out.get(f.rule, 0) + 1
    return out


# ----------------------------------------------------------------------------- workout re-derivations
def _f(w: Any, attr: str) -> float:
    v = getattr(w, attr, 0.0)
    return float(v) if v is not None else 0.0


def _flag(w: Any, key: str) -> bool:
    return bool((getattr(w, "flags", None) or {}).get(key, 0))


def run_min(w: Any) -> float:
    s = getattr(w, "sport", "")
    if s == "Run":
        return _f(w, "duration")
    if getattr(w, "cardio_sport", "") == "Run":
        return _f(w, "cardio_minutes")
    if s == "Brick":
        return _f(w, "brick_run_minutes")
    return 0.0


def run_strain_of(w: Any) -> float:
    s = getattr(w, "sport", "")
    if s == "Run":
        return _f(w, "mechanical_strain")
    if getattr(w, "cardio_sport", "") == "Run":
        return _f(w, "cardio_mech_strain")
    if s == "Brick":
        return _f(w, "brick_run_strain")
    return 0.0


def is_heavy_strength(w: Any) -> bool:
    return getattr(w, "sport", "") == "Strength" and (
        bool(getattr(w, "is_heavy_strength", False)) or _flag(w, "heavy_dl") or _flag(w, "heavy_sq"))


def is_deadlift(w: Any) -> bool:
    if getattr(w, "sport", "") != "Strength":
        return False
    fl = getattr(w, "flags", None) or {}
    return _flag(w, "heavy_dl") or (bool(getattr(w, "is_heavy_strength", False)) and not any(k in fl for k in ("heavy_dl", "heavy_sq")))


def is_threshold_or_long_run(w: Any) -> bool:
    """Threshold/interval run, run >= 70 min, anchored long run (or the Bike->Run brick run leg meeting the same test)."""
    s = getattr(w, "sport", "")
    if s == "Run":
        return (bool(getattr(w, "is_heavy_run", False)) or _flag(w, "heavy_run") or _f(w, "duration") >= 70.0 - 1e-9
                or (_flag(w, "long_run") and bool(getattr(w, "is_anchor", False))))
    if s == "Brick":
        r = run_min(w)
        return (bool(getattr(w, "brick_run_hard", False)) or r >= 70.0 - 1e-9 or _flag(w, "heavy_run")
                or (_flag(w, "long_run") and bool(getattr(w, "is_anchor", False))))
    return False


def is_hard_day_session(w: Any) -> bool:
    return bool(getattr(w, "is_hard_endurance", False)) or is_heavy_strength(w)


def sport_slots(w: Any) -> Tuple[str, ...]:
    """Sports a workout puts on its day: itself, a combo's cardio part, both legs of a Bike->Run brick."""
    s = getattr(w, "sport", "")
    if s == "Brick":
        return ("Bike", "Run") if _f(w, "brick_run_minutes") > 0 else ("Bike",)
    cs = getattr(w, "cardio_sport", "")
    return (s, cs) if cs else (s,)


def zone7(w: Any) -> Tuple[float, ...]:
    """Endurance minutes (Z1, Z2, ZX, Z3, ZY, Z4, Z5) counting toward the weekly 80/20 split (strength excluded)."""
    s = getattr(w, "sport", "")
    if s in ("Swim", "Bike", "Run", "Brick"):
        z = tuple(getattr(w, "zone7", ()) or ())
        if len(z) == 7:
            return tuple(float(x) for x in z)  # pyright: ignore[reportGeneralTypeIssues]
        d = tuple(float(x) for x in (getattr(w, "zone_durations", ()) or (0, 0, 0, 0, 0)))
        d = d + (0.0,) * (5 - len(d))
        return (d[0], d[1], 0.0, d[2], 0.0, d[3], d[4])
    if getattr(w, "cardio_sport", ""):
        z1, z2 = getattr(w, "cardio_zone_durations", (0.0, 0.0))
        return (float(z1), float(z2), 0.0, 0.0, 0.0, 0.0, 0.0)
    return (0.0,) * 7


def _cget(cfg: Any, key: str, default: Any = None) -> Any:
    if cfg is None:
        return default
    v = cfg.get(key) if isinstance(cfg, dict) else getattr(cfg, key, None)
    return default if v is None else v


def _day(sched: Dict[int, List[Any]], d: int) -> List[Any]:
    return list(sched.get(d, []) or [])


def _sum(ws: Sequence[Any], attr: str) -> float:
    return float(sum(_f(w, attr) for w in ws))


# ----------------------------------------------------------------------------- week audit
def abs_long_run_cap(cfg: Any, prev_longest: Optional[float], reentry: bool) -> Optional[float]:
    """ADR-022: ``max(floor, prev longest + step)`` in a season, the re-entry ceiling ``max(floor, 45)`` while in re-entry
    (or for an isolated week with no carry-in); the tighter applies. ``None`` = rule off."""
    step = _cget(cfg, "long_run_step_min")
    floor = float(_cget(cfg, "long_run_floor_min", CHARTER["long_run_floor"]))
    ceil = _cget(cfg, "reentry_long_run_max_min")
    caps: List[float] = []
    if step is not None and prev_longest is not None:
        caps.append(max(floor, prev_longest + float(step)))
    if ceil is not None and (prev_longest is None or reentry):
        caps.append(max(floor, float(ceil)))
    return min(caps) if caps else None


def audit_week(schedule: Dict[int, List[Any]], cfg: Any = None, *, week: int = 1,
               prev_schedule: Optional[Dict[int, List[Any]]] = None, relaxations: Sequence[Dict[str, Any]] = (),
               am_pm: Optional[Dict[int, List[Dict[str, Any]]]] = None, status: Optional[str] = "OPTIMAL",
               solved: bool = True, plan: Optional[Dict[str, Any]] = None, library: Optional[Sequence[Any]] = None,
               prev_longest_run_min: Optional[float] = None, reentry: bool = False, scope: str = "meso") -> List[Finding]:
    """Audit one finished week against every per-week rule. ``scope`` is ``"meso"`` (the scheduler / season engine) or
    ``"hybrid"`` (where barbell share, pattern sets and split coherence are enforced, so they become violations)."""
    out: List[Finding] = []

    def add(rule: str, sev: str, msg: str, day: Optional[int] = None, val: float = 0.0, lim: float = 0.0, ref: str = ""):
        out.append(Finding(rule, sev, week, msg, day, val, lim, ref))

    sched = {d: _day(schedule, d) for d in DAYS}
    n_sessions = sum(len(v) for v in sched.values())
    if not solved or (status is not None and status not in OK_STATUSES):
        if n_sessions:
            add("plan_honesty", "violation", f"plan with status {status} / solved={solved} still carries {n_sessions} sessions")
        return out
    if n_sessions == 0:
        add("plan_honesty", "violation", "plan reported solved but holds no session")
        return out
    prev = {d: _day(prev_schedule, d) for d in DAYS} if prev_schedule is not None else None
    reported = {r.get("category", ""): int(r.get("amount", 0)) for r in relaxations}
    flat = [(d, w) for d in DAYS for w in sched[d]]

    # -------- limits: charter ceilings, tightened (never loosened) by the configured values
    def eff(cfg_key: str, charter_key: str) -> float:
        cap = CHARTER[charter_key]
        v = _cget(cfg, cfg_key)
        if v is not None and float(v) > cap + TOL:
            add("limit_loosened", "input", f"{cfg_key}={float(v):g} is looser than the charter {cap:g}; auditing against the charter",
                val=float(v), lim=cap)
        return min(cap, float(v)) if v is not None else cap

    tss48, ans48, strain48 = eff("max_48h_aerobic_tss", "tss48"), eff("max_48h_ans_cost", "ans48"), eff("max_48h_mech_strain", "strain48")
    ax_d, ax_w = eff("max_daily_axial_load", "axial_day"), eff("max_weekly_axial_load", "axial_week")
    nu_d, nu_w = eff("max_daily_neuro_load", "neuro_day"), eff("max_weekly_neuro_load", "neuro_week")
    share_cap = eff("max_single_run_vol_ratio", "single_run_share")
    alpha = list(_cget(cfg, "readiness_alpha", [1.0] * 7))

    # -------- rolling 48h TSS / ANS / strain (incl. Sunday -> Monday)
    for attr, cap, rule in (("aerobic_tss", tss48, "48h_tss"), ("ans_cost", ans48, "48h_ans"), ("mechanical_strain", strain48, "48h_strain")):
        loads = [_sum(sched[d], attr) for d in DAYS]
        pairs = [(loads[d] + loads[d + 1], d + 1) for d in range(6)]
        if prev is not None:
            pairs.append((_sum(prev[6], attr) + loads[0], 0))
        for val, d in pairs:
            if val > cap + TOL:
                add(rule, "violation", f"48h {attr} {val:.1f} > {cap:.1f}", d, val, cap)

    # -------- axial / neuromuscular
    for attr, dcap, wcap, tag in (("axial_load", ax_d, ax_w, "axial"), ("neuromuscular_load", nu_d, nu_w, "neuro")):
        loads = [_sum(sched[d], attr) for d in DAYS]
        for d, v in enumerate(loads):
            c = dcap * (float(alpha[d]) if tag == "neuro" else 1.0)
            if v > c + TOL:
                add(f"daily_{tag}", "violation", f"daily {tag} {v:.1f} > {c:.1f}", d, v, c)
        if sum(loads) > wcap + TOL:
            add(f"weekly_{tag}", "violation", f"weekly {tag} {sum(loads):.1f} > {wcap:.1f}", None, sum(loads), wcap)

    # -------- single run share / absolute long-run cap / weekly run strain
    runs = [(d, run_min(w)) for d, w in flat if run_min(w) > 0]
    if runs:
        total, longest = sum(m for _, m in runs), max(m for _, m in runs)
        n = len(runs)
        if n >= 4:
            if longest / total > share_cap + TOL:
                add("run_share", "violation", f"single run {longest / total:.3f} of weekly run time > {share_cap:.2f} ({n} runs)",
                    val=longest / total, lim=share_cap)
        else:
            pig = dict(_cget(cfg, "pigeonhole_run_share", {3: 0.40, 2: 0.60}))
            if n in pig and longest / total > float(pig[n]) + TOL:
                add("run_share_pigeonhole", "violation", f"single run {longest / total:.3f} > {pig[n]:.2f} pigeonhole cap ({n} runs)",
                    val=longest / total, lim=float(pig[n]))
            cap = abs_long_run_cap(cfg, prev_longest_run_min, reentry)
            if cap is not None:
                floor_pool = min(_f(w, "duration") for w in library if getattr(w, "sport", "") == "Run") if library and any(
                    getattr(w, "sport", "") == "Run" for w in library) else 0.0
                cap = max(cap, floor_pool)
                if longest > cap + TOL:
                    add("long_run_abs", "violation", f"longest run {longest:.0f} min > absolute cap {cap:.0f} min ({n} runs)",
                        val=longest, lim=cap, ref="ADR-022")
    wk_strain_cap = _cget(cfg, "max_weekly_run_mech_strain")
    if wk_strain_cap is not None:
        rs = sum(run_strain_of(w) for _, w in flat)
        if rs > float(wk_strain_cap) + TOL:
            add("weekly_run_strain", "violation" if scope == "meso" else "policy_gap", f"weekly run strain {rs:.1f} > {float(wk_strain_cap):.1f}", val=rs, lim=float(wk_strain_cap))

    # -------- per-day structure: sessions, windows, sport uniqueness, time caps
    two = list(_cget(cfg, "two_session_windows", [True] * 7))
    caps = list(_cget(cfg, "daily_time_caps", [])) or None
    wk_cap = _cget(cfg, "weekday_single_workout_cap")
    gap_cfg = float(_cget(cfg, "am_pm_min_gap_h", CHARTER["min_gap_h"]))
    if gap_cfg < CHARTER["min_gap_h"] - TOL:
        add("am_pm_gap", "violation", f"configured AM/PM gap {gap_cfg:g} h < {CHARTER['min_gap_h']:g} h", val=gap_cfg, lim=CHARTER["min_gap_h"])
    for d in DAYS:
        ws = sched[d]
        sports = [s for w in ws for s in sport_slots(w)]
        bike_run_pair = d >= 5 and sum(1 for w in ws if getattr(w, "sport", "") in ("Bike", "Run")) == 2 and \
            {w.sport for w in ws if getattr(w, "sport", "") in ("Bike", "Run")} == {"Bike", "Run"}
        windows = len(ws) - (1 if bike_run_pair else 0)
        if windows > 2:
            add("sessions_per_day", "violation", f"{windows} session windows ({len(ws)} workouts)", d, windows, 2)
        if windows >= 2 and d < len(two) and not two[d]:
            add("windows_gating", "violation", "two windows on a day configured single-window", d, windows, 1)
        dup = {s for s in sports if sports.count(s) > 1}
        if dup:
            add("sport_per_day", "violation", f"sport(s) {sorted(dup)} appear more than once", d)
        if caps is not None and d < len(caps):
            mins = _sum(ws, "duration")
            if mins > float(caps[d]) + TOL:
                add("daily_time_cap", "violation", f"{mins:.0f} min > day cap {float(caps[d]):.0f}", d, mins, float(caps[d]))
        if d < 5 and wk_cap is not None:
            for w in ws:
                if _f(w, "duration") > float(wk_cap) + TOL:
                    add("weekday_single_cap", "violation", f"{getattr(w, 'code', '?')} {w.duration:.0f} min > weekday cap {float(wk_cap):.0f}", d)
        if am_pm is not None and ws:
            slots = list(am_pm.get(d, []) or [])
            wins = {s.get("slot") for s in slots}
            if len(slots) != len(ws):
                add("am_pm_gap", "violation", f"am_pm lists {len(slots)} slots for {len(ws)} workouts", d)
            if "PM" in wins and ("AM" not in wins):
                add("am_pm_gap", "violation", "PM window without AM window", d)
            for s in slots:
                if s.get("slot") == "PM" and float(s.get("min_gap_h", 0.0)) < CHARTER["min_gap_h"] - TOL:
                    add("am_pm_gap", "violation", f"PM window gap {s.get('min_gap_h')} h < 6 h", d, float(s.get("min_gap_h", 0.0)), 6.0)
            if wins not in ({"WINDOW"}, {"AM"}, {"AM", "PM"}):   # a brick day shares one window across two workouts
                add("am_pm_gap", "violation", f"inconsistent AM/PM window labels {sorted(str(x) for x in wins)}", d)

    # -------- Tier-0 adjacency (same day, adjacent day, week boundary)
    # The charter locks DEADLIFTS against threshold/long runs. The scheduler (meso) engine additionally locks ANY heavy lift
    # (builders/orthopedic.py add_meso_adjacency); the hybrid preset does not, so there it is a documented difference.
    buf_sev = "violation" if scope == "meso" else "policy_gap"

    def day_has(d: int, pred) -> bool:
        if d == -1:
            return prev is not None and any(pred(w) for w in prev[6])
        return any(pred(w) for w in sched[d])

    for d in DAYS:
        if day_has(d, is_deadlift) and day_has(d, is_threshold_or_long_run):
            add("deadlift_run_lockout", "violation", "deadlift and threshold/long run on the same day", d)
        if day_has(d, lambda w: _flag(w, "heavy_sq")) and (day_has(d, lambda w: _flag(w, "hi_torque_bike")) or day_has(d, is_threshold_or_long_run)):
            add("antagonism", "violation", "squat on the same day as high-torque bike / threshold-long run", d)
        if day_has(d, lambda w: _flag(w, "heavy_press")) and day_has(d, lambda w: _flag(w, "swim_th")):
            add("antagonism", "violation", "heavy press on the same day as CSS threshold swim", d)
        if sum(1 for w in sched[d] if getattr(w, "sport", "") == "Strength") > 1:
            add("strength_per_day", "violation", "more than one strength session", d)
        if sum(1 for w in sched[d] if getattr(w, "is_hard_endurance", False)) > 1:
            add("one_hard_per_day", "violation", "more than one hard endurance session", d)
        if day_has(d, is_heavy_strength) and day_has(d, is_threshold_or_long_run):
            add("heavy_strength_run_buffer", buf_sev, "heavy strength and threshold/long run on the same day (scheduler rule)", d)
    for d in DAYS:
        a = d - 1
        if a < 0 and prev is None:
            continue
        if (day_has(a, is_deadlift) and day_has(d, is_threshold_or_long_run)) or (day_has(a, is_threshold_or_long_run) and day_has(d, is_deadlift)):
            add("deadlift_run_lockout", "violation", f"deadlift within 24h of a threshold/long run ({DAY_NAMES[a % 7]}->{DAY_NAMES[d]})", d)
        if day_has(a, is_threshold_or_long_run) and day_has(d, is_threshold_or_long_run):
            add("heavy_run_gap", "violation", f"threshold/long runs on consecutive days ({DAY_NAMES[a % 7]}->{DAY_NAMES[d]})", d)
        if (day_has(a, is_heavy_strength) and day_has(d, is_threshold_or_long_run)) or (day_has(a, is_threshold_or_long_run) and day_has(d, is_heavy_strength)):
            add("heavy_strength_run_buffer", buf_sev, f"heavy strength within 24h of a threshold/long run ({DAY_NAMES[a % 7]}->{DAY_NAMES[d]})", d)
        if day_has(a, is_hard_day_session) and day_has(d, is_hard_day_session):
            add("hard_hard", "violation", f"hard days back to back ({DAY_NAMES[a % 7]}->{DAY_NAMES[d]})", d)
        if day_has(a, lambda w: getattr(w, "sport", "") == "Strength") and day_has(d, lambda w: getattr(w, "sport", "") == "Strength"):
            add("strength_consecutive", "violation", f"strength on consecutive days ({DAY_NAMES[a % 7]}->{DAY_NAMES[d]})", d)

    # -------- lift + easy cardio combo rule and Hard-Days-Hard stacking
    for d, w in flat:
        cs = getattr(w, "cardio_sport", "")
        if not cs:
            continue
        cm = _f(w, "cardio_minutes")
        cmax = float(_cget(cfg, "combo_cardio_max_minutes", CHARTER["combo_max_min"]))
        zmin = sum(float(x) for x in getattr(w, "cardio_zone_durations", (0.0, 0.0)))
        if cm > min(cmax, CHARTER["combo_max_min"]) + TOL:
            add("combo_rule", "violation", f"{w.code}: cardio part {cm:.0f} min > 20 min", d, cm, CHARTER["combo_max_min"])
        if zmin < cm - 1e-3:
            add("combo_rule", "violation", f"{w.code}: cardio part not strictly Z1/Z2 ({zmin:.1f} of {cm:.1f} min)", d, zmin, cm)
        heavy_lower = is_heavy_strength(w) and (_flag(w, "heavy_dl") or _flag(w, "heavy_sq") or not any(k in (w.flags or {}) for k in ("heavy_dl", "heavy_sq")))
        if heavy_lower and cs != "Bike":
            add("combo_rule", "violation", f"{w.code}: {cs} after heavy lower-body lifting (only Bike allowed)", d)
    caps_l = caps or [1e9] * 7
    for d in DAYS:
        if not (d < len(two) and two[d]):
            continue
        heavy = [w for w in sched[d] if is_heavy_strength(w)]
        if heavy and not any(getattr(w, "is_hard_endurance", False) for w in sched[d]):
            possible = True
            if library is not None:
                hard_pool = [x for x in library if getattr(x, "is_hard_endurance", False) and getattr(x, "sport", "") != "Strength"]
                possible = any(_f(h, "duration") + _f(e, "duration") <= float(caps_l[d]) + TOL for h in heavy for e in hard_pool)
            if reported.get("unstack_heavy_strength", 0) > 0:
                add("hard_days_hard", "relaxed", "heavy strength not stacked on a hard endurance day (reported relaxation)", d)
            elif possible and library is not None:
                add("hard_days_hard", "violation", "heavy strength alone on a two-window day with no reported unstack relaxation", d)
            else:
                add("hard_days_hard", "info", "heavy strength alone on a two-window day (pool/stacking feasibility unknown)", d)

    # -------- canonical 80/20 (strength excluded)
    zs = [zone7(w) for _, w in flat]
    ztot = sum(sum(z) for z in zs)
    if ztot > 0:
        low = sum(z[0] + z[1] for z in zs) / ztot
        high = sum(z[3] + z[4] + z[5] + z[6] for z in zs) / ztot
        lo_min = min(CHARTER["low_min"], float(_cget(cfg, "intensity_low_min", CHARTER["low_min"])))
        lo_min = CHARTER["low_min"] if lo_min < CHARTER["low_min"] else lo_min
        hi_max = min(CHARTER["high_max"], float(_cget(cfg, "intensity_mod_high_max", CHARTER["high_max"])))
        if low < lo_min - TOL:
            add("8020_low", "violation", f"Z1+Z2 share {low:.3f} < {lo_min:.2f}", val=low, lim=lo_min)
        if high > hi_max + TOL:
            add("8020_high", "violation", f"Z3+ZY+Z4+Z5 share {high:.3f} > {hi_max:.2f}", val=high, lim=hi_max)

    # -------- Tier-1 minimums: a shortfall must appear in the reported relaxations (ADR-020)
    def tier1(rule: str, category: str, shortfall: int, msg: str, cap: Optional[int] = None):
        if shortfall <= 0:
            return
        got = reported.get(category, 0)
        if got >= shortfall and (cap is None or got <= cap):
            add(rule, "relaxed", f"{msg} (reported {got})")
        else:
            add(rule, "violation", f"{msg}: shortfall {shortfall} but relaxations report {got} for {category}")

    bounds = _cget(cfg, "sport_freq_bounds", {}) or {}
    counts = dict.fromkeys(("Swim", "Bike", "Run", "Strength"), 0)
    for _, w in flat:
        for s in set(sport_slots(w)):
            if s in counts:
                counts[s] += 1
    for sport, (fmin, fmax) in bounds.items():
        if counts.get(sport, 0) > fmax:
            add("tier1_sport_freq", "violation", f"{sport}: {counts[sport]} sessions > max {fmax}")
        tier1("tier1_sport_freq", f"reduce_frequency:{sport}", int(fmin) - counts.get(sport, 0), f"{sport}: {counts.get(sport, 0)} sessions < min {fmin}")
    if library is not None:
        placed = {getattr(w, "code", None) for _, w in flat}
        missing: Dict[str, int] = {}
        for a in library:
            if getattr(a, "is_anchor", False) and a.code not in placed:
                missing[a.sport] = missing.get(a.sport, 0) + 1
        for sp, n in missing.items():
            tier1("tier1_anchor", f"shorten_or_drop_anchor:{sp}", n, f"{n} {sp} anchor(s) not scheduled")
    strides = sum(1 for _, w in flat if getattr(w, "has_strides", False))
    smin, smax = int(_cget(cfg, "min_stride_sessions", 0) or 0), int(_cget(cfg, "max_stride_sessions", 7))
    if strides > smax:
        add("tier1_strides", "violation", f"{strides} stride sessions > max {smax}")
    tier1("tier1_strides", "drop_stride_count", smin - strides, f"{strides} stride sessions < min {smin}")
    rest_days = sum(1 for d in DAYS if not sched[d])
    rmin, rmax = int(_cget(cfg, "min_rest_days", 1)), int(_cget(cfg, "max_rest_days", 1))
    if rest_days < rmin:
        tier1("tier1_rest_days", "reduce_rest_days_to_min_1", rmin - rest_days, f"{rest_days} rest days < min {rmin}")
    if rest_days > rmax:
        tier1("tier1_rest_days", "extend_rest_days", rest_days - rmax, f"{rest_days} rest days > max {rmax}")
    req = _cget(cfg, "required_heavy_strength_sessions")
    if req is not None:
        nh = sum(1 for _, w in flat if is_heavy_strength(w))
        if nh > int(req):
            add("tier1_heavy_strength", "violation", f"{nh} heavy strength sessions > required {req}")
        tier1("tier1_heavy_strength", "reduce_heavy_strength_count_to_min_1", int(req) - nh, f"{nh} heavy strength sessions < required {req}")

    # -------- policy gaps (TASK-092): charter strength-structure rules the season engine documents as unenforced
    lifts = [w for _, w in flat if getattr(w, "sport", "") == "Strength"]
    sev = "violation" if scope == "hybrid" else "policy_gap"
    if lifts:
        bb, db = sum(_f(w, "bb_sets") for w in lifts), sum(_f(w, "db_sets") for w in lifts)
        if bb + db > 0 and bb / (bb + db) < CHARTER["barbell_share"] - TOL:
            add("barbell_share", sev, f"barbell set share {bb / (bb + db):.2f} < 0.60", val=bb / (bb + db), lim=0.6, ref="TASK-092")
        pats = {k: sum(float((getattr(w, "sets_by_muscle", None) or {}).get(k, 0)) for w in lifts)
                for k in ("Anterior_Chain", "Posterior_Chain", "Push", "Pull")}
        low_p = {k: v for k, v in pats.items() if v < CHARTER["sets_per_pattern"] - TOL}
        if low_p:
            add("pattern_sets", "policy_gap", f"pattern sets below 10: {low_p}", ref="TASK-092")   # a soft goal even in hybrid
        groups = {getattr(w, "split_group", "ANY") for w in lifts} - {"ANY"}
        if len(groups) > 1:
            add("split_coherence", sev, f"strength split mixes {sorted(groups)}", ref="TASK-092")

    # -------- the plan's own reported numbers must match what the schedule holds
    if plan:
        for key, attr in (("total_tss", "aerobic_tss"), ("total_mech_strain", "mechanical_strain"),
                          ("total_ans_cost", "ans_cost"), ("total_duration", "duration")):
            if key in plan:
                tot = sum(_f(w, attr) for _, w in flat)
                if abs(float(plan[key]) - tot) > 0.05 + 1e-3 * abs(tot):
                    add("report_mismatch", "violation", f"reported {key}={float(plan[key]):.2f} != schedule {tot:.2f}", val=float(plan[key]), lim=tot)
        if "max_single_run_ratio" in plan and runs:
            share = max(m for _, m in runs) / sum(m for _, m in runs)
            if abs(float(plan["max_single_run_ratio"]) - share) > 1e-3:
                add("report_mismatch", "violation", f"reported max_single_run_ratio={float(plan['max_single_run_ratio']):.3f} != {share:.3f}")
    return out


# ----------------------------------------------------------------------------- season audit
def audit_season(weeks: Sequence[WeekPlan], profile: Any, library: Optional[Sequence[Any]] = None, *,
                 prev_schedule: Optional[Dict[int, List[Any]]] = None, prev_longest_run_min: Optional[float] = None,
                 prev_run_minutes: float = 0.0) -> List[Finding]:
    """Per-week audit plus the cross-week rules, with the EWMA / CTL state re-integrated from ``profile``'s start state:
    running ACWR ceiling and floor, run-strain ODI, weekly CTL ramp, re-entry run-minutes guard, ADR-022 progression
    cap. ``library`` supplies the smallest run strain for the documented epsilon allowance."""
    out: List[Finding] = []
    st = profile.to_athlete_state()
    masters = bool(st.masters_mode)
    A, C = st.running_acute_mech, st.running_chronic_mech
    F, S = st.run_strain_fast, st.run_strain_slow
    ctl, run_ctl = st.total_ctl, st.run_ctl
    slow = alpha_odi_slow(masters)
    seed = float(getattr(profile, "starting_longest_run_min", 0.0) or 0.0)
    floor = float(getattr(profile, "long_run_floor_min", 0.0) or 0.0)
    prev_longest = (seed if seed > floor else 0.0) if prev_longest_run_min is None else float(prev_longest_run_min)
    prev_run_min = float(prev_run_minutes)
    prev: Optional[WeekPlan] = WeekPlan(week=0, schedule=prev_schedule) if prev_schedule is not None else None
    pool_runs = [float(w.mechanical_strain) for w in (library or []) if getattr(w, "sport", "") == "Run" and float(w.mechanical_strain) > 0]
    if not pool_runs:
        pool_runs = [run_strain_of(w) for wp in weeks for d in DAYS for w in _day(wp.schedule, d) if run_strain_of(w) > 0]
    min_run_strain = min(pool_runs) if pool_runs else 0.0
    exit_ctl = float(getattr(profile, "reentry_run_ctl_exit", CHARTER["reentry_run_ctl"]))
    rho_re, rho_post = float(getattr(profile, "max_running_acwr_reentry", CHARTER["acwr_reentry"])), float(getattr(profile, "max_running_acwr", CHARTER["acwr_post"]))
    ramp = getattr(profile, "max_weekly_ctl_ramp", None)
    if masters:
        ramp = MASTERS_CTL_RAMP if ramp is None else min(float(ramp), MASTERS_CTL_RAMP)
    odi_max = MASTERS_ODI_MAX if masters else GLOBAL_ODI_MAX

    for wp in weeks:
        ok = wp.solved and (wp.status is None or wp.status in OK_STATUSES) and any(wp.schedule.get(d) for d in DAYS)
        reentry = bool(getattr(profile, "reentry_phase", True)) and run_ctl < exit_ctl
        week_out = audit_week(wp.schedule, wp.cfg, week=wp.week,
                              prev_schedule=prev.schedule if (prev is not None and prev.solved) else None,
                              relaxations=wp.relaxations, am_pm=wp.am_pm, status=wp.status, solved=wp.solved, plan=wp.plan,
                              library=wp.library, prev_longest_run_min=prev_longest, reentry=reentry)
        out += week_out
        sched = {d: _day(wp.schedule, d) for d in DAYS}
        if not ok:
            # an unsolved week is reported as rest: the state still advances day by day with zero load (below)
            sched = {d: [] for d in DAYS}
        if wp.carry_state:
            mine = dict(run_acute=A, run_chronic=C, odi_fast=F, odi_slow=S, total_ctl=ctl, run_ctl=run_ctl)
            for k, v in mine.items():
                if k in wp.carry_state and abs(float(wp.carry_state[k]) - v) > 1e-3 * max(1.0, abs(v)):
                    out.append(Finding("state_drift", "violation", wp.week,
                                       f"solver hand-off {k}={float(wp.carry_state[k]):.4f} != re-integrated {v:.4f}", None, float(wp.carry_state[k]), v))
        rho = rho_re if reentry else rho_post
        if masters:
            rho = min(rho, MASTERS_ACWR_MAX)
        eps = max(ALPHA_ACUTE - rho * ALPHA_CHRONIC, 0.0) * min_run_strain
        odi_eps = max(ALPHA_ODI_FAST - odi_max * slow, 0.0) * min_run_strain
        reported = {r.get("category", "") for r in wp.relaxations}
        a, c = ALPHA_ACUTE, ALPHA_CHRONIC
        A0, C0, F0, S0 = A, C, F, S
        day_run = [sum(run_strain_of(w) for w in sched[d]) for d in DAYS]
        for d in DAYS:
            A, C = (1 - a) * A + a * day_run[d], (1 - c) * C + c * day_run[d]
            F, S = (1 - ALPHA_ODI_FAST) * F + ALPHA_ODI_FAST * day_run[d], (1 - slow) * S + slow * day_run[d]
            if ok:
                const = (1 - a) ** (d + 1) * A0 - rho * (1 - c) ** (d + 1) * C0
                allowed = max(eps, const)
                if A - rho * C > allowed + 1e-6:
                    out.append(Finding("run_acwr", "violation", wp.week, f"A-{rho:.2f}*C = {A - rho * C:.3f} > {allowed:.3f} (ACWR {A / max(C, 1e-9):.2f})", d, A - rho * C, allowed))
                elif A - rho * C > eps + 1e-6:
                    out.append(Finding("run_acwr", "info", wp.week, "start state already above the ceiling; week did not worsen it", d))
                if (not wp.is_deload and A < 0.80 * C - 1e-6 and C > 1e-6) and "relax_acwr_floor" not in reported and not skip_floor_for(wp):
                    out.append(Finding("run_acwr_floor", "violation", wp.week, f"ACWR {A / C:.2f} < 0.80 without a reported relax_acwr_floor", d, A / C, 0.8))
                const_o = (1 - ALPHA_ODI_FAST) ** (d + 1) * F0 - odi_max * (1 - slow) ** (d + 1) * S0
                if F - odi_max * S > max(odi_eps, const_o) + 1e-6:
                    out.append(Finding("run_odi", "violation", wp.week, f"F-{odi_max:.2f}*S = {F - odi_max * S:.3f} > {max(odi_eps, const_o):.3f} (ODI {F / max(S, 1e-9):.2f})", d, F - odi_max * S, max(odi_eps, const_o)))
        day_tss = [sum(_f(w, "aerobic_tss") for w in sched[d]) for d in DAYS]
        day_run_tss = [sum(_f(w, "aerobic_tss") for w in sched[d] if w.sport == "Run") +
                       sum(_f(w, "aerobic_tss") * min(1.0, run_min(w) / max(_f(w, "duration"), 1e-9)) for w in sched[d] if w.sport == "Brick" and run_min(w) > 0)
                       for d in DAYS]
        ctl0 = ctl
        for d in DAYS:
            ctl = (1 - ALPHA_CTL) * ctl + ALPHA_CTL * day_tss[d]
            run_ctl = (1 - ALPHA_CTL) * run_ctl + ALPHA_CTL * day_run_tss[d]
        if ok and ramp is not None and ctl - ctl0 > float(ramp) + 1e-6:
            out.append(Finding("ctl_ramp", "violation", wp.week, f"CTL ramp {ctl - ctl0:.2f} > {float(ramp):.2f}", None, ctl - ctl0, float(ramp)))
        rm = sum(run_min(w) for d in DAYS for w in sched[d])
        if ok and reentry:
            guard = max(float(getattr(profile, "reentry_run_minutes_floor", 60.0)), prev_run_min + float(getattr(profile, "max_weekly_run_minutes_increase", 15.0)))
            if rm > guard + 1e-6:
                out.append(Finding("run_minutes_guard", "violation", wp.week, f"run minutes {rm:.0f} > re-entry guard {guard:.0f}", None, rm, guard))
        longest = max((run_min(w) for d in DAYS for w in sched[d]), default=0.0)
        prev_longest = longest if longest > 0 else prev_longest
        prev_run_min = rm
        prev = wp
    return out


def skip_floor_for(wp: WeekPlan) -> bool:
    """The ACWR floor is waived in deload / taper / race weeks (ADR-023): no reported relaxation is required there."""
    return wp.is_deload


# ----------------------------------------------------------------------------- adapters
def weeks_from_records(records: Sequence[Any], plans: Optional[Sequence[Optional[Dict[str, Any]]]] = None) -> List[WeekPlan]:
    """``WeekRecord`` list (``generate_closed_loop_season_schedule(collect=...)``) -> ``WeekPlan`` list."""
    out = []
    for i, r in enumerate(records):
        role = getattr(r, "role", None)
        ls = getattr(getattr(r, "carry", None), "load", None)
        cs = {k: float(getattr(ls, k)) for k in ("run_acute", "run_chronic", "odi_fast", "odi_slow", "total_ctl", "run_ctl")} if ls is not None else None
        out.append(WeekPlan(week=r.week_num, schedule={d: list(r.schedule.get(d, [])) for d in DAYS}, cfg=r.cfg,
                            relaxations=list(r.relaxations), status=r.status, solved=bool(r.solved),
                            plan=(plans[i] if plans else None), is_deload=bool(getattr(role, "is_deload", False)), carry_state=cs))
    return out


def audit_plan(plan: Dict[str, Any], cfg: Any, *, library: Optional[Sequence[Any]] = None, scope: str = "meso",
               prev_schedule: Optional[Dict[int, List[Any]]] = None, week: int = 1) -> List[Finding]:
    """Audit one plan dictionary as returned by ``solve_top_k_plans`` (isolated week, no carry-in)."""
    return audit_week(plan["schedule"], cfg, week=week, prev_schedule=prev_schedule, relaxations=plan.get("relaxations", ()),
                      am_pm=plan.get("am_pm"), status=plan.get("status"), plan=plan, library=library, scope=scope)


def audit_daily_csv(df: Any, library: Sequence[Any], cfg: Any = None) -> List[Finding]:
    """Audit the CLI's daily season CSV (``training_plans/*.csv``): workouts are re-attached by ``Code`` from ``library``
    (flags, axial/neuro, zones are not in the CSV). Codes absent from the library (e.g. lift+cardio combos) are reported as
    ``info`` and skipped; relaxations are not in the CSV, so Tier-1 shortfalls cannot be matched and are not audited."""
    by_code = {w.code: w for w in library}
    out: List[Finding] = []
    for wk, g in df.groupby("Week"):
        sched: Dict[int, List[Any]] = {d: [] for d in DAYS}
        drift, unresolved = False, False
        for _, row in g.iterrows():
            if row["Sport"] == "REST":
                continue
            w = by_code.get(row["Code"])
            if w is None:
                out.append(Finding("csv_code", "info", int(wk), f"code {row['Code']} not in library"))
                unresolved = True
                continue
            for col, attr, tol in (("Duration", "duration", 0.5), ("TSS", "aerobic_tss", 1.0)):
                if col in row and abs(float(row[col]) - _f(w, attr)) > tol:
                    drift = True
            if "Intensity" in row:      # the plan's own hard/easy label: the engine reclassifies hard sessions per week (q_i)
                from dataclasses import replace
                hard = row["Intensity"] == "HARD" and getattr(w, "sport", "") != "Strength"
                if bool(getattr(w, "is_hard_endurance", False)) != hard:
                    w = replace(w, is_hard_endurance=hard)
            sched[DAY_NAMES.index(row["Day"])].append(w)
        if unresolved:
            continue                       # a week with sessions we cannot re-attach would be audited on partial data
        if drift:   # the library changed since the CSV was written: re-attached loads would not be the plan's loads
            out.append(Finding("csv_drift", "info", int(wk), "CSV Duration/TSS differ from the current library; week not audited"))
            continue
        if not any(sched.values()):
            continue                       # an all-rest week is a legitimate CSV week
        wk_out = audit_week(sched, cfg, week=int(wk))
        out += [f for f in wk_out if not f.rule.startswith("tier1_")]
    return out
