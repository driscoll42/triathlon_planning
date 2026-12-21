"""TASK-089: unit tests of the independent invariant audit on hand-built plans (one passing + one violating case per rule)."""

import itertools
from types import SimpleNamespace

import pytest

from triplan.model.candidates import CandidateWorkout
from triplan.perf import invariant_audit as ia

_ids = itertools.count(1)


def wk(sport="Bike", dur=45.0, tss=30.0, mech=5.0, ans=10.0, axial=0.0, neuro=0.0, z=None, flags=None, **kw):
    z7 = z or (dur, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    i = next(_ids)
    return CandidateWorkout(id=i, code=kw.pop("code", f"{sport[:2].upper()}{i}"), name="x", sport=sport, duration=dur,
                            aerobic_tss=tss, mechanical_strain=mech, ans_cost=ans, durability_score=1.0,
                            zone_durations=(dur, 0, 0, 0, 0), axial_load=axial, neuromuscular_load=neuro, zone7=z7,
                            flags=flags or {}, **kw)


def run(dur=40.0, **kw):
    return wk("Run", dur, tss=kw.pop("tss", 25.0), mech=kw.pop("mech", 15.0), **kw)


def dl(**kw):
    return wk("Strength", 45, axial=kw.pop("axial", 60.0), neuro=kw.pop("neuro", 60.0), is_heavy_strength=True,
              flags={"heavy_dl": 1, "heavy_sq": 0, "heavy_press": 0}, **kw)


def threshold_run(dur=45.0, **kw):
    return run(dur, is_heavy_run=True, is_hard_endurance=True, flags={"heavy_run": 1}, **kw)


def cfg(**kw):
    base = dict(daily_time_caps=[300.0] * 7, weekday_single_workout_cap=300.0, two_session_windows=[True] * 7,
                sport_freq_bounds={}, min_rest_days=0, max_rest_days=7, min_stride_sessions=0)
    base.update(kw)
    return SimpleNamespace(**base)


def sched(**days):
    return {d: list(days.get(f"d{d}", [])) for d in range(7)}


def audit(s, c=None, **kw):
    return ia.audit_week(s, c or cfg(), **kw)


def rules(findings, sev="violation"):
    return {f.rule for f in findings if f.severity == sev}


FOUR_RUNS = dict(d0=[run()], d2=[run()], d4=[run()], d6=[run()])


def test_clean_week_is_clean():
    assert rules(audit(sched(**FOUR_RUNS))) == set()


# ------------------------------------------------------------------ single-run share and absolute cap
def test_run_share_pass_and_fail():
    even = sched(d0=[run(40)], d2=[run(40)], d4=[run(40)], d6=[run(40)])
    assert "run_share" not in rules(audit(even))
    skew = sched(d0=[run(100)], d2=[run(40)], d4=[run(40)], d6=[run(40)])    # 100/220 = 45%
    assert "run_share" in rules(audit(skew))


def test_run_share_boundary_exactly_32_percent_passes():
    s = sched(d0=[run(32)], d2=[run(28)], d4=[run(20)], d6=[run(20)])    # 32/100
    assert "run_share" not in rules(audit(s))
    s = sched(d0=[run(33)], d2=[run(27)], d4=[run(20)], d6=[run(20)])    # 33/100
    assert "run_share" in rules(audit(s))


def test_pigeonhole_cap_for_fewer_than_four_runs():
    assert "run_share_pigeonhole" not in rules(audit(sched(d0=[run(40)], d2=[run(40)])))
    assert "run_share_pigeonhole" in rules(audit(sched(d0=[run(80)], d2=[run(40)])))   # 2/3 > 0.60


def test_absolute_long_run_cap_isolated_and_season():
    c = cfg(long_run_step_min=10.0, long_run_floor_min=30.0, reentry_long_run_max_min=45.0)
    one = sched(d1=[run(60)])
    assert "long_run_abs" in rules(audit(one, c))                                    # isolated week: 45 min re-entry ceiling
    assert "long_run_abs" not in rules(audit(sched(d1=[run(45)]), c))
    assert "long_run_abs" not in rules(audit(one, c, prev_longest_run_min=60.0, reentry=False))   # 60 + 10 = 70
    assert "long_run_abs" in rules(audit(sched(d1=[run(90)]), c, prev_longest_run_min=60.0, reentry=False))


# ------------------------------------------------------------------ deadlift / heavy-run / antagonism
@pytest.mark.parametrize("d_dl,d_run,bad", [(1, 1, True), (1, 2, True), (2, 1, True), (1, 3, False), (3, 1, False)])
def test_deadlift_vs_threshold_run_lockout(d_dl, d_run, bad):
    s = sched(**{f"d{d_dl}": [dl()]})
    s[d_run] = s[d_run] + [threshold_run()]
    assert ("deadlift_run_lockout" in rules(audit(s))) is bad


def test_deadlift_lockout_across_the_week_boundary():
    prev = sched(d6=[threshold_run()])
    cur = sched(d0=[dl()])
    assert "deadlift_run_lockout" in rules(audit(cur, prev_schedule=prev))
    assert "deadlift_run_lockout" not in rules(audit(cur))


def test_heavy_runs_not_on_consecutive_days_even_across_weeks():
    assert "heavy_run_gap" in rules(audit(sched(d1=[threshold_run()], d2=[threshold_run()])))
    assert "heavy_run_gap" not in rules(audit(sched(d1=[threshold_run()], d3=[threshold_run()])))
    assert "heavy_run_gap" in rules(audit(sched(d0=[threshold_run()]), prev_schedule=sched(d6=[threshold_run()])))


def test_any_heavy_lift_vs_threshold_run_buffer_is_scheduler_scope_only():
    squat = wk("Strength", 45, axial=50, neuro=50, is_heavy_strength=True, flags={"heavy_sq": 1, "heavy_dl": 0})
    s = sched(d1=[squat], d2=[threshold_run()])
    assert "heavy_strength_run_buffer" in rules(audit(s))
    assert "heavy_strength_run_buffer" not in rules(audit(s, scope="hybrid"))
    assert "heavy_strength_run_buffer" in rules(audit(s, scope="hybrid"), "policy_gap")


def test_antagonism_squat_vs_hi_torque_bike_and_press_vs_css_swim():
    squat = wk("Strength", 45, axial=50, neuro=50, is_heavy_strength=True, flags={"heavy_sq": 1, "heavy_dl": 0})
    torque = wk("Bike", 60, flags={"hi_torque_bike": 1})
    assert "antagonism" in rules(audit(sched(d1=[squat, torque])))
    assert "antagonism" not in rules(audit(sched(d1=[squat], d3=[torque])))
    press = wk("Strength", 45, axial=30, neuro=30, flags={"heavy_press": 1})
    css = wk("Swim", 45, flags={"swim_th": 1})
    assert "antagonism" in rules(audit(sched(d1=[press, css])))
    assert "antagonism" not in rules(audit(sched(d1=[press], d3=[css])))


# ------------------------------------------------------------------ rolling 48h caps
@pytest.mark.parametrize("field,rule,cap", [("tss", "48h_tss", 295.0), ("ans", "48h_ans", 120.0), ("mech", "48h_strain", 260.0)])
def test_48h_caps_pass_fail_and_boundary(field, rule, cap):
    half = cap * 0.6
    a, b = wk("Bike", **{field: half}), wk("Bike", **{field: half})
    assert rule in rules(audit(sched(d1=[a], d2=[b])))
    assert rule not in rules(audit(sched(d1=[a], d3=[b])))
    assert rule in rules(audit(sched(d0=[b]), prev_schedule=sched(d6=[a])))      # Sunday -> Monday
    assert rule not in rules(audit(sched(d1=[wk("Bike", **{field: cap})])))      # exactly the cap is fine


def test_configured_cap_may_tighten_but_loosening_is_reported_against_the_charter():
    heavy = wk("Bike", tss=200.0)
    s = sched(d1=[heavy], d2=[wk("Bike", tss=150.0)])
    assert "48h_tss" in rules(audit(s))
    assert "48h_tss" in rules(audit(s, cfg(max_48h_aerobic_tss=420.0)))          # looser config does not excuse the plan
    assert "limit_loosened" in rules(audit(s, cfg(max_48h_aerobic_tss=420.0)), "input")
    ok = sched(d1=[wk("Bike", tss=100.0)], d2=[wk("Bike", tss=100.0)])
    assert "48h_tss" in rules(audit(ok, cfg(max_48h_aerobic_tss=150.0)))         # tighter config binds


# ------------------------------------------------------------------ axial / neuro
def test_axial_and_neuro_daily_and_weekly():
    assert "daily_axial" in rules(audit(sched(d1=[wk("Strength", axial=121.0)])))
    assert "daily_axial" not in rules(audit(sched(d1=[wk("Strength", axial=120.0)])))
    weekly = sched(d0=[wk("Strength", axial=110.0)], d2=[wk("Strength", axial=110.0)], d4=[wk("Strength", axial=110.0)])
    assert "weekly_axial" in rules(audit(weekly))                                  # 330 > 320
    assert "daily_neuro" in rules(audit(sched(d1=[wk("Strength", neuro=131.0)])))
    assert "weekly_neuro" in rules(audit(sched(d0=[wk("Strength", neuro=125.0)], d2=[wk("Strength", neuro=125.0)], d4=[wk("Strength", neuro=125.0)])))
    assert "daily_neuro" in rules(audit(sched(d1=[wk("Strength", neuro=100.0)]), cfg(readiness_alpha=[1, 0.7, 1, 1, 1, 1, 1])))


# ------------------------------------------------------------------ hard/easy, strength days, sessions per day
def test_no_hard_days_back_to_back_and_one_hard_per_day():
    h = lambda: wk("Bike", 60, is_hard_endurance=True)  # noqa: E731
    assert "hard_hard" in rules(audit(sched(d1=[h()], d2=[h()])))
    assert "hard_hard" not in rules(audit(sched(d1=[h()], d3=[h()])))
    assert "hard_hard" in rules(audit(sched(d0=[h()]), prev_schedule=sched(d6=[h()])))
    assert "one_hard_per_day" in rules(audit(sched(d1=[h(), wk("Run", is_hard_endurance=True)])))


def test_strength_days_non_consecutive_and_one_per_day():
    s = lambda: wk("Strength", 40)  # noqa: E731
    assert "strength_consecutive" in rules(audit(sched(d1=[s()], d2=[s()])))
    assert "strength_consecutive" not in rules(audit(sched(d1=[s()], d3=[s()])))
    assert "strength_consecutive" in rules(audit(sched(d0=[s()]), prev_schedule=sched(d6=[s()])))
    assert "strength_per_day" in rules(audit(sched(d1=[s(), s()])))


def test_max_two_session_windows_with_weekend_brick_exception():
    a, b, c = wk("Swim"), wk("Bike"), wk("Strength", 40)
    assert "sessions_per_day" in rules(audit(sched(d1=[a, b, c])))
    assert "sessions_per_day" not in rules(audit(sched(d1=[a, b])))
    assert "sessions_per_day" not in rules(audit(sched(d5=[wk("Bike"), run(), c])))        # weekend Bike+Run = one window
    assert "sessions_per_day" in rules(audit(sched(d2=[wk("Bike"), run(), c])))            # weekday triple is not
    assert "windows_gating" in rules(audit(sched(d1=[a, b]), cfg(two_session_windows=[True, False] + [True] * 5)))
    assert "sport_per_day" in rules(audit(sched(d1=[wk("Bike"), wk("Bike")])))


def test_am_pm_labels_must_carry_the_six_hour_gap():
    s = sched(d1=[wk("Bike"), run()])
    good = {1: [{"slot": "AM", "code": "x", "sport": "Bike"}, {"slot": "PM", "code": "y", "sport": "Run", "min_gap_h": 6.0}]}
    bad = {1: [{"slot": "AM", "code": "x", "sport": "Bike"}, {"slot": "PM", "code": "y", "sport": "Run", "min_gap_h": 3.0}]}
    assert "am_pm_gap" not in rules(audit(s, am_pm=good))
    assert "am_pm_gap" in rules(audit(s, am_pm=bad))
    assert "am_pm_gap" in rules(audit(s, cfg(am_pm_min_gap_h=4.0)))


def test_lift_easy_combo_rule():
    ok = wk("Strength", 60, is_heavy_strength=True, flags={"heavy_dl": 1}, cardio_sport="Bike", cardio_minutes=20.0, cardio_zone_durations=(15.0, 5.0))
    assert "combo_rule" not in rules(audit(sched(d1=[ok])))
    long = wk("Strength", 70, cardio_sport="Bike", cardio_minutes=30.0, cardio_zone_durations=(30.0, 0.0))
    assert "combo_rule" in rules(audit(sched(d1=[long])))
    hard_cardio = wk("Strength", 60, cardio_sport="Bike", cardio_minutes=20.0, cardio_zone_durations=(5.0, 5.0))
    assert "combo_rule" in rules(audit(sched(d1=[hard_cardio])))
    run_after_dl = wk("Strength", 60, is_heavy_strength=True, flags={"heavy_dl": 1}, cardio_sport="Run", cardio_minutes=15.0, cardio_zone_durations=(15.0, 0.0))
    assert "combo_rule" in rules(audit(sched(d1=[run_after_dl])))


def test_hard_days_hard_stacking_or_reported_relaxation():
    lift = wk("Strength", 45, axial=50, neuro=50, is_heavy_strength=True, flags={"heavy_dl": 1})
    hard = wk("Bike", 60, is_hard_endurance=True)
    pool = [lift, hard]
    assert "hard_days_hard" not in rules(audit(sched(d1=[hard, lift]), library=pool))
    assert "hard_days_hard" in rules(audit(sched(d1=[lift]), library=pool))
    f = audit(sched(d1=[lift]), library=pool, relaxations=[{"category": "unstack_heavy_strength", "amount": 1}])
    assert "hard_days_hard" in rules(f, "relaxed") and "hard_days_hard" not in rules(f)


def test_time_caps():
    c = cfg(daily_time_caps=[60.0] * 7, weekday_single_workout_cap=50.0)
    assert "daily_time_cap" in rules(audit(sched(d1=[wk("Bike", 40), wk("Run", 30)]), c))
    assert "daily_time_cap" not in rules(audit(sched(d1=[wk("Bike", 30), wk("Run", 30)]), c))
    assert "weekday_single_cap" in rules(audit(sched(d1=[wk("Bike", 55)]), c))


# ------------------------------------------------------------------ 80/20 and weekly run strain
def test_80_20_split():
    easy = wk("Bike", 100, z=(80.0, 0.0, 0.0, 10.0, 0.0, 10.0, 0.0))        # 80/20
    assert not rules(audit(sched(d1=[easy]))) & {"8020_low", "8020_high"}
    hard = wk("Bike", 100, z=(60.0, 0.0, 0.0, 20.0, 0.0, 20.0, 0.0))       # 60/40
    assert {"8020_low", "8020_high"} <= rules(audit(sched(d1=[hard])))
    just_under = wk("Bike", 100, z=(77.0, 0.0, 0.0, 23.0, 0.0, 0.0, 0.0))
    assert "8020_low" in rules(audit(sched(d1=[just_under])))
    assert "8020_low" not in rules(audit(sched(d1=[wk("Bike", 100, z=(78.0, 0.0, 0.0, 22.0, 0.0, 0.0, 0.0))])))
    strength_ignored = wk("Strength", 60)
    assert not rules(audit(sched(d1=[strength_ignored])))


def test_weekly_run_strain_cap():
    s = sched(**FOUR_RUNS)
    assert "weekly_run_strain" in rules(audit(s, cfg(max_weekly_run_mech_strain=50.0)))
    assert "weekly_run_strain" not in rules(audit(s, cfg(max_weekly_run_mech_strain=70.0)))


# ------------------------------------------------------------------ Tier-1 relaxations must be reported (ADR-020)
def test_tier1_shortfall_requires_a_reported_relaxation():
    c = cfg(sport_freq_bounds={"Swim": (2, 3)})
    s = sched(d1=[wk("Swim")])
    unreported = audit(s, c)
    assert "tier1_sport_freq" in rules(unreported)
    reported = audit(s, c, relaxations=[{"category": "reduce_frequency:Swim", "amount": 1}])
    assert "tier1_sport_freq" not in rules(reported) and "tier1_sport_freq" in rules(reported, "relaxed")
    assert "tier1_sport_freq" not in rules(audit(sched(d1=[wk("Swim")], d3=[wk("Swim")]), c))


def test_tier1_anchor_rest_strides_and_heavy_count():
    anchor = wk("Run", 90, is_anchor=True)
    assert "tier1_anchor" in rules(audit(sched(**FOUR_RUNS), library=[anchor]))
    assert "tier1_anchor" not in rules(audit(sched(d1=[anchor]), library=[anchor]))
    rel = [{"category": "shorten_or_drop_anchor:Run", "amount": 1}]
    assert "tier1_anchor" in rules(audit(sched(**FOUR_RUNS), library=[anchor], relaxations=rel), "relaxed")
    c = cfg(min_rest_days=2, max_rest_days=2)
    full = sched(**{f"d{d}": [wk("Bike", 30)] for d in range(6)})       # one rest day only
    assert "tier1_rest_days" in rules(audit(full, c))
    assert "tier1_rest_days" in rules(audit(full, c, relaxations=[{"category": "reduce_rest_days_to_min_1", "amount": 1}]), "relaxed")
    assert "tier1_strides" in rules(audit(sched(d1=[wk("Run")]), cfg(min_stride_sessions=2)))
    two_h = cfg(required_heavy_strength_sessions=2)
    assert "tier1_heavy_strength" in rules(audit(sched(d1=[dl()]), two_h))
    assert "tier1_heavy_strength" not in rules(audit(sched(d1=[dl()], d3=[dl()]), two_h))


# ------------------------------------------------------------------ policy gaps are not violations (TASK-092)
def test_barbell_pattern_and_split_rules_are_policy_gaps_in_meso_and_violations_in_hybrid():
    db_only = wk("Strength", 40, bb_sets=2, db_sets=8, sets_by_muscle={"Push": 4}, split_group="UL")
    hlm = wk("Strength", 40, bb_sets=2, db_sets=8, sets_by_muscle={"Pull": 4}, split_group="HLM")
    s = sched(d1=[db_only], d3=[hlm])
    meso = audit(s)
    assert {"barbell_share", "pattern_sets", "split_coherence"} <= rules(meso, "policy_gap")
    assert not rules(meso) & {"barbell_share", "pattern_sets", "split_coherence"}
    hybrid = audit(s, scope="hybrid")
    assert {"barbell_share", "split_coherence"} <= rules(hybrid) and "pattern_sets" in rules(hybrid, "policy_gap")   # 10 sets: soft goal
    good = wk("Strength", 40, bb_sets=8, db_sets=2, sets_by_muscle={"Anterior_Chain": 10, "Posterior_Chain": 10, "Push": 10, "Pull": 10})
    assert not rules(audit(sched(d1=[good]), scope="hybrid"))


# ------------------------------------------------------------------ plan honesty and self-reports
def test_unsolved_or_empty_plans_are_not_presented_as_plans():
    assert "plan_honesty" in rules(audit(sched(), status="OPTIMAL"))
    assert "plan_honesty" in rules(audit(sched(d1=[wk()]), status="INFEASIBLE", solved=False))
    assert "plan_honesty" in rules(audit(sched(d1=[wk()]), status="TIME_LIMIT_NO_SOLUTION"))
    assert not rules(audit(sched(), status="INFEASIBLE", solved=False))              # honest "no plan" is fine


def test_reported_totals_must_match_the_schedule():
    s = sched(d1=[wk("Bike", tss=40.0)])
    assert "report_mismatch" not in rules(audit(s, plan={"total_tss": 40.0}))
    assert "report_mismatch" in rules(audit(s, plan={"total_tss": 55.0}))
    assert "report_mismatch" in rules(audit(sched(**FOUR_RUNS), plan={"max_single_run_ratio": 0.5}))


# ------------------------------------------------------------------ season rules (re-integrated EWMA state)
class _State(SimpleNamespace):
    pass


def _profile(**kw):
    base = dict(running_acute_mech=5.0, running_chronic_mech=8.0, run_strain_fast=6.0, run_strain_slow=9.0,
                masters_mode=False, total_ctl=5.0, run_ctl=1.0, reentry_phase=True, reentry_run_ctl_exit=15.0,
                max_running_acwr_reentry=1.20, max_running_acwr=1.25, max_weekly_ctl_ramp=3.75,
                reentry_run_minutes_floor=60.0, max_weekly_run_minutes_increase=15.0, starting_longest_run_min=30.0,
                long_run_floor_min=30.0)
    base.update(kw)
    p = SimpleNamespace(**base)
    p.to_athlete_state = lambda: SimpleNamespace(**{k: base[k] for k in (
        "running_acute_mech", "running_chronic_mech", "run_strain_fast", "run_strain_slow", "masters_mode", "total_ctl", "run_ctl")})
    return p


def _week(n, s, **kw):
    return ia.WeekPlan(week=n, schedule=s, cfg=cfg(), **kw)


def test_season_ctl_ramp_and_run_minutes_guard():
    big = sched(d1=[wk("Bike", 120, tss=250.0)], d3=[wk("Bike", 120, tss=250.0)], d5=[wk("Bike", 120, tss=250.0)])
    f = ia.audit_season([_week(1, big)], _profile())
    assert "ctl_ramp" in rules(f)
    small = sched(d1=[wk("Bike", 40, tss=40.0)])
    assert "ctl_ramp" not in rules(ia.audit_season([_week(1, small)], _profile()))
    runs = sched(d0=[run(40)], d2=[run(40)], d4=[run(40)])                           # 120 min in re-entry, guard 60
    assert "run_minutes_guard" in rules(ia.audit_season([_week(1, runs)], _profile()))
    assert "run_minutes_guard" not in rules(ia.audit_season([_week(1, sched(d0=[run(30)], d4=[run(30)]))], _profile()))


def test_season_acwr_ceiling_and_floor_waiver():
    prof = _profile(running_acute_mech=20.0, running_chronic_mech=20.0, run_strain_fast=20.0, run_strain_slow=20.0,
                    reentry_phase=False, total_ctl=60.0, run_ctl=30.0, max_weekly_ctl_ramp=50.0)
    spike = sched(d0=[run(60, mech=400.0)], d2=[run(60, mech=400.0)], d4=[run(60, mech=400.0)], d6=[run(60, mech=400.0)])
    assert "run_acwr" in rules(ia.audit_season([_week(1, spike)], prof))
    taper = sched(d1=[wk("Bike", 30, tss=20.0)])
    f = ia.audit_season([_week(1, taper)], prof)
    assert "run_acwr_floor" in rules(f)                                              # ACWR collapses with no reported waiver
    waived = ia.audit_season([_week(1, taper, relaxations=[{"category": "relax_acwr_floor", "amount": 1}])], prof)
    assert "run_acwr_floor" not in rules(waived)
    deload = ia.audit_season([_week(1, taper, is_deload=True)], prof)
    assert "run_acwr_floor" not in rules(deload)


def test_season_state_drift_flags_a_wrong_handoff():
    prof = _profile()
    s = sched(d1=[wk("Bike", 40, tss=40.0)])
    good = dict(run_acute=5.0, run_chronic=8.0, odi_fast=6.0, odi_slow=9.0, total_ctl=5.0, run_ctl=1.0)
    assert "state_drift" not in rules(ia.audit_season([_week(1, s, carry_state=good)], prof))
    assert "state_drift" in rules(ia.audit_season([_week(1, s, carry_state=dict(good, run_chronic=30.0))], prof))


def test_csv_adapter_audits_resolved_weeks_and_skips_unresolvable_or_drifted_ones():
    import pandas as pd
    lib = [wk("Bike", 45, code="B1", tss=40.0), wk("Run", code="R1"), wk("Strength", 40, code="S1", axial=130.0)]

    def rows(week, spec):
        return [{"Week": week, "Day": d, "Sport": s, "Code": c, "Duration": dur, "TSS": tss} for d, s, c, dur, tss in spec]
    clean = rows(1, [("Mon", "Bike", "B1", 45.0, 40.0), ("Tue", "Run", "R1", 40.0, 25.0), ("Thu", "REST", "REST", 0.0, 0.0)])
    unknown = rows(2, [("Mon", "Bike", "ZZZ", 45.0, 40.0), ("Tue", "Strength", "S1", 40.0, 30.0)])
    drifted = rows(3, [("Mon", "Strength", "S1", 99.0, 30.0)])          # CSV says 99 min, library says 40
    violating = rows(4, [("Mon", "Strength", "S1", 40.0, 30.0)])        # axial 130 > 120
    f = ia.audit_daily_csv(pd.DataFrame(clean + unknown + drifted + violating), lib, cfg())
    assert "csv_code" in rules(f, "info") and "csv_drift" in rules(f, "info")
    assert {x.week for x in f if x.severity == "violation"} == {4}


# ------------------------------------------------------------------ findings of EXP-025 (documented behavior that the code does not have)
@pytest.mark.xfail(strict=True, reason="TASK-094: safety.md B says a non-HEALTHY orthopedic_status tightens the single-run share to <= 0.25 / 0.20; not implemented")
@pytest.mark.parametrize("status", ["ACHILLES_REHAB", "RESTRICTED_RUN", "PATELLAR_GUARD"])
def test_orthopedic_status_tightens_the_single_run_share(status):
    from triplan.physiology.athlete_profile import AthleteProfile

    cfg = AthleteProfile(orthopedic_status=status).to_mesocycle_config("build", 300.0)
    assert cfg.max_single_run_vol_ratio <= 0.25
