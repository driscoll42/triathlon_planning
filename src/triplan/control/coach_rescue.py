"""Offline TASK-068 prototype and EXP-012 replay. No calendar writes."""

from __future__ import annotations

import json
import math
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
from io import StringIO
from itertools import combinations
from random import Random
from time import perf_counter

import numpy as np

from triplan.control.carry import next_week_carry_in
from triplan.control.mpc import ClosedLoopMPCController
from triplan.control.season import WeekRecord
from triplan.model.candidates import CandidateWorkout
from triplan.model.phase import Phase
from triplan.perf.season_validation import OK_STATUSES, check_week
from triplan.physiology.state import ALPHA_ACUTE, ALPHA_CHRONIC, ALPHA_CTL, ALPHA_ODI_FAST, AthletePhysiologicalState
from triplan.solver.engine import session_quality as quality
from triplan.solver.engine.builders.session_structure import order_day
from triplan.solver.engine.carry_in import DayLoad
from triplan.solver.engine.config import WeekConfig, meso_options, normalize_meso_config
from triplan.solver.engine.engine import UnifiedWeekEngine
from triplan.solver.engine.model import INF
from triplan.solver.safety_constraints import classify_workouts, run_minutes, run_strain


@dataclass(frozen=True)
class RepairCase:
    """Frozen local replay inputs. Days use Monday=0 and an explicit empty day means rest."""

    week: WeekRecord
    following: WeekRecord
    profile: object
    library: tuple[CandidateWorkout, ...]
    today: int
    missed_code: str
    actuals: dict[int, list[CandidateWorkout]]
    time_caps: dict[int, float] = field(default_factory=dict)
    closures: tuple[tuple[int, str], ...] = ()
    history_resolved: bool = False
    safety_hold: bool = False


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode()).hexdigest()


def revisions(case: RepairCase) -> dict[str, str]:
    """Bind a diff to both the original calendar and all inputs used to derive it."""
    return {
        "plan_revision": _digest(asdict(case.week)),
        "input_revision": _digest(asdict(case)),
    }


def preview(case: RepairCase, expected_revisions: dict[str, str]) -> dict:
    """Public release gate. EXP-012 has no adopted arm."""
    reason = _block_reason(case, expected_revisions) or "experiment_gate_closed"
    return {"proposal": None, "reason": reason}


def _block_reason(case, expected):
    if expected != revisions(case):
        return "stale_revision"
    if case.safety_hold:
        return "safety_hold"
    if not 0 <= case.today <= 6 or not case.history_resolved or set(case.actuals) != set(range(case.today + 1)):
        return "unresolved_history"
    if Phase.parse(case.week.role) in (Phase.TAPER, Phase.RACE):
        return "protected_phase"
    if (not case.week.solved or not case.following.solved or case.following.week_num != case.week.week_num + 1
            or case.week.cfg is None or case.week.limits is None
            or case.following.cfg is None or case.following.limits is None
            or case.week.carry is None or case.week.carry.load is None or case.following.carry is None
            or case.following.carry.load is None):
        return "unresolved_carry"
    missed = [(d, w) for d, ws in case.week.schedule.items() for w in ws if w.code == case.missed_code]
    if (len(missed) != 1 or missed[0][0] > case.today or missed[0][1].is_anchor
            or any(w.code == case.missed_code for ws in case.actuals.values() for w in ws)):
        return "unresolved_miss"
    if (any(d not in range(case.today, 7) or not math.isfinite(cap) or cap < 0 for d, cap in case.time_caps.items())
            or any(d not in range(case.today, 7) or sport not in {"Bike", "Run", "Swim", "Strength"}
                   for d, sport in case.closures)):
        return "invalid_availability"
    return None


