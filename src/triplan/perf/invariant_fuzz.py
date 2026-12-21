"""Property-based fuzzing of the solver against the independent invariant audit (TASK-089, EXP-025).

A *spec* is a plain JSON-able dict (profile overrides, phase, perturbation, carry-in state, budgets). ``week_specs()`` /
``season_specs()`` are Hypothesis strategies over physiologically plausible specs (ranges follow ``AthleteProfile``
validation, ``perf/stress.py`` and ``scripts/stress_test_season_perturbations.py``); ``run_week`` / ``run_season`` solve a
spec through the REAL public entry points (``TriathlonMILPScheduler.solve_top_k_plans`` / ``generate_closed_loop_season_schedule``)
and audit every returned plan with ``triplan.perf.invariant_audit``. An empty plan list is an honest outcome (``no_plan``) provided
the solver explains it; it is never audited as a plan. ``campaign`` drives Hypothesis programmatically for large seeded runs
(``scripts/fuzz_invariants.py``). Hypothesis is imported lazily: the solver package never depends on it.
"""

from __future__ import annotations

import contextlib
import copy
import io
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

from triplan.perf import invariant_audit as ia

DISTANCES = ("sprint", "olympic", "70.3", "ironman")
PHASES = ("base", "build", "overload", "recovery", "taper", "race")
PERTURBATIONS = (None, None, None, "sickness", "pool_closure", "travel")
_LIB: Dict[str, Any] = {}


def library() -> list:
    if "default" not in _LIB:
        from triplan.library.candidates import build_default_candidate_library
        _LIB["default"] = build_default_candidate_library()
    return _LIB["default"]


def hybrid_library() -> list:
    if "hybrid" not in _LIB:
        from triplan.library.candidates import build_hybrid_candidate_library
        _LIB["hybrid"] = build_hybrid_candidate_library()
    return _LIB["hybrid"]


# ----------------------------------------------------------------------------- specs -> objects
def profile_from_spec(spec: Dict[str, Any]) -> Any:
    from triplan.physiology.athlete_profile import AthleteProfile
    kw = copy.deepcopy(spec)
    if "sport_freq_bounds" in kw:
        kw["sport_freq_bounds"] = {k: tuple(v) for k, v in kw["sport_freq_bounds"].items()}
    if "key_sessions_per_week" in kw:
        kw["key_sessions_per_week"] = tuple(kw["key_sessions_per_week"])
    return AthleteProfile(**kw)


def _apply_perturbation(cfg: Any, kind: Optional[str]) -> Optional[str]:
    """Same disruptions as ``control.season`` (sickness / pool closure / travel), applied to a single-week config."""
    if kind == "sickness":
        cfg.target_weekly_tss = round(cfg.target_weekly_tss * 0.65, 0)
        cfg.required_heavy_strength_sessions = 0
    elif kind == "pool_closure":
        cfg.facility_access["Swim"] = [False] * 7
        cfg.sport_freq_bounds["Swim"] = (0, 0)
    elif kind == "travel":
        cfg.daily_time_caps = [60.0] * 7
    return kind


def _state_from_spec(profile: Any, carry: Dict[str, Any]) -> Any:
    st = profile.to_athlete_state()
    st.running_acute_mech, st.running_chronic_mech = float(carry["acute"]), float(carry["chronic"])
    st.run_strain_fast, st.run_strain_slow = float(carry["fast"]), float(carry["slow"])
    st.total_ctl, st.run_ctl = float(carry["ctl"]), min(float(carry["run_ctl"]), float(carry["ctl"]))
    return st


def _by_code(lib: list, codes: List[str]) -> list:
    idx = {w.code: w for w in lib}
    return [idx[c] for c in codes if c in idx]


