"""Three-tier closed-loop MPC controller (Tier 1 readiness, Tier 2 recalibration, Tier 3 mesocycle)."""

import copy
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from triplan.control.actuals import ActualsStore
from triplan.io.garmin_wellness import WellnessSnapshot, compute_wellness_snapshot
from triplan.model.candidates import CandidateWorkout, MesoCycleTargetsAndConstraints
from triplan.model.phase import Phase
from triplan.physiology.state import AthletePhysiologicalState

logger = logging.getLogger(__name__)


class ClosedLoopMPCController:
    """
    Three-Tier Model Predictive Control (MPC) Feedback Controller.
    - Tier 1: Daily Micro-Adjustments (Readiness Scalar S_readiness)
    - Tier 2: Weekly Receding-Horizon Optimization & Safety Recalibration
    - Tier 3: Mesocycle Periodization Progression (3:1 Step-Cycles & Taper)
    """

    def __init__(self, athlete_state: Optional[AthletePhysiologicalState] = None):
        self.state = athlete_state or AthletePhysiologicalState()
        self.daily_logs: List[Dict[str, Any]] = []

    # -------------------------------------------------------------------------
    # TIER 1: DAILY MICRO-ADJUSTMENTS (Unified alpha_d in [0.60, 1.00])
    # -------------------------------------------------------------------------
    @staticmethod
    def calculate_morning_readiness(
        rmssd_today: float,
        rmssd_7d_baseline: float,
        sleep_hours: float,
        muscle_soreness_1_to_10: float,
        menstrual_phase: Optional[str] = None,
        rhr_today: Optional[float] = None,
        rhr_baseline_mean: Optional[float] = None,
        rhr_baseline_std: float = 3.0,
    ) -> float:
        """
        Unified morning readiness scalar alpha_d in [0.60, 1.00] (TASK-025, TASK-003).
        Delegates to ``calculate_garmin_morning_readiness`` using a 15% RMSSD CV proxy
        when explicit RMSSD SD is not supplied, and maps sleep hours to a 0-100 score.
        """
        sleep_score = float(np.clip((sleep_hours / 8.0) * 80.0, 0.0, 100.0))
        rmssd_std = max(0.15 * rmssd_7d_baseline, 1.0)
        return ClosedLoopMPCController.calculate_garmin_morning_readiness(
            rmssd_today=rmssd_today,
            rmssd_baseline_mean=rmssd_7d_baseline,
            rmssd_baseline_std=rmssd_std,
            rhr_today=rhr_today if rhr_today is not None else 55.0,
            rhr_baseline_mean=rhr_baseline_mean if rhr_baseline_mean is not None else (rhr_today if rhr_today is not None else 55.0),
            rhr_baseline_std=rhr_baseline_std,
            sleep_score=sleep_score,
            muscle_soreness_1_to_10=muscle_soreness_1_to_10,
            menstrual_phase=menstrual_phase,
        )

    def evaluate_tier1_daily_action(
        self,
        readiness_scalar: float,
        scheduled_workout: CandidateWorkout
    ) -> Dict[str, Any]:
        """
        Evaluates Tier 1 daily action on unified alpha_d in [0.60, 1.00] without reshuffling calendar slots:
        - Red Alert (alpha_d < 0.75): Substitute hard/strength session with AE1 or halve easy volume
        - Amber Caution (0.75 <= alpha_d < 0.95): Scale interval/TSS load by alpha_d
        - Green Nominal (alpha_d >= 0.95): Execute as prescribed
        """
        if readiness_scalar < 0.75:
            # RED ALERT
            if scheduled_workout.is_hard_endurance or scheduled_workout.is_heavy_strength:
                action = "SUBSTITUTE_ACTIVE_RECOVERY"
                adj_dur = round(scheduled_workout.duration * 0.5, 0)
                adj_tss = round(scheduled_workout.aerobic_tss * 0.4, 0)
                adj_mech = round(scheduled_workout.mechanical_strain * 0.3, 0)
                adj_ans = round(scheduled_workout.ans_cost * 0.2, 0)
                reason = f"Red Alert (alpha={readiness_scalar:.2f} < 0.75): High autonomic or musculoskeletal fatigue. Replaced with AE1 Recovery."
            else:
                action = "REDUCE_VOLUME_50"
                adj_dur = round(scheduled_workout.duration * 0.5, 0)
                adj_tss = round(scheduled_workout.aerobic_tss * 0.5, 0)
                adj_mech = round(scheduled_workout.mechanical_strain * 0.5, 0)
                adj_ans = round(scheduled_workout.ans_cost * 0.5, 0)
                reason = f"Red Alert (alpha={readiness_scalar:.2f} < 0.75): Easy workout volume halved to protect vagal recovery."
        elif readiness_scalar < 0.95:
            # AMBER CAUTION
            action = "TRUNCATE_INTERVALS_25"
            adj_dur = scheduled_workout.duration
            adj_tss = round(scheduled_workout.aerobic_tss * readiness_scalar, 0)
            adj_mech = round(scheduled_workout.mechanical_strain * readiness_scalar, 0)
            adj_ans = round(scheduled_workout.ans_cost * readiness_scalar, 0)
            reason = f"Amber Caution (alpha={readiness_scalar:.2f}): Interval volume scaled by readiness factor."
        else:
            # GREEN NOMINAL
            action = "EXECUTE_AS_PRESCRIBED"
            adj_dur = scheduled_workout.duration
            adj_tss = scheduled_workout.aerobic_tss
            adj_mech = scheduled_workout.mechanical_strain
            adj_ans = scheduled_workout.ans_cost
            reason = "Green Nominal: Homeostasis nominal. Proceed with full workout."

        return {
            "status": action,
            "readiness_scalar": readiness_scalar,
            "reason": reason,
            "adjusted_duration": adj_dur,
            "adjusted_tss": adj_tss,
            "adjusted_mechanical_strain": adj_mech,
            "adjusted_ans_cost": adj_ans,
        }

    # -------------------------------------------------------------------------
    # HYBRID ATHLETE TIER 1 & TIER 2 EXTENSIONS (Wearables & Kalman Filter)
    # -------------------------------------------------------------------------
    @staticmethod
    def calculate_garmin_morning_readiness(
        rmssd_today: float,
        rmssd_baseline_mean: float,
        rmssd_baseline_std: float,
        rhr_today: float,
        rhr_baseline_mean: float,
        sleep_score: float,
        rhr_baseline_std: float = 3.0,
        muscle_soreness_1_to_10: Optional[float] = None,
        menstrual_phase: Optional[str] = None,
    ) -> float:
        """
        Computes unified morning readiness scalar alpha_d in [0.60, 1.00] (TASK-025, TASK-003)
        using Z-scores for nocturnal rMSSD and Resting Heart Rate (scaled by ``rhr_baseline_std``)
        plus sleep architecture and optional subjective soreness / luteal adjustment.
        """
        effective_rmssd_mean = rmssd_baseline_mean
        if menstrual_phase and menstrual_phase.lower() in ("luteal", "mid-luteal"):
            effective_rmssd_mean = rmssd_baseline_mean * 0.85

        z_hrv = (rmssd_today - effective_rmssd_mean) / max(rmssd_baseline_std, 1e-3)
        z_rhr = (rhr_today - rhr_baseline_mean) / max(rhr_baseline_std, 1.0)
        sleep_term = (sleep_score - 80.0) / 20.0
        soreness_term = -0.02 * max(0.0, float(muscle_soreness_1_to_10) - 3.0) if muscle_soreness_1_to_10 is not None else 0.0
        alpha = 1.00 + 0.08 * z_hrv - 0.05 * z_rhr + 0.04 * sleep_term + soreness_term
        return float(np.clip(alpha, 0.60, 1.00))

    @staticmethod
    def readiness_from_garmin_wellness(
        target_date: Optional[str] = None,
        wellness_dir: Optional[Path] = None,
        window_days: int = 28,
    ) -> WellnessSnapshot:
        """Loads Garmin wellness JSONs and returns a ``WellnessSnapshot`` with unified ``alpha_d``."""
        return compute_wellness_snapshot(
            target_date=target_date,
            wellness_dir=wellness_dir,
            window_days=window_days,
        )

    def evaluate_tier1_hybrid_action(
        self,
        readiness_alpha: float,
        scheduled_workout: CandidateWorkout
    ) -> Dict[str, Any]:
        """
        Applies Tier 1 operational auto-regulation across lifting and endurance (unified alpha_d in [0.60, 1.00]):
        - Green Zone (alpha >= 0.95): Prescribed working load.
        - Yellow Caution (0.75 <= alpha < 0.95): Scale working weights down (W_actual = alpha * W_plan).
        - Red Alert (alpha < 0.75): Convert heavy axial squats/deadlifts to mobility; endurance to Z1 active recovery.
        """
        flg = getattr(scheduled_workout, "flags", {}) or {}
        is_axial_heavy = flg.get("heavy_sq", 0) == 1 or flg.get("heavy_dl", 0) == 1
        sport = scheduled_workout.sport

        if readiness_alpha < 0.75:
            # RED PARASYMPATHETIC SUPPRESSION ZONE
            if sport == "Strength" and is_axial_heavy:
                action = "CONVERT_TO_MOBILITY_DECOMPRESSION"
                adj_dur = min(scheduled_workout.duration, 30.0)
                adj_tss = 8.0
                adj_axial = 5.0
                adj_neuro = 15.0
                reason = f"Red Alert (alpha={readiness_alpha:.2f}): Heavy axial lifts converted to decompression & mobility."
            elif scheduled_workout.is_hard_endurance:
                action = "CONVERT_TO_ZONE_1_RECOVERY"
                adj_dur = round(scheduled_workout.duration * 0.5, 0)
                adj_tss = round(scheduled_workout.aerobic_tss * 0.4, 0)
                adj_axial = round(scheduled_workout.axial_load * 0.4, 0)
                adj_neuro = round(scheduled_workout.neuromuscular_load * 0.3, 0)
                reason = f"Red Alert (alpha={readiness_alpha:.2f}): Threshold intervals replaced with Zone 1 active recovery."
            else:
                action = "REDUCE_VOLUME_50"
                adj_dur = round(scheduled_workout.duration * 0.5, 0)
                adj_tss = round(scheduled_workout.aerobic_tss * 0.5, 0)
                adj_axial = round(scheduled_workout.axial_load * 0.5, 0)
                adj_neuro = round(scheduled_workout.neuromuscular_load * 0.5, 0)
                reason = f"Red Alert (alpha={readiness_alpha:.2f}): Workout volume halved for autonomic restoration."
            load_factor = 0.0
        elif readiness_alpha < 0.95:
            # YELLOW CAUTION ZONE
            action = "SCALE_DOWN_WORKING_WEIGHTS"
            adj_dur = scheduled_workout.duration
            adj_tss = round(scheduled_workout.aerobic_tss * readiness_alpha, 0)
            adj_axial = round(scheduled_workout.axial_load * readiness_alpha, 0)
            adj_neuro = round(scheduled_workout.neuromuscular_load * readiness_alpha, 0)
            load_factor = round(readiness_alpha, 2)
            reason = f"Yellow Caution (alpha={readiness_alpha:.2f}): Barbell working weights scaled by {readiness_alpha:.2f}."
        else:
            # GREEN NOMINAL
            action = "EXECUTE_AS_PRESCRIBED"
            adj_dur = scheduled_workout.duration
            adj_tss = scheduled_workout.aerobic_tss
            adj_axial = scheduled_workout.axial_load
            adj_neuro = scheduled_workout.neuromuscular_load
            load_factor = 1.0
            reason = "Green Nominal: Homeostasis nominal. Execute prescribed barbell loads and intervals."

        return {
            "status": action,
            "readiness_alpha": readiness_alpha,
            "reason": reason,
            "load_factor": load_factor,
            "adjusted_duration": adj_dur,
            "adjusted_tss": adj_tss,
            "adjusted_axial_load": adj_axial,
            "adjusted_neuromuscular_load": adj_neuro,
        }

    @staticmethod
    def update_e1rm_kalman(
        e1rm_prev: float,
        p_prev: float,
        weight_lifted: float,
        reps_completed: int,
        logged_rir: float,
        vbt_velocity: Optional[float] = None,
        q_process_var: float = 1.0,
        r_meas_var: float = 4.0,
    ) -> Tuple[float, float, float]:
        """
        Updates athlete's estimated 1RM (e1RM) using Epley-RIR and optional VBT linear mapping
        via a 1D Kalman filter to isolate true strength progression from daily readiness noise.
        Formula: z_t = W * (1 + 0.0333 * (reps + rir))
        Returns: (updated_e1rm, updated_variance, single_session_measurement)
        """
        total_reps_capacity = float(reps_completed + logged_rir)
        z_meas = weight_lifted * (1.0 + 0.0333 * total_reps_capacity)

        # Time update (prediction)
        x_pred = e1rm_prev
        p_pred = p_prev + q_process_var

        # Measurement update (correction)
        k_gain = p_pred / (p_pred + r_meas_var)
        x_updated = x_pred + k_gain * (z_meas - x_pred)
        p_updated = (1.0 - k_gain) * p_pred

        return float(round(x_updated, 2)), float(round(p_updated, 3)), float(round(z_meas, 2))

    @staticmethod
    def evaluate_cp_retest_triggers(
        sport: str,
        current_week: int,
        last_test_week: int,
        rolling_decoupling_pct: Optional[float] = None,
        rolling_ef_change_pct: Optional[float] = None,
        consecutive_breakthroughs: int = 0,
        is_reentry_phase: bool = False,
        actuals_store: Optional[ActualsStore] = None,
        as_of_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Closed-Loop Critical Power Retesting & Recalibration Engine (ADR-011).

        Dual-trigger evaluation:
        1. Mesocycle synchronization (every 6-8 weeks during recovery deloads).
        2. Real-data telemetry triggers (from args or ``actuals_store``):
           - Aerobic decoupling (Pw:HR or Pa:HR) < 3.0% over steady Z2.
           - Efficiency Factor (EF) improvement >= 5.0% over 28 days.
           - Consecutive breakthrough completions (>=3) at low RPE.
        """
        sport = sport.lower().strip()
        weeks_since_test = current_week - last_test_week

        if actuals_store is not None and (rolling_decoupling_pct is None or rolling_ef_change_pct is None):
            telemetry = actuals_store.rolling_cp_telemetry(sport, as_of_date=as_of_date)
            if rolling_decoupling_pct is None:
                rolling_decoupling_pct = telemetry["rolling_decoupling_pct"]
            if rolling_ef_change_pct is None:
                rolling_ef_change_pct = telemetry["rolling_ef_change_pct"]

        # 1. Re-entry Orthopedic & Biomechanical Safety Guard
        if is_reentry_phase:
            if sport in ("bike", "cycling") and current_week <= 4:
                return {
                    "retest_recommended": False,
                    "action": "REENTRY_GUARD_LOCKED",
                    "reason": (
                        f"Re-entry week {current_week} <= 4 for cycling. High risk of patellar/lumbar strain. "
                        f"Lock baseline CP (150W) and prioritize neuromuscular/cadence efficiency."
                    ),
                    "suggested_protocol": None,
                }
            if sport in ("run", "running") and current_week <= 6:
                return {
                    "retest_recommended": False,
                    "action": "REENTRY_GUARD_LOCKED",
                    "reason": (
                        f"Re-entry week {current_week} <= 6 for running. Tendon/bone matrix (tau=120d) requires "
                        f"progressive loading. All-out 3m/12m test prohibited to prevent Achilles/bone stress injury."
                    ),
                    "suggested_protocol": None,
                }

        # 2. Telemetry-Driven Adaptation Triggers (Early upward shift)
        decoupling_low = rolling_decoupling_pct is not None and rolling_decoupling_pct < 3.0
        ef_up = rolling_ef_change_pct is not None and rolling_ef_change_pct >= 5.0
        intervals_easy = consecutive_breakthroughs >= 3

        adaptation_signals = sum([bool(decoupling_low), bool(ef_up), bool(intervals_easy)])

        if weeks_since_test >= 4 and adaptation_signals >= 2:
            reasons = []
            if decoupling_low:
                reasons.append(f"Cardiac decoupling suppressed ({rolling_decoupling_pct:.1f}% < 3.0%)")
            if ef_up:
                reasons.append(f"Efficiency Factor climbed +{rolling_ef_change_pct:.1f}%")
            if intervals_easy:
                reasons.append(f"{consecutive_breakthroughs} consecutive breakthrough sessions completed easily")

            return {
                "retest_recommended": True,
                "action": "DATA_DRIVEN_RETEST_TRIGGERED",
                "weeks_since_test": weeks_since_test,
                "reason": f"Telemetry indicates significant aerobic expansion: {'; '.join(reasons)}.",
                "suggested_protocol": "Two-Point CP Test (P3 180s + P12 720s) in upcoming recovery week",
                "auto_bump_candidate_watts": 5.0,
                "rolling_decoupling_pct": rolling_decoupling_pct,
                "rolling_ef_change_pct": rolling_ef_change_pct,
            }

        # 3. Scheduled Mesocycle Horizon Trigger (6 to 8 weeks)
        if weeks_since_test >= 8:
            return {
                "retest_recommended": True,
                "action": "CALENDAR_HORIZON_RETEST_DUE",
                "weeks_since_test": weeks_since_test,
                "reason": (
                    f"{weeks_since_test} weeks elapsed since last CP calibration. Mesocycle block complete; "
                    f"schedule Two-Point CP test during recovery deload week to update 80/20 zones."
                ),
                "suggested_protocol": "Two-Point CP Test (P3 180s + P12 720s)",
                "auto_bump_candidate_watts": None,
                "rolling_decoupling_pct": rolling_decoupling_pct,
                "rolling_ef_change_pct": rolling_ef_change_pct,
            }

        # 4. Nominal Status
        return {
            "retest_recommended": False,
            "action": "NOMINAL_ZONE_MAINTENANCE",
            "weeks_since_test": weeks_since_test,
            "reason": (
                f"{weeks_since_test} weeks since last test. Current zones are physiologically active and protective. "
                f"Continue 80/20 volume accumulation without premature retesting."
            ),
            "suggested_protocol": None,
            "rolling_decoupling_pct": rolling_decoupling_pct,
            "rolling_ef_change_pct": rolling_ef_change_pct,
        }

    @classmethod
    def evaluate_cp_retest_from_actuals(
        cls,
        store: ActualsStore,
        sport: str,
        current_week: int,
        last_test_week: int,
        *,
        as_of_date: Optional[str] = None,
        consecutive_breakthroughs: int = 0,
        is_reentry_phase: bool = False,
    ) -> Dict[str, Any]:
        """Convenience wrapper wiring ``ActualsStore`` decoupling/EF telemetry into ``evaluate_cp_retest_triggers``."""
        return cls.evaluate_cp_retest_triggers(
            sport=sport,
            current_week=current_week,
            last_test_week=last_test_week,
            consecutive_breakthroughs=consecutive_breakthroughs,
            is_reentry_phase=is_reentry_phase,
            actuals_store=store,
            as_of_date=as_of_date,
        )

    @staticmethod
    def configure_hybrid_mesocycle_phase(
        phase_name: Union[Phase, str, None] = None,
        week_in_cycle: int = 1,
        base_tss: float = 610.0,
        progression_model: str = "texas_method",
    ) -> MesoCycleTargetsAndConstraints:
        """
        Tier 3 Mesocycle Wave Alignment (Synchronizing 3:1 Triathlon & Barbell Blocks):
        - Week 1 (Accumulation / Build 1): 100% Baseline TSS (610 TSS), Triples (1x3 @ 90%) or 5/3/1 Wk 1
        - Week 2 (Intensification / Build 2): 106% Baseline TSS (646.6 TSS), Doubles (2x2 @ 93%) or 5/3/1 Wk 2
        - Week 3 (Peak Overload / Build 3): 112% Baseline TSS (683.2 TSS), Singles (5x1 @ 96%) or 5/3/1 Wk 3
        - Week 4 (Synchronized Deload): 60% Baseline TSS (366 TSS), -40% endurance TSS, -50% strength sets,
          high intensity (>=85% 1RM) maintained at low reps to shed fatigue without detraining.

        ``week_in_cycle`` selects the wave week. An explicit ``Phase`` (or a label ``Phase.parse`` resolves)
        overrides it for the two unambiguous cases, ``RECOVERY`` -> week 4 and ``OVERLOAD`` -> week 3; free text that
        names no phase (``"Mesocycle Week 2"``) is ignored (TASK-023: no substring matching).
        """
        w = max(1, min(4, week_in_cycle))
        phase = Phase.try_parse(phase_name)
        if phase is Phase.RECOVERY:
            w = 4
        elif phase is Phase.OVERLOAD:
            w = 3

        if w == 1:
            # Week 1: 100% baseline TSS
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=base_tss,
                nominal_weekly_duration=640.0,
                target_sport_tss={"Swim": 100.0, "Bike": 260.0, "Run": 198.0, "Strength": 52.0},
                target_movement_sets={"Anterior_Chain": 10.0, "Posterior_Chain": 10.0, "Push": 10.0, "Pull": 10.0},
                target_zone_pcts={1: 0.25, 2: 0.55, 3: 0.12, 4: 0.06, 5: 0.02},
                required_heavy_strength_sessions=2,
                min_barbell_set_share=0.60,
                max_daily_axial_load=120.0,
                max_weekly_axial_load=320.0,
                w_durability=20.0,
            )
        elif w == 2:
            # Week 2: 106% baseline TSS (+6%)
            scaled_tss = round(base_tss * 1.06, 1)
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=scaled_tss,
                nominal_weekly_duration=675.0,
                target_sport_tss={"Swim": round(100.0 * 1.06, 1), "Bike": round(260.0 * 1.06, 1), "Run": round(198.0 * 1.06, 1), "Strength": 52.0},
                target_movement_sets={"Anterior_Chain": 10.0, "Posterior_Chain": 10.0, "Push": 10.0, "Pull": 10.0},
                target_zone_pcts={1: 0.22, 2: 0.54, 3: 0.15, 4: 0.07, 5: 0.02},
                required_heavy_strength_sessions=2,
                min_barbell_set_share=0.60,
                max_daily_axial_load=120.0,
                max_weekly_axial_load=320.0,
                w_durability=30.0,
            )
        elif w == 3:
            # Week 3: 112% baseline TSS (+12% peak)
            scaled_tss = round(base_tss * 1.12, 1)
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=scaled_tss,
                nominal_weekly_duration=710.0,
                target_sport_tss={"Swim": round(100.0 * 1.12, 1), "Bike": round(260.0 * 1.12, 1), "Run": round(198.0 * 1.12, 1), "Strength": 52.0},
                target_movement_sets={"Anterior_Chain": 10.0, "Posterior_Chain": 10.0, "Push": 10.0, "Pull": 10.0},
                target_zone_pcts={1: 0.20, 2: 0.54, 3: 0.17, 4: 0.07, 5: 0.02},
                required_heavy_strength_sessions=2,
                min_barbell_set_share=0.60,
                max_daily_axial_load=120.0,
                max_weekly_axial_load=320.0,
                w_durability=40.0,
            )
        else:
            # Week 4: Synchronized 3:1 Supercompensation Deload (60% baseline TSS, 50% strength sets)
            scaled_tss = round(base_tss * 0.60, 1)
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=scaled_tss,
                nominal_weekly_duration=400.0,
                target_sport_tss={"Swim": round(100.0 * 0.60, 1), "Bike": round(260.0 * 0.60, 1), "Run": round(198.0 * 0.60, 1), "Strength": 26.0},
                target_movement_sets={"Anterior_Chain": 5.0, "Posterior_Chain": 5.0, "Push": 5.0, "Pull": 5.0},
                target_zone_pcts={1: 0.40, 2: 0.55, 3: 0.03, 4: 0.02, 5: 0.0},
                required_heavy_strength_sessions=1,
                min_barbell_set_share=0.60,
                max_daily_axial_load=80.0,
                max_weekly_axial_load=180.0,
                w_durability=0.0,
            )

    # -------------------------------------------------------------------------
    # TIER 2: WEEKLY RECEDING-HORIZON UPDATE
    # -------------------------------------------------------------------------
    def process_weekly_execution_and_recalibrate(
        self,
        weekly_daily_records: List[Dict[str, float]],
        base_meso_config: MesoCycleTargetsAndConstraints
    ) -> MesoCycleTargetsAndConstraints:
        """
        Ingests realized daily logs across Mon..Sun, updates PMC, ODI, and ACWR,
        and dynamically tightens upcoming weekly run strain ceiling if decoupled.

        Since TASK-018 (ADR-019) the planned running ACWR is enforced inside each week's MILP, so this is the
        backstop for REALIZED (actuals) data, where execution can deviate from a plan that satisfied the rows.
        """
        for r in weekly_daily_records:
            self.state.step_day(
                daily_aerobic_tss=r.get("tss", 0.0),
                daily_run_mech=r.get("run_mech", 0.0),
                daily_bike_tss=r.get("bike_tss", 0.0),
                daily_run_tss=r.get("run_tss", 0.0),
                daily_swim_tss=r.get("swim_tss", 0.0),
            )

        updated_config = copy.deepcopy(base_meso_config)  # never mutate the caller's config (TASK-013)
        odi = self.state.orthopedic_decoupling_index
        acwr = self.state.running_mechanical_acwr

        # If chassis is decoupled (run-strain ODI > 1.35, TASK-022) or in Danger Zone (ACWR > 1.30):
        # Dynamically scale down weekly run mechanical strain ceiling. ODI is a ratio of two run-strain EWMAs, so a
        # lower ceiling lowers the fast EWMA first and ODI falls (right-sign feedback).
        if odi > 1.35 or acwr > 1.30:
            scale_factor = min(1.35 / odi, 1.30 / acwr)
            new_run_strain_cap = round(updated_config.max_weekly_run_mech_strain * scale_factor, 1)
            updated_config.max_weekly_run_mech_strain = max(new_run_strain_cap, 150.0)
            # Rebalance Bike-Run TSS split toward non-impact cycling
            updated_config.target_bike_run_tss_splits = {"Bike": 0.70, "Run": 0.30}

        return updated_config

    def advance_state_from_actuals(
        self,
        store: ActualsStore,
        start_date: str,
        end_date: str,
    ) -> AthletePhysiologicalState:
        """Advances ``self.state`` day-by-day over ``[start_date, end_date]`` using stored actuals (TASK-025)."""
        return store.advance_state(self.state, start_date, end_date)

    def reoptimize_remaining_week(
        self,
        library: Sequence[CandidateWorkout],
        config: MesoCycleTargetsAndConstraints,
        today_day_idx: int,
        completed_days: Dict[int, Sequence[Any]],
        today_readiness_alpha: Optional[float] = None,
        carry_in: Optional[Any] = None,
        k_plans: int = 1,
        time_limit: float = 10.0,
    ) -> List[Dict[str, Any]]:
        """Intra-week receding-horizon re-solve (TASK-025, TASK-003).

        Fixes completed days ``d < today_day_idx`` to the realized workouts in
        ``completed_days``, optionally scales/protects ``today_day_idx`` from
        ``today_readiness_alpha`` in ``[0.60, 1.00]``, and re-optimizes the
        remaining days ``d >= today_day_idx`` under all Tier-0/1/2 constraints.
        """
        from triplan.solver.scheduler import TriathlonMILPScheduler

        if not (0 <= today_day_idx <= 6):
            raise ValueError(f"today_day_idx must be in 0..6, got {today_day_idx}")

        fixed = {d: list(completed_days.get(d, [])) for d in range(today_day_idx)}
        updated_cfg = copy.deepcopy(config)
        disallowed_hard: List[int] = []

        if today_readiness_alpha is not None:
            alpha = float(np.clip(today_readiness_alpha, 0.60, 1.00))
            if alpha < 0.75:
                disallowed_hard.append(today_day_idx)
                updated_cfg.daily_time_caps[today_day_idx] = round(
                    float(updated_cfg.daily_time_caps[today_day_idx]) * 0.50, 1
                )
            elif alpha < 0.95:
                updated_cfg.daily_time_caps[today_day_idx] = round(
                    float(updated_cfg.daily_time_caps[today_day_idx]) * alpha, 1
                )

        scheduler = TriathlonMILPScheduler(
            list(library),
            updated_cfg,
            carry_in=carry_in,
            fixed_days=fixed if fixed else None,
            disallowed_hard_days=disallowed_hard if disallowed_hard else None,
        )
        return scheduler.solve_top_k_plans(k_plans=k_plans, time_limit=time_limit)

    # -------------------------------------------------------------------------
    # TIER 3: MESOCYCLE PERIODIZATION PROGRESSION
    # -------------------------------------------------------------------------
    @staticmethod
    def configure_mesocycle_phase(
        phase_name: Union[Phase, str],
        base_tss: float = 540.0,
        race_distance: str = "70.3"
    ) -> MesoCycleTargetsAndConstraints:
        """
        Generates phase-specific periodization targets for a ``Phase`` (TASK-023: explicit enum, no substring
        matching; a free-text label is resolved by ``Phase.parse`` and an unknown one raises):
        - BASE: Polarized TID (80/20), 2 Heavy Strength sessions, low durability weight
        - BUILD (Build 1, Step Wk 1): Pyramidal TID, 1 SM Strength, high durability weight
        - OVERLOAD (Build 2, Step Wk 2): Peak Pyramidal (+8% TSS), 1 SM Strength, max durability weight
        - RECOVERY (Step Wk 3): Restoration TID (-35% TSS), 0 Strength, 0 durability weight
        - TAPER and RACE (Peak): Sharpening TID, reduced volume, race rehearsal, 0 Strength. RACE used to fall through
          to the Build 1 targets (its label matched no substring); it now shares the taper targets.
        """
        phase = Phase.parse(phase_name)
        dist = race_distance.lower().strip()

        if phase is Phase.BASE:
            # Base Phase: Polarized TID, 2 Heavy Strength
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=base_tss,
                nominal_weekly_duration=620.0,
                target_zone_pcts={1: 0.25, 2: 0.55, 3: 0.04, 4: 0.10, 5: 0.06},
                target_sport_duration_splits={"Swim": 0.15, "Bike": 0.45, "Run": 0.32, "Strength": 0.08},
                target_bike_run_tss_splits={"Bike": 0.60, "Run": 0.40},
                required_heavy_strength_sessions=2,
                w_durability=10.0,
            )
        elif phase is Phase.OVERLOAD:
            # Build 2: Peak Pyramidal (+8% TSS), 1 Strength, maximal durability weight
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=round(base_tss * 1.08, 0),
                nominal_weekly_duration=680.0,
                target_zone_pcts={1: 0.22, 2: 0.53, 3: 0.18, 4: 0.06, 5: 0.01},
                target_sport_duration_splits={"Swim": 0.15, "Bike": 0.47, "Run": 0.33, "Strength": 0.05},
                target_bike_run_tss_splits={"Bike": 0.62, "Run": 0.38},
                required_heavy_strength_sessions=1,
                w_durability=35.0,
            )
        elif phase is Phase.RECOVERY:
            # Recovery: -35% TSS, 0 Strength, low high-intensity
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=round(base_tss * 0.65, 0),
                nominal_weekly_duration=420.0,
                target_zone_pcts={1: 0.45, 2: 0.55, 3: 0.0, 4: 0.0, 5: 0.0},
                target_sport_duration_splits={"Swim": 0.18, "Bike": 0.45, "Run": 0.37, "Strength": 0.0},
                target_bike_run_tss_splits={"Bike": 0.60, "Run": 0.40},
                required_heavy_strength_sessions=0,
                sport_freq_bounds={"Swim": (2, 2), "Bike": (2, 3), "Run": (3, 4), "Strength": (0, 0)},
                w_durability=0.0,
            )
        elif phase in (Phase.TAPER, Phase.RACE):
            # Fast-decay exponential taper: maintain intensity frequency, reduce volume
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=round(base_tss * 0.55, 0),
                nominal_weekly_duration=360.0,
                target_zone_pcts={1: 0.30, 2: 0.50, 3: 0.10, 4: 0.07, 5: 0.03},
                target_sport_duration_splits={"Swim": 0.20, "Bike": 0.45, "Run": 0.35, "Strength": 0.0},
                target_bike_run_tss_splits={"Bike": 0.60, "Run": 0.40},
                required_heavy_strength_sessions=0,
                sport_freq_bounds={"Swim": (2, 2), "Bike": (2, 3), "Run": (3, 3), "Strength": (0, 0)},
                w_durability=5.0,
            )
        else:
            # Phase.BUILD (Build 1): Pyramidal TID, 1 SM Strength
            return MesoCycleTargetsAndConstraints(
                target_weekly_tss=base_tss,
                nominal_weekly_duration=640.0,
                target_zone_pcts={1: 0.25, 2: 0.55, 3: 0.14, 4: 0.05, 5: 0.01},
                target_sport_duration_splits={"Swim": 0.15, "Bike": 0.45, "Run": 0.33, "Strength": 0.07},
                target_bike_run_tss_splits={"Bike": 0.60, "Run": 0.40},
                required_heavy_strength_sessions=1,
                w_durability=25.0,
            )