class _RecoveryEngine(UnifiedWeekEngine):
    """Use the ordinary remaining-week model with a required recovery selection."""

    def __init__(self, library, cfg, carry, fixed, recovery_codes, *, study_case=None, forward=False):
        self.recovery_codes = recovery_codes
        self.study_case = study_case
        self.forward = forward
        options = replace(meso_options(), prune_dominated=False, prune_8020_pool=False)
        if forward:
            # An immutable following week can be impossible for every choice of
            # current workouts. Preserve empty infeasible rows for solver fallback.
            options = replace(options, empty_row_policy="keep")
        super().__init__(library, cfg, options, carry_in=carry, fixed_days=fixed)

    def build_model(self):
        ctx = super().build_model()
        s_cols = ctx.s
        assert s_cols is not None
        columns = {int(s_cols[i]): 1.0 for i, w in enumerate(ctx.table.items) if w.code in self.recovery_codes}
        ctx.model.add_row(columns, 1.0, 1.0, name="rescue_key")
        if self.study_case:
            # Ignoring the constant 2P, -P*s -P*x_original charges P to move and 2P to omit.
            costs = ctx.model.costs()
            days = {w.code: d for d, ws in self.study_case.week.schedule.items()
                    if d > self.study_case.today for w in ws}
            s_cols = ctx.s
            assert s_cols is not None
            for i, w in enumerate(ctx.table.items):
                if w.code in days:
                    for col in (int(s_cols[i]), ctx.x(i, days[w.code])):
                        ctx.model.set_cost(col, costs[col] - 1000.0)
            if self.forward:
                _forward_rows(ctx, self.study_case)
        return ctx


def _forward_rows(ctx, case):
    """EXP-016 only. Project the repair into the frozen following week before solving."""
    following = case.following
    limits = following.limits
    rows = ctx.model.add_row
    items = ctx.table.items
    monday = DayLoad.from_workouts(following.schedule.get(0, []))
    for i, w in enumerate(items):
        if _boundary_errors(DayLoad.from_workouts([w]), monday, limits):
            rows({ctx.x(i, 6): 1.0}, 0, 0)
    for attr, field_name, cap in (("aerobic_tss", "aerobic_tss", limits.max_48h_tss),
                                  ("mechanical_strain", "mech_strain", limits.max_48h_mech),
                                  ("ans_cost", "ans_cost", limits.max_48h_ans)):
        rows({ctx.x(i, 6): getattr(w, attr) for i, w in enumerate(items)},
             -INF, cap - getattr(monday, field_name))
    for d in ctx.days:
        windows = {ctx.x(i, d): 1.0 for i in range(ctx.n)}
        if d >= 5:
            windows[ctx.brick[d]] = -1.0
            # The verifier counts a single window only for adjacent Bike/Run
            # legs after the engine assigns AM and PM slots.
            for triple in combinations(range(ctx.n), 3):
                ordered = order_day([items[t] for t in triple])
                if {ordered[0].sport, ordered[-1].sport} == {"Bike", "Run"}:
                    rows({ctx.x(t, d): 1.0 for t in triple}, -INF, 2)
        double = case.week.cfg.two_session_windows[d] and case.week.cfg.am_pm_min_gap_h >= 6
        rows(windows, -INF, 2 if double else 1)

    # Zero current-week load gives the conservative re-entry classification.
    start = case.week.carry.load
    future = _advanced_carry(case, {d: [] for d in ctx.days}).load
    assert start is not None and future is not None, "rescue carry-ins carry a load state"
    upcoming = [following.schedule.get(d, []) for d in ctx.days]
    runs = [run_minutes(w) for ws in upcoming for w in ws if run_minutes(w) > 0]
    profile = case.profile
    if future.reentry and sum(runs) > profile.reentry_run_minutes_floor:
        rows({int(ctx.s[i]): run_minutes(w) for i, w in enumerate(items)},
             sum(runs) - profile.max_weekly_run_minutes_increase, INF)
    if (0 < len(runs) < 4 and limits.long_run_step_min is not None
            and max(runs) > limits.long_run_floor_min):
        required = max(runs) - limits.long_run_step_min
        if case.week.carry.prev_longest_run_min < required:
            rows({int(ctx.s[i]): 1.0 for i, w in enumerate(items) if run_minutes(w) >= required}, 1, INF)
        else:
            # The carried maximum survives only when the repair contains no run.
            long = {int(ctx.s[i]): 1.0 for i, w in enumerate(items) if run_minutes(w) >= required}
            for i, w in enumerate(items):
                if 0 < run_minutes(w) < required:
                    rows({**long, int(ctx.s[i]): -1.0}, 0, INF)

    def weight(alpha, age):
        return alpha * (1 - alpha) ** age

    if future.ctl_ramp_max is not None:
        gain = sum(weight(ALPHA_CTL, 6 - d) * w.aerobic_tss for d, ws in enumerate(upcoming) for w in ws)
        minimum = (gain - future.ctl_ramp_max) / (1 - (1 - ALPHA_CTL) ** 7)
        rows({ctx.x(i, d): weight(ALPHA_CTL, 6 - d) * w.aerobic_tss
              for i, w in enumerate(items) for d in ctx.days},
             minimum - start.total_ctl * (1 - ALPHA_CTL) ** 7, INF)

    for fast, slow, initial_fast, initial_slow, ratio, epsilon in (
        (ALPHA_ACUTE, ALPHA_CHRONIC, start.run_acute, start.run_chronic, future.acwr_max, future.acwr_eps),
        (ALPHA_ODI_FAST, future.odi_slow_alpha, start.odi_fast, start.odi_slow, future.odi_max, future.odi_eps),
    ):
        for n in range(1, 8):
            # If the following week's contribution is nonpositive, the carry-only
            # clamp already permits this day. Otherwise the epsilon ceiling binds.
            added = sum((weight(fast, n - d - 1) - ratio * weight(slow, n - d - 1)) * run_strain(w)
                        for d, ws in enumerate(upcoming[:n]) for w in ws)
            if added > 0:
                seed = (1 - fast) ** (7 + n) * initial_fast - ratio * (1 - slow) ** (7 + n) * initial_slow
                rows({ctx.x(i, d): (weight(fast, 6 + n - d) - ratio * weight(slow, 6 + n - d)) * run_strain(w)
                      for i, w in enumerate(items) for d in ctx.days}, -INF, epsilon - seed - added)