# ----------------------------------------------------------------------------- one week
def run_week(spec: Dict[str, Any], time_limit: float = 2.0, k: int = 2) -> Dict[str, Any]:
    """Solve one week (optionally with a carry-in) and audit every returned plan."""
    from triplan.control.carry import load_state_for_week
    from triplan.model.phase import Phase
    from triplan.solver.engine.carry_in import DayLoad, WeekCarryIn
    from triplan.solver.scheduler import TriathlonMILPScheduler

    t0 = time.time()
    lib = library()
    profile = profile_from_spec(spec["profile"])
    cfg = profile.to_mesocycle_config(Phase.parse(spec["phase"]), spec["tss"])
    cfg.target_weekly_tss = float(spec["tss"])
    pert = _apply_perturbation(cfg, spec.get("pert"))
    if spec.get("alpha"):
        cfg.readiness_alpha = [float(a) for a in spec["alpha"]]      # Tier-1 morning readiness scalar scales the daily neuro cap
    carry_spec = spec.get("carry")
    carry, state, sunday = None, None, None
    if carry_spec:
        state = _state_from_spec(profile, carry_spec)
        sunday, saturday = _by_code(lib, carry_spec["sunday"]), _by_code(lib, carry_spec["saturday"])
        carry = WeekCarryIn(prev_longest_run_min=float(carry_spec["prev_longest"]),
                            day_m1=DayLoad.from_workouts(sunday), day_m2=DayLoad.from_workouts(saturday),
                            load=load_state_from(state, profile, carry_spec, lib, load_state_for_week),
                            prev_run_minutes=float(carry_spec["prev_run_min"]))
    fixed, no_hard = None, None
    replan = spec.get("replan")
    if replan:      # mid-week re-plan (TASK-025): days before ``today`` are executed (fixed), then a disruption hits the rest
        first = TriathlonMILPScheduler(lib, copy.deepcopy(cfg), carry_in=carry)
        with contextlib.redirect_stdout(io.StringIO()):
            base = first.solve_top_k_plans(k_plans=1, time_limit=time_limit)
        if base:
            today = int(replan["today"])
            fixed = {d: list(base[0]["schedule"][d]) for d in range(today)}
            no_hard = [today] if replan.get("no_hard_today") else None
            pert = _apply_perturbation(cfg, replan.get("pert")) or pert
    sched = TriathlonMILPScheduler(lib, copy.deepcopy(cfg), carry_in=carry, fixed_days=fixed, disallowed_hard_days=no_hard)
    with contextlib.redirect_stdout(io.StringIO()):
        plans = sched.solve_top_k_plans(k_plans=k, time_limit=time_limit)
    out = _result("week", spec, t0)
    out["perturbation"] = pert
    if not plans:
        out["outcome"] = "no_plan"
        out["status"] = sched.last_status
        out["diagnostics"] = list(sched.last_diagnostics)
        if not sched.last_diagnostics and sched.last_status not in ("INFEASIBLE",):
            out["findings"].append(_dict(ia.Finding("plan_honesty", "violation", 1, f"no plan and no explanation (status {sched.last_status})")))
        return out
    out["outcome"] = "plans"
    out["status"] = [p["status"] for p in plans]
    for p in plans:
        if carry_spec:
            wp = ia.WeekPlan(week=1, schedule=p["schedule"], cfg=cfg, relaxations=p.get("relaxations", ()), am_pm=p.get("am_pm"),
                             status=p["status"], plan=p, library=lib)
            shim = SimpleNamespace(**{n: getattr(profile, n) for n in dir(profile) if not n.startswith("_") and n != "to_athlete_state"
                                      and not callable(getattr(profile, n, None))}, to_athlete_state=lambda s=state: copy.deepcopy(s))
            found = ia.audit_season([wp], shim, lib, prev_schedule={6: sunday or []}, prev_longest_run_min=float(carry_spec["prev_longest"]),
                                    prev_run_minutes=float(carry_spec["prev_run_min"]))
        else:
            found = ia.audit_plan(p, cfg, library=lib)
        out["findings"] += [_dict(f) for f in found]
        out["relaxations"] += [r["category"] for r in p.get("relaxations", [])]
    return out


def load_state_from(state: Any, profile: Any, carry_spec: Dict[str, Any], lib: list, fn: Callable) -> Any:
    return fn(state, profile, float(carry_spec["prev_run_min"]), lib)


