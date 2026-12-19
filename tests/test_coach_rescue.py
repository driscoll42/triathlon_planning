from dataclasses import replace

import pytest

from triplan.control.coach_rescue import RepairCase, _RecoveryEngine, _shorter_candidate, evaluate, preview, revisions
from triplan.control.season import WeekRecord
from triplan.model.candidates import CandidateWorkout, MesoCycleTargetsAndConstraints
from triplan.model.phase import Phase
from triplan.perf.season_validation import build_profile
from triplan.solver.engine.carry_in import LoadState, WeekCarryIn
from triplan.solver.safety_constraints import SafetyLimits


def bike(code, *, hard=False, anchor=False, duration=40):
    return CandidateWorkout(
        0, code, code, "Bike", duration, 20, 10, 10, 0,
        (0, duration - (10 if hard else 0), 0, 10 if hard else 0, 0),
        is_hard_endurance=hard, is_anchor=anchor, is_indoor_bike=True, t_thr_min=10 if hard else 0,
    )


@pytest.fixture
def case():
    cfg = MesoCycleTargetsAndConstraints(
        sport_freq_bounds={"Bike": (0, 7)}, key_sessions_per_week=(0, 7),
        min_stride_sessions=0, required_heavy_strength_sessions=0, max_rest_days=7,
    )
    profile = build_profile("reference", "sprint")
    carry = WeekCarryIn(load=LoadState(15, 15, 40))
    key = bike("key", hard=True)
    partial = bike("partial", duration=20)
    anchor = bike("anchor", anchor=True, duration=90)
    original = {0: [bike("easy-mon")], 1: [], 2: [key], 3: [], 4: [bike("easy-fri")],
                5: [anchor], 6: [bike("easy-sun")]}
    limits = SafetyLimits.from_config(cfg)
    week = WeekRecord(1, "Build", "Build", Phase.BUILD, "race", 110, "OPTIMAL", True,
                      original, limits=limits, cfg=cfg, carry=carry)
    following = replace(week, week_num=2, schedule={0: [bike("next-mon")], 6: [bike("next-sun")]})
    history = {0: original[0], 1: [], 2: [partial]}
    return RepairCase(week, following, profile, tuple(w for ws in original.values() for w in ws), 2,
                      key.code, history, history_resolved=True)


@pytest.mark.parametrize("role", [Phase.TAPER, Phase.RACE])
def test_protected_weeks(case, role):
    protected = replace(case, week=replace(case.week, role=role))
    assert evaluate(protected, revisions(protected), "full_or_drop", 3.5)["reason"] == "protected_phase"


def test_history_revision_and_release_gate(case):
    token = revisions(case)
    assert preview(case, token) == {"proposal": None, "reason": "experiment_gate_closed"}
    changed = replace(case, closures=((4, "Bike"),))
    assert evaluate(changed, token, "full_or_drop", 3.5)["reason"] == "stale_revision"
    unresolved = replace(case, actuals={0: case.actuals[0], 1: []})
    assert evaluate(unresolved, revisions(unresolved), "full_or_drop", 3.5)["reason"] == "unresolved_history"


def test_full_rescue_preserves_same_day_actual_and_anchor(case):
    result = evaluate(case, revisions(case), "full_or_drop", 3.5)
    assert result["violations"] == []
    proposal = result["proposal"]
    assert proposal is not None, result
    assert {"code": "anchor", "day": 5} in proposal["preserved"]
    assert {"code": "partial", "day": 2} in proposal["completed"]
    assert {"code": "partial", "day": 2} not in proposal["added"]
    moved = [entry for entry in proposal["moved"] if entry["code"] == "key"]
    assert len(moved) == 1 and moved[0]["to_day"] in (4, 6)


def test_unavailable_slots_and_sunday_monday_guard(case):
    next_monday = {**case.following.schedule, 0: [bike("next-hard", hard=True)]}
    constrained = replace(case, closures=((4, "Bike"),),
                          following=replace(case.following, schedule=next_monday))
    result = evaluate(constrained, revisions(constrained), "full_or_drop", 3.5)
    assert result["proposal"] is None
    assert "following_boundary_spacing" in result["violations"]
    closed = replace(case, closures=((4, "Bike"), (6, "Bike")))
    assert evaluate(closed, revisions(closed), "full_or_drop", 3.5)["reason"] == "no_verified_incumbent"


def test_timeout_verifies_drop_without_proposing_it(case, monkeypatch):
    def time_out(engine, *args):
        engine.last_status = "TIME_LIMIT_NO_SOLUTION"
        return []

    monkeypatch.setattr(_RecoveryEngine, "solve", time_out)
    result = evaluate(case, revisions(case), "full_or_drop", 3.5)
    assert result["fallback"] == "verified_drop"
    assert result["proposal"] is None


def test_shorter_dose_is_audited_pair(case):
    key = replace(bike("CT27", hard=True, duration=60), t_thr_min=40, t_cont_min=40)
    shorter = replace(bike("CT6", hard=True, duration=48), t_thr_min=28, t_cont_min=28)
    schedule = {**case.week.schedule, 2: [key]}
    eligible = replace(case, week=replace(case.week, schedule=schedule), missed_code=key.code,
                       library=(key, shorter))
    assert _shorter_candidate(eligible) == shorter
    assert _shorter_candidate(replace(eligible, library=(key, replace(shorter, t_thr_min=20)))) is None


@pytest.mark.parametrize("arm", ["penalty", "forward"])
def test_experimental_protections(case, arm):
    token = revisions(case)
    result = evaluate(case, token, arm, 3.5)
    assert not result["violations"]
    proposal = result["proposal"]
    assert proposal and [x["code"] for x in proposal["moved"]] == ["key"]
    assert {"code": "anchor", "day": 5} in proposal["preserved"]
    assert {"code": "partial", "day": 2} in proposal["completed"]
    assert revisions(case) == token
    assert preview(case, token)["proposal"] is None


def test_forward_prevents_unsafe_sunday_before_verification(case):
    monday = {**case.following.schedule, 0: [bike("next-hard", hard=True)]}
    case = replace(case, closures=((4, "Bike"),), following=replace(case.following, schedule=monday))
    result = evaluate(case, revisions(case), "forward", 3.5)
    assert result["proposal"] is None
    assert result["reason"] == "no_verified_incumbent"
    assert not result["violations"]
    assert result["fallback"] in ("verified_drop", "unresolved_miss")


def test_forward_accounts_for_monday_strain_in_acwr(case):
    run = replace(bike("monday-run", duration=25), sport="Run", mechanical_strain=80)
    following = replace(case.following, schedule={**case.following.schedule, 0: [run]})
    case = replace(case, following=following)
    token = revisions(case)
    assert "following_run_acwr" in evaluate(case, token, "penalty", 3.5)["violations"]
    result = evaluate(case, token, "forward", 3.5)
    assert result["proposal"] is None
    assert result["reason"] == "no_verified_incumbent"
    assert result["violations"] == []