def _total(schedule, field):
    return sum(getattr(w, field) for ws in schedule.values() for w in ws)


def _boundary_errors(sunday, monday, limits):
    errors = []
    for attr, cap in (("aerobic_tss", limits.max_48h_tss), ("mech_strain", limits.max_48h_mech),
                      ("ans_cost", limits.max_48h_ans)):
        if getattr(sunday, attr) + getattr(monday, attr) > cap + 1e-6:
            errors.append(f"boundary_{attr}")
    if ((sunday.hard and monday.hard) or (sunday.strength and monday.strength)
            or (sunday.heavy_run and (monday.heavy_run or monday.deadlift or monday.heavy_strength))
            or (monday.heavy_run and (sunday.deadlift or sunday.heavy_strength))):
        errors.append("boundary_spacing")
    return errors


def _advanced_carry(case, schedule):
    load = case.week.carry.load
    state = AthletePhysiologicalState(
        total_ctl=load.total_ctl, run_ctl=load.run_ctl, run_strain_fast=load.odi_fast,
        run_strain_slow=load.odi_slow, running_acute_mech=load.run_acute,
        running_chronic_mech=load.run_chronic, masters_mode=case.profile.to_athlete_state().masters_mode,
    )
    for d in range(7):
        ws = schedule[d]
        total = sum(w.aerobic_tss for w in ws)
        run = sum(w.aerobic_tss for w in ws if w.sport == "Run")
        run += sum(w.aerobic_tss * min(1.0, run_minutes(w) / w.duration)
                   for w in ws if w.sport == "Brick" and w.duration > 0)
        state.step_day(total, sum(run_strain(w) for w in ws), total - run, run, 0.0)
    return next_week_carry_in(case.week.carry, schedule, state, case.profile, case.library,
                              _total(schedule, "aerobic_tss"), deload=Phase.parse(case.week.role).is_deload)


def _facility_open(w, cfg, day):
    if w.sport == "Bike" and day < 5 and not w.is_indoor_bike:
        return False
    sports = [w.sport]
    if w.sport == "Brick":
        sports = ["Swim", "Bike"] if w.flags.get("pool") and not run_minutes(w) else ["Bike", "Run"]
    if w.cardio_sport:
        sports.append(w.cardio_sport)
    return all(cfg.facility_access.get(sport, [True] * 7)[day] for sport in sports)