def run_hybrid(spec: Dict[str, Any], time_limit: float = 2.0, k: int = 2) -> Dict[str, Any]:
    """One week through ``HybridAthleteMILPOptimizer`` (the preset that DOES enforce barbell share, pattern sets, split coherence)."""
    from triplan.model.phase import Phase
    from triplan.solver.hybrid import HybridAthleteMILPOptimizer

    t0 = time.time()
    lib = hybrid_library()
    profile = profile_from_spec(spec["profile"])
    cfg = profile.to_mesocycle_config(Phase.parse(spec["phase"]), spec["tss"])
    cfg.required_heavy_strength_sessions = None      # the hybrid preset has no heavy-strength count rule ...
    cfg.sport_freq_bounds = {k: tuple(v) for k, v in profile.sport_freq_bounds.items()}   # hybrid ignores the phase overrides
    cfg.min_stride_sessions = 0                      # ... and its config dict carries no stride bounds
    opt = HybridAthleteMILPOptimizer(lib, profile.to_hybrid_config())
    with contextlib.redirect_stdout(io.StringIO()):
        plans = opt.solve_top_k_plans(k_solutions=k, time_limit=time_limit)
    out = _result("hybrid", spec, t0)
    if not plans:
        out["outcome"], out["status"], out["diagnostics"] = "no_plan", opt.last_status, list(opt.last_diagnostics)
        return out
    out["outcome"], out["status"] = "plans", [p["status"] for p in plans]
    for p in plans:
        out["findings"] += [_dict(f) for f in ia.audit_plan(p, cfg, scope="hybrid", library=lib)]
        out["relaxations"] += [r["category"] for r in p.get("relaxations", [])]
    return out


# ----------------------------------------------------------------------------- one season
def run_season(spec: Dict[str, Any], time_limit: float = 2.0) -> Dict[str, Any]:
    """A multi-week closed-loop (MPC) season through the real runner, audited week by week with carried state."""
    from triplan.control.season import generate_closed_loop_season_schedule

    t0 = time.time()
    lib = library()
    if "profile_name" in spec:      # the EXP-007 matrix profiles (CURRENT_ATHLETE / unconstrained reference), full-length season
        from triplan.perf import season_validation as sv
        profile = sv.build_profile(spec["profile_name"], spec["distance"])
    else:
        profile = profile_from_spec(spec["profile"])
    records: list = []
    pert = {int(k): v for k, v in (spec.get("perturbations") or {}).items()}
    with contextlib.redirect_stdout(io.StringIO()):
        daily, summary = generate_closed_loop_season_schedule(
            profile=profile, distance=spec["distance"], library=lib, time_limit_per_week=time_limit,
            weeks_to_race=spec.get("weeks"), reentry_weeks=spec.get("reentry_weeks"), perturbations=pert or None, collect=records)
    out = _result("season", spec, t0)
    out["outcome"] = "season"
    out["weeks"] = len(records)
    out["unsolved_weeks"] = [r.week_num for r in records if not r.solved]
    out["status"] = [r.status for r in records]
    for r in records:
        if not r.solved and not r.diagnostics:
            out["findings"].append(_dict(ia.Finding("plan_honesty", "violation", r.week_num, f"unsolved week without diagnostics ({r.status})")))
        out["relaxations"] += [x["category"] for x in r.relaxations]
    found = ia.audit_season(ia.weeks_from_records(records), profile, lib)
    out["findings"] += [_dict(f) for f in found]
    if len(daily):      # the CSV-shaped output the CLI writes must audit clean too (weeks it cannot re-attach are skipped)
        for f in ia.audit_daily_csv(daily, lib):
            d = _dict(f)
            d["rule"] = "csv:" + d["rule"]
            out["findings"].append(d)
    return out


def _dict(f: ia.Finding) -> Dict[str, Any]:
    return dict(rule=f.rule, severity=f.severity, week=f.week, day=f.day, message=f.message, value=f.value, limit=f.limit)


def _result(kind: str, spec: Dict[str, Any], t0: float) -> Dict[str, Any]:
    out = dict(kind=kind, spec=spec, findings=[], relaxations=[], wall_s=0.0)
    out["_t0"] = t0
    return out


def finish(out: Dict[str, Any]) -> Dict[str, Any]:
    out["wall_s"] = round(time.time() - out.pop("_t0", time.time()), 2)
    out["violations"] = [f for f in out["findings"] if f["severity"] == "violation"]
    return out


def run_case(spec: Dict[str, Any], time_limit: float = 2.0, k: int = 2) -> Dict[str, Any]:
    """Run one spec; a solver exception is itself recorded (``crash``), never swallowed."""
    t0 = time.time()
    try:
        out = {"week": lambda: run_week(spec, time_limit, k), "hybrid": lambda: run_hybrid(spec, time_limit, k),
               "season": lambda: run_season(spec, time_limit), "matrix": lambda: run_season(spec, time_limit)}[spec["kind"]]()
    except Exception as exc:
        out = _result(spec["kind"], spec, t0)
        if isinstance(exc, ValueError) and "not found in solver candidate pool" in str(exc):
            out["outcome"], out["status"], out["diagnostics"] = "no_plan", "INPUT_REJECTED", [str(exc)]   # fixed day not in the pool
        else:
            out["outcome"] = "crash"
            out["error"] = f"{type(exc).__name__}: {exc}"
            out["findings"].append(_dict(ia.Finding("crash", "violation", 0, out["error"])))
    return finish(out)


# ----------------------------------------------------------------------------- strategies
def _profile_overrides(draw, st) -> Dict[str, Any]:
    """Physiologically plausible AthleteProfile overrides; always valid by construction (ranges follow validation_errors)."""
    wk_caps = [draw(st.sampled_from([45, 60, 60, 75, 90, 120])) for _ in range(5)]
    we_caps = [draw(st.sampled_from([90, 120, 180, 240, 300])) for _ in range(2)]
    caps = [float(c) for c in wk_caps + we_caps]
    wk_single = float(draw(st.sampled_from([60, 90, 120])))
    swim_days = draw(st.sampled_from([[False] * 7, [False] * 5 + [True] * 2, [True, False, True, False, True, False, False], [True] * 7]))
    lift_days = draw(st.sampled_from([[True] * 7, [True] * 5 + [False] * 2]))
    freq = {"Swim": (0, 0) if not any(swim_days) else None, "Bike": None, "Run": None, "Strength": None}
    for sport, hi_cap in (("Swim", 3), ("Bike", 5), ("Run", 6), ("Strength", 3)):
        if freq[sport] is None:
            lo = draw(st.integers(0 if sport != "Bike" else 1, 3 if sport != "Run" else 4))
            hi = draw(st.integers(lo, min(hi_cap, lo + 2)))
            freq[sport] = (lo, hi)
    rmin = draw(st.integers(1, 2))
    acute = draw(st.floats(2.0, 60.0))
    chronic = draw(st.floats(3.0, 60.0))
    ctl = draw(st.floats(5.0, 90.0))
    kw: Dict[str, Any] = dict(
        age=draw(st.integers(24, 62)),
        daily_time_caps=caps, weekday_single_workout_cap=wk_single,
        two_session_windows=[draw(st.booleans()) for _ in range(7)],
        facility_access={"Swim": swim_days, "Bike": [True] * 7, "Run": [True] * 7, "Strength": lift_days},
        max_48h_ans_cost=float(draw(st.sampled_from([55.0, 80.0, 100.0, 120.0, 120.0]))),
        max_48h_aerobic_tss=float(draw(st.sampled_from([200.0, 250.0, 295.0, 295.0]))),
        max_48h_mech_strain=float(draw(st.sampled_from([160.0, 200.0, 260.0, 260.0]))),
        max_weekly_run_mech_strain=float(draw(st.sampled_from([120.0, 180.0, 250.0, 350.0, 350.0]))),
        max_daily_axial_load=float(draw(st.sampled_from([65.0, 90.0, 120.0, 120.0]))),
        max_weekly_axial_load=float(draw(st.sampled_from([160.0, 240.0, 320.0, 320.0]))),
        max_daily_neuro_load=float(draw(st.sampled_from([75.0, 100.0, 130.0, 130.0]))),
        sport_freq_bounds={k: list(v) for k, v in freq.items()},
        min_rest_days=rmin, max_rest_days=draw(st.integers(rmin, 3)),
        starting_ctl=ctl, starting_atl=draw(st.floats(2.0, 90.0)),
        starting_run_ctl=draw(st.floats(0.0, 45.0)), starting_run_atl=draw(st.floats(0.0, 45.0)),
        initial_running_acute_mech=acute, initial_running_chronic_mech=chronic,
        initial_run_strain_fast=draw(st.floats(2.0, 60.0)), initial_run_strain_slow=draw(st.floats(3.0, 60.0)),
        reentry_phase=draw(st.booleans()), reentry_heavy_strength_sessions=draw(st.integers(0, 2)),
        starting_longest_run_min=float(draw(st.sampled_from([0.0, 30.0, 45.0, 60.0, 90.0]))),
        reentry_long_run_max_min=draw(st.sampled_from([None, 45.0])),
        base_weekly_tss=float(draw(st.sampled_from([120.0, 200.0, 300.0, 400.0, 480.0]))),
        max_weekly_ctl_ramp=float(draw(st.sampled_from([3.75, 5.0, 8.0]))),
        recovery_week_strength_sessions=draw(st.integers(0, 2)),
        target_race_distance=draw(st.sampled_from(list(DISTANCES))),
        pool_open_days=[], outdoor_bike_days=[],
        orthopedic_status=draw(st.sampled_from(["HEALTHY", "HEALTHY", "ACHILLES_REHAB", "RESTRICTED_RUN"])),
    )
    if not any(swim_days):
        kw["target_sport_splits"] = {"Swim": 0.0, "Bike": 0.40, "Run": 0.25, "Strength": 0.35}
    else:
        kw["target_sport_splits"] = {"Swim": 0.15, "Bike": 0.40, "Run": 0.30, "Strength": 0.15}
    return kw