def _violations(case, cfg, schedule, fixed):
    day_codes = [w.code for day in schedule.values() for w in day]
    errors = ["duplicate_session"] if len(set(day_codes)) != len(day_codes) else []
    for d, workouts in fixed.items():
        if sorted(schedule[d], key=lambda w: w.code) != sorted(workouts, key=lambda w: w.code):
            errors.append("protected_session_or_day")
    for d, workouts in schedule.items():
        sets = classify_workouts(workouts)
        sports = {w.sport for w in workouts}
        weekend_brick = d >= 5 and any({a.sport, b.sport} == {"Bike", "Run"}
                                       for a, b in zip(workouts, workouts[1:]))
        windows = len(workouts) - int(weekend_brick)
        if (windows > 2 or len(sports) != len(workouts)
                or (windows == 2 and (not cfg.two_session_windows[d] or cfg.am_pm_min_gap_h < 6))):
            errors.append("session_windows")
        if (sum(w.is_hard_endurance for w in workouts) > 1
                or len(sets.squats + sets.hi_torque_bikes) > 1
                or len(sets.squats + sets.heavy_or_long_runs) > 1
                or len(sets.presses + sets.css_swims) > 1
                or len(sets.heavy_strength + sets.heavy_or_long_runs) > 1):
            errors.append("same_day_spacing")
        if any(not _facility_open(w, cfg, d) for w in workouts):
            errors.append("availability")
    if sum(run_strain(w) for day in schedule.values() for w in day) > cfg.max_weekly_run_mech_strain + 1e-6:
        errors.append("weekly_run_strain")
    day_loads = [DayLoad.from_workouts(schedule[d]) for d in range(7)]
    for a, b in zip([case.week.carry.day_m1, *day_loads], day_loads):
        errors.extend(_boundary_errors(a, b, case.week.limits))
    proposed = replace(case.week, schedule=schedule, cfg=cfg, status="OPTIMAL")
    errors.extend(v.rule for v in check_week(proposed))
    carry = _advanced_carry(case, schedule)
    following = replace(case.following, carry=carry)
    errors.extend("following_" + v.rule for v in check_week(following, proposed))
    errors.extend("following_" + e for e in _boundary_errors(
        carry.day_m1, DayLoad.from_workouts(following.schedule.get(0, [])), following.limits))
    return sorted(set(errors))


def _diff(original, result):
    before = {w.code: d for d, ws in original.items() for w in ws}
    after = {w.code: d for d, ws in result.items() for w in ws}
    return {
        "preserved": [{"code": c, "day": before[c]} for c in sorted(before.keys() & after.keys())
                      if before[c] == after[c]],
        "moved": [{"code": c, "from_day": before[c], "to_day": after[c]} for c in sorted(before.keys() & after.keys())
                  if before[c] != after[c]],
        "dropped": [{"code": c, "day": before[c]} for c in sorted(before.keys() - after.keys())],
        "added": [{"code": c, "day": after[c]} for c in sorted(after.keys() - before.keys())],
        "shortened": [],
        "load_delta": {field: round(_total(result, field) - _total(original, field), 6)
                       for field in ("duration", "aerobic_tss", "mechanical_strain", "ans_cost")},
    }