def week_specs(kind: str = "week"):
    """Hypothesis strategy: one week (isolated or with a carry-in state) under a random profile / phase / disruption."""
    from hypothesis import strategies as st

    @st.composite
    def _spec(draw):
        lib = library()
        prof = _profile_overrides(draw, st)
        codes = [w.code for w in lib if w.sport in ("Bike", "Run", "Swim", "Strength")]
        carry = None
        if kind == "week" and draw(st.booleans()):
            carry = dict(acute=draw(st.floats(0.5, 70.0)), chronic=draw(st.floats(1.0, 70.0)), fast=draw(st.floats(1.0, 70.0)),
                         slow=draw(st.floats(1.0, 70.0)), ctl=draw(st.floats(5.0, 100.0)), run_ctl=draw(st.floats(0.0, 45.0)),
                         sunday=draw(st.lists(st.sampled_from(codes), max_size=2, unique=True)),
                         saturday=draw(st.lists(st.sampled_from(codes), max_size=2, unique=True)),
                         prev_longest=float(draw(st.sampled_from([0.0, 30.0, 45.0, 60.0, 90.0]))),
                         prev_run_min=float(draw(st.sampled_from([0.0, 30.0, 60.0, 120.0, 200.0]))))
        if carry:
            _assume_valid_prior_weekend(prof, carry, lib)
        return dict(kind=kind, profile=prof, phase=draw(st.sampled_from(list(PHASES))),
                    tss=float(draw(st.sampled_from([100.0, 180.0, 260.0, 340.0, 420.0, 540.0, 700.0]))),
                    pert=draw(st.sampled_from(list(PERTURBATIONS))) if kind == "week" else None, carry=carry,
                    alpha=([draw(st.sampled_from([0.7, 0.85, 1.0])) for _ in range(7)] if kind == "week" and draw(st.booleans()) else None),
                    replan=(dict(today=draw(st.integers(1, 5)), pert=draw(st.sampled_from(list(PERTURBATIONS))), no_hard_today=draw(st.booleans()))
                            if kind == "week" and draw(st.integers(0, 3)) == 0 else None))
    return _spec()