def _evaluate(case: RepairCase, expected_revisions: dict[str, str], arm: str, timeout: float,
              substitute: CandidateWorkout | None = None) -> dict:
    """Evaluate one offline arm; an unsafe or unverified candidate has no proposal."""
    if arm not in (*ARMS, "penalty", "forward") or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("A known arm and finite positive timeout are required")
    blocked = _block_reason(case, expected_revisions)
    if blocked:
        return {"proposal": None, "reason": blocked, "status": "BLOCKED", "violations": []}
    original = case.week.schedule
    horizon = {d: list(original.get(d, [])) for d in range(7)}
    horizon.update(case.actuals)
    fixed = dict(case.actuals)
    fixed.update({d: horizon[d] for d in range(case.today + 1, 7)
                  if not horizon[d] or any(w.is_anchor for w in horizon[d])})
    cfg = deepcopy(case.week.cfg)
    for d, cap in case.time_caps.items():
        if d > case.today:
            cfg.daily_time_caps[d] = min(cfg.daily_time_caps[d], cap)
    for d, sport in case.closures:
        if d > case.today:
            cfg.facility_access.setdefault(sport, [True] * 7)[d] = False

    def unchanged_fallback(result):
        if arm in ("full_or_drop", "penalty", "forward"):
            rejected = _violations(case, cfg, horizon, fixed)
            result["fallback"] = "unresolved_miss" if rejected else "verified_drop"
            result["fallback_violations"] = rejected
        return result

    if arm == "drop":
        plans = [{"schedule": horizon, "status": "UNCHANGED_FUTURE", "mip_gap": None}]
        status = "UNCHANGED_FUTURE"
    elif arm == "current":
        # Today's work remains unfixed in this comparison arm and is checked after the solve.
        plans = ClosedLoopMPCController().reoptimize_remaining_week(
            case.library, cfg, case.today, case.actuals, carry_in=case.week.carry, time_limit=timeout)
        status = "NO_VERIFIED_INCUMBENT"
    else:
        missed = next(w for day in original.values() for w in day if w.code == case.missed_code)
        pool = {w.code: w for day in horizon.values() for w in day}
        recovery = substitute or missed
        pool[recovery.code] = recovery
        cfg, _ = normalize_meso_config(cfg)
        cfg.allow_lift_cardio_combo = False  # Keep existing compounds. Do not synthesize new sessions.
        engine = _RecoveryEngine(list(pool.values()), cfg, case.week.carry, fixed, {recovery.code},
                                 study_case=case if arm in ("penalty", "forward") else None,
                                 forward=arm == "forward")
        eligible = any(w.code == recovery.code and engine.allowed(i, d)
                       for i, w in enumerate(engine.workouts) for d in range(7) if d not in fixed)
        plans = engine.solve(1, timeout) if eligible else []
        status = engine.last_status or "NO_VERIFIED_INCUMBENT"
    if not plans:
        return unchanged_fallback({"proposal": None, "reason": "no_verified_incumbent", "status": status,
                                   "violations": []})
    plan = plans[0]
    if plan["status"] not in (*OK_STATUSES, "UNCHANGED_FUTURE"):
        return unchanged_fallback({"proposal": None, "reason": "no_verified_incumbent", "status": plan["status"],
                                   "violations": []})
    schedule = plan["schedule"]
    violations = _violations(case, cfg, schedule, fixed)
    gap = plan["mip_gap"]
    if gap is not None and not math.isfinite(gap):
        gap = None
    result = {"proposal": None, "reason": "unsafe_candidate" if violations else None,
              "status": plan["status"], "mip_gap": gap, "violations": violations}
    if not violations:
        diff = _diff(original, schedule)
        diff["completed"] = [{"code": w.code, "day": d} for d, ws in sorted(case.actuals.items())
                             for w in sorted(ws, key=lambda w: w.code)]
        diff["added"] = [entry for entry in diff["added"] if entry not in diff["completed"]]
        if substitute:
            replacement = next(x for x in diff["added"] if x["code"] == substitute.code)
            original_session = next(x for x in diff["dropped"] if x["code"] == case.missed_code)
            diff["shortened"].append({"code": missed.code, "substitute": substitute.code,
                                      "from_day": original_session["day"], "to_day": replacement["day"],
                                      "key_work_fraction": substitute.t_thr_min / missed.t_thr_min})
            diff["added"].remove(replacement)
            diff["dropped"].remove(original_session)
        result["proposal"] = {**expected_revisions, **diff, "status": plan["status"], "mip_gap": gap}
    return unchanged_fallback(result) if violations else result


def evaluate(case: RepairCase, expected_revisions: dict[str, str], arm: str, timeout: float) -> dict:
    """Evaluate a prespecified offline arm against the same frozen replay inputs."""
    return _evaluate(case, expected_revisions, arm, timeout)


def _shorter_candidate(case):
    # CT27 and CT6 are canonical indoor rides with identical warm-up/cool-down and one steady Z3 block.
    if case.missed_code != "CT27" or any(w.code == "CT6" for sessions in
                                         [*case.week.schedule.values(), *case.actuals.values()] for w in sessions):
        return None
    key = next((w for day in case.week.schedule.values() for w in day if w.code == "CT27"), None)
    candidate = next((w for w in case.library if w.code == "CT6"), None)
    if key is None or candidate is None:
        return None
    if ((key.sport, key.duration, key.t_thr_min, key.t_cont_min) != ("Bike", 60.0, 40.0, 40.0)
            or (candidate.sport, candidate.duration, candidate.t_thr_min, candidate.t_cont_min)
            != ("Bike", 48.0, 28.0, 28.0) or not (key.is_indoor_bike and candidate.is_indoor_bike)
            or key.has_strides or candidate.has_strides):
        return None
    return candidate


ARMS = ("drop", "current", "full_or_drop")


def _scenarios(records, profile, library):
    for week, following in zip(records, records[1:]):
        if not week.solved or Phase.parse(week.role) not in (Phase.BUILD, Phase.OVERLOAD):
            continue
        quality_config = quality.SessionQualityParams.from_config(WeekConfig(week.cfg))
        first_key = next(((d, w) for d in range(3) for w in week.schedule[d]
                          if not w.is_anchor and quality.is_key(w, quality_config)), None)
        if first_key is None:
            continue
        day, missed = first_key
        actuals = {d: [w for w in week.schedule[d] if w.code != missed.code] for d in range(day + 1)}
        existing = {w.code: w for sessions in week.schedule.values() for w in sessions}
        pool = {w.code: w for w in library if not w.flags.get("test") and not w.code.startswith("RUN_RW_")}
        pool.update(existing)
        case = RepairCase(week, following, profile, tuple(pool.values()), day, missed.code, actuals,
                          history_resolved=True)
        yield case
        sport = missed.sport
        if sport == "Brick":
            sport = "Swim" if missed.flags.get("pool") and not run_minutes(missed) else "Bike"
        access = week.cfg.facility_access.get(sport, [True] * 7)
        close = next((d for d in range(day + 1, 7) if access[d]), day + 1)
        yield replace(case, closures=((close, sport),))
        yield replace(case, time_caps={d: week.cfg.daily_time_caps[d] / 2 for d in range(day + 1, 7)})


def score_season(records, profile, library, timeout, repeats, *, arms=ARMS):
    """Score one independent simulated season. Repeats are timing samples only."""
    tally = {arm: {"cases": 0, "recovered": 0, "fallback": 0, "verified_drop": 0, "invalid": 0, "unrelated": [],
                   "timings_s": [], "nondeterministic": 0, "blocked": 0, "rules": Counter()}
             for arm in arms}
    for j, case in enumerate(_scenarios(records, profile, library)):
        rev = revisions(case)
        first = {}
        for repeat in range(repeats):
            for arm in (arms if (j + repeat) % 2 == 0 else arms[::-1]):
                start = perf_counter()
                result = evaluate(case, rev, arm, timeout)
                totals = tally[arm]
                totals["timings_s"].append(perf_counter() - start)
                if repeat:
                    totals["nondeterministic"] += result != first[arm]
                    continue
                first[arm] = result
                proposal = result["proposal"]
                totals["cases"] += 1
                totals["invalid"] += bool(result["violations"])
                totals["rules"].update(result["violations"])
                totals["fallback"] += proposal is None
                totals["verified_drop"] += result.get("fallback") == "verified_drop"
                totals["blocked"] += result["status"] == "BLOCKED"
                if proposal is not None:
                    totals["omissions"] = totals.get("omissions", 0) + sum(
                        x["day"] > case.today for x in proposal["dropped"])
                    totals["recovered"] += any(x["code"] == case.missed_code for x in proposal["moved"])
                    totals["unrelated"].append(sum(x["code"] != case.missed_code for x in proposal["moved"]))
    return tally


def score_shorter(records, profile, library, timeout):
    """Explore only CT27 to CT6 after the full attempt."""
    totals = Counter()
    for case in _scenarios(records, profile, library):
        candidate = _shorter_candidate(case)
        if candidate is None:
            continue
        totals["eligible"] += 1
        rev = revisions(case)
        started = perf_counter()
        full = evaluate(case, rev, "full_or_drop", timeout)
        if full["proposal"] is not None:
            totals["full"] += 1
        elif full["status"] != "BLOCKED" and (remaining := timeout - (perf_counter() - started)) > 0:
            shorter = _evaluate(case, rev, "full_or_drop", remaining, substitute=candidate)
            totals["invalid"] += bool(shorter["violations"])
            totals["shorter"] += shorter["proposal"] is not None
    return dict(totals)