_WEEKEND_RULES = {"48h_tss", "48h_ans", "48h_strain", "daily_axial", "daily_neuro", "deadlift_run_lockout", "antagonism", "sessions_per_day",
                  "sport_per_day", "hard_hard", "heavy_run_gap", "strength_per_day", "one_hard_per_day", "strength_consecutive",
                  "heavy_strength_run_buffer", "daily_time_cap"}


def _assume_valid_prior_weekend(prof: Dict[str, Any], carry: Dict[str, Any], lib: list) -> None:
    """A carry-in must describe a weekend the previous (valid) week could have scheduled: reject draws whose Saturday / Sunday
    sessions already break a per-day Tier-0 rule (otherwise the audit would blame the new week for the prior one)."""
    from hypothesis import assume
    sat, sun = _by_code(lib, carry["saturday"]), _by_code(lib, carry["sunday"])
    cfg = profile_from_spec(prof).to_mesocycle_config("build", 300.0)
    prior = {d: [] for d in range(7)}
    prior[5], prior[6] = sat, sun
    bad = [f for f in ia.audit_week(prior, cfg, status="OPTIMAL") if f.severity == "violation" and f.rule in _WEEKEND_RULES]
    assume(not bad)


def season_specs():
    """Hypothesis strategy: a short multi-week MPC season with disruptions (weeks cross the carry-in boundary)."""
    from hypothesis import strategies as st

    @st.composite
    def _spec(draw):
        prof = _profile_overrides(draw, st)
        dist = prof["target_race_distance"]
        weeks = draw(st.integers(5, 9))
        pert = {}
        for _ in range(draw(st.integers(0, 2))):
            pert[str(draw(st.integers(1, weeks)))] = {"type": draw(st.sampled_from(["sickness", "pool_closure", "travel"]))}
        return dict(kind="season", profile=prof, distance=dist, weeks=weeks, reentry_weeks=draw(st.integers(0, 3)), perturbations=pert)
    return _spec()


def matrix_specs() -> List[Dict[str, Any]]:
    """The EXP-007 matrix (2 profiles x 4 distances) each nominal and under the EXP-002 disruptions: 32 full-length seasons."""
    perts = (None, {"6": {"type": "sickness"}}, {"8": {"type": "pool_closure"}}, {"11": {"type": "travel"}})
    return [dict(kind="matrix", profile_name=p, distance=d, perturbations=pt) for p in ("current", "reference") for d in DISTANCES for pt in perts]


# ----------------------------------------------------------------------------- campaigns
def campaign(kind: str, seed: int, n: int, time_limit: float = 2.0, k: int = 2, on_result: Optional[Callable] = None,
             derandomize: bool = False) -> List[Dict[str, Any]]:
    """``n`` Hypothesis-drawn specs of ``kind`` ('week' | 'season') from ``seed``. Never asserts: every result (with its
    violations) is returned / streamed to ``on_result`` so a long run keeps going and reports everything it found."""
    from hypothesis import HealthCheck, given, settings
    from hypothesis import seed as hseed

    results: List[Dict[str, Any]] = []
    strat = season_specs() if kind == "season" else week_specs(kind)

    def _go(spec):
        res = run_case(spec, time_limit, k)
        results.append(res)
        if on_result:
            on_result(res)

    _go = given(strat)(_go)
    _go = settings(max_examples=n, deadline=None, database=None, derandomize=derandomize, print_blob=False,
                   suppress_health_check=list(HealthCheck))(_go)  # pyright: ignore[reportArgumentType]
    if not derandomize:
        _go = hseed(seed)(_go)
    _go()  # pyright: ignore[reportCallIssue]
    return results