def summarize(seasons, timeout, repeats, *, arms=ARMS):
    """Aggregate outcomes and resample independent season clusters with a fixed seed."""
    rng = Random(12064)
    baseline = arms[0]
    units = [unit for unit in seasons if unit[baseline]["cases"]]
    draws = [rng.choices(units, k=len(units)) for _ in range(2000)] if len(units) >= 2 else []

    def share(group, arm):
        return sum(unit[arm]["recovered"] for unit in group) / sum(unit[arm]["cases"] for unit in group)

    def interval(samples):
        return [float(x) for x in np.quantile(samples, [0.025, 0.975])] if samples else None

    def timing(samples):
        if not samples:
            return None
        return {"median": float(np.median(samples)), "mean": float(np.mean(samples)),
                "iqr": float(np.quantile(samples, .75) - np.quantile(samples, .25)),
                "p95": float(np.quantile(samples, .95))}

    summary = {}
    for arm in arms:
        samples = [unit[arm] for unit in units]
        timings = [t for sample in samples for t in sample["timings_s"]]
        unrelated = [n for sample in samples for n in sample["unrelated"]]
        metrics = {k: sum(sample.get(k, 0) for sample in samples)
                   for k in ("cases", "recovered", "fallback", "verified_drop", "invalid", "blocked",
                             "nondeterministic", "omissions")}
        rules = Counter()
        for sample in samples:
            rules.update(sample["rules"])
        summary[arm] = {**metrics, "independent_seasons": len(units),
                        "violation_rules": dict(rules),
                        "shorter_recovered": None, "share": share(units, arm) if units else None,
                        "share_95_ci": interval([share(draw, arm) for draw in draws]),
                        f"delta_from_{baseline}_95_ci": interval([share(draw, arm) - share(draw, baseline) for draw in draws]),
                        "median_unrelated_moves": float(np.median(unrelated)) if unrelated else None,
                        "timing_s": timing(timings),
                        "first_attempt_timing_s": timing([t for sample in samples for i, t in
                                                         enumerate(sample["timings_s"]) if i % repeats == 0]),
                        "warm_repeat_timing_s": timing([t for sample in samples for i, t in
                                                       enumerate(sample["timings_s"]) if i % repeats != 0])}
    if "forward" in arms:
        return {"experiment": "EXP-016", "arms": summary, "preview_released": False}
    arm, current, drop = (summary[key] for key in ("full_or_drop", "current", "drop"))
    passed = (len(units) == 8 and repeats == 5 and arm["share"] - drop["share"] >= .10
              and arm["recovered"] >= current["recovered"] and arm["median_unrelated_moves"] is not None
              and arm["median_unrelated_moves"] <= 1 and arm["invalid"] == arm["blocked"] == arm["nondeterministic"] == 0
              and arm["fallback"] <= drop["fallback"] and arm["timing_s"]["p95"] <= timeout)
    return {"experiment": "EXP-012", "source": "simulated EXP-007 seasons", "arms": summary,
            "timeout_s": timeout, "repeats": repeats, "full_or_drop_gate_passed": passed,
            "preview_released": False}


def run(experiment, manifest, repeats):
    """Regenerate the offline season matrix and evaluate its eligible build weeks."""
    if experiment != "EXP-012" or type(repeats) is not int or repeats < 1:
        raise ValueError("EXP-012 requires at least one repeat")
    from highspy import Highs

    from triplan.control.season import generate_closed_loop_season_schedule
    from triplan.library.candidates import build_default_candidate_library
    from triplan.perf.season_validation import DISTANCES, build_profile
    from triplan.solver.highs_runtime import process_threads

    timeout = float(manifest.get("exp012", {}).get("timeout_s", 3.5))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("EXP-012 timeout must be finite and positive")
    library = build_default_candidate_library()
    season_scores = []
    shorter_totals = Counter()
    profile_hashes = {}
    for profile_name in ("current", "reference"):
        for distance in DISTANCES:
            profile = build_profile(profile_name, distance)
            profile_hashes[f"{profile_name}-{distance}"] = _digest(asdict(profile))
            records = []
            with redirect_stdout(StringIO()):
                generate_closed_loop_season_schedule(profile=profile, distance=distance, library=library,
                                                     time_limit_per_week=timeout, collect=records)
            season_scores.append(score_season(records, profile, library, timeout, repeats))
            shorter_totals.update(score_shorter(records, profile, library, timeout))
    return {**summarize(season_scores, timeout, repeats), "manifest_sha256": _digest(manifest),
            "diagnostic_shorter_arm": dict(shorter_totals), "highs_version": Highs().version(),
            "highs_threads": process_threads(), "relative_mip_gap": meso_options().mip_rel_gap,
            "bootstrap_seed": 12064, "library_sha256": _digest([asdict(w) for w in library]),
            "profile_sha256": profile_hashes}
