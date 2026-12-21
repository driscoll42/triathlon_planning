"""FIT stream/lap extraction, planned-workout matching and per-session diagnostics (PRD-003).

Split from the former single-file ``triplan.io.workout_review`` (TASK-090); behaviour unchanged.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import fitparse
import numpy as np
import pandas as pd

from triplan.io.fit_ingest import (
    _safe_float,
    is_dev_field,
    parse_fit_file,
)
from triplan.paths import DATA_DIR, TRAINING_PLANS_DIR
from triplan.physiology.athlete_profile import (
    CURRENT_ATHLETE,
)
from triplan.physiology.load_model import ZONES7

_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _round_opt(val: Optional[float], digits: int = 2) -> Optional[float]:
    if val is None:
        return None
    return round(float(val), digits)


def _split_half_stats(
    values: Sequence[Optional[float]],
    *,
    min_samples: int = 6,
    positive_only: bool = False,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Return ``(first_half_mean, second_half_mean, pct_change)`` for a sample stream."""
    clean = [
        float(v)
        for v in values
        if v is not None and (not positive_only or float(v) > 0.0)
    ]
    if len(clean) < min_samples:
        return None, None, None
    mid = len(clean) // 2
    first = float(np.mean(clean[:mid]))
    second = float(np.mean(clean[mid:]))
    pct = ((second - first) / first) * 100.0 if first > 0 else None
    return _round_opt(first, 2), _round_opt(second, 2), _round_opt(pct, 2)


def _extract_stream_and_laps(
    file_path: Path,
    sport: str,
) -> Dict[str, Any]:
    """Extract within-session streams & lap/length splits without altering ``parse_fit_file``."""
    fit: Any = fitparse.FitFile(str(file_path))  # fitparse ships no type stubs; messages are Data|Definition unions

    # Pool swim length-level half-splits (active lengths only, drills excluded from SWOLF/SR)
    swim_lengths: List[Dict[str, Optional[float]]] = []
    pool_len: Optional[float] = None
    for msg in fit.get_messages("session"):
        pool_len = _safe_float(msg.get_values().get("pool_length"))
        break

    if sport == "Swim":
        for lmsg in fit.get_messages("length"):
            lv = lmsg.get_values()
            ltype = str(lv.get("length_type") or "").lower()
            if ltype != "active":
                continue
            stroke = str(lv.get("swim_stroke") or "").lower()
            event = str(lv.get("event") or "").lower()
            is_drill = (stroke == "drill") or (event == "drill")
            ldur = _safe_float(lv.get("total_timer_time"))
            if ldur is None:
                ldur = _safe_float(lv.get("total_elapsed_time"))
            strokes = _safe_float(lv.get("total_strokes"))
            pace_100 = (
                (ldur / pool_len) * 100.0
                if (ldur is not None and ldur > 0 and pool_len is not None and pool_len > 0)
                else None
            )
            swolf = (
                (ldur + strokes)
                if (not is_drill and ldur is not None and ldur > 0 and strokes is not None and strokes > 0)
                else None
            )
            sr = (
                (strokes / (ldur / 60.0))
                if (not is_drill and ldur is not None and ldur > 0 and strokes is not None and strokes > 0)
                else None
            )
            swim_lengths.append(
                {
                    "dur_sec": ldur,
                    "pace_100_sec": pace_100,
                    "swolf": swolf,
                    "stroke_rate": sr,
                    "is_drill": 1.0 if is_drill else 0.0,
                }
            )

    # Record streams (respecting HEUR-005 Stryd CIQ Power only for Run)
    powers: List[Optional[float]] = []
    cadences: List[Optional[float]] = []
    lss_vals: List[Optional[float]] = []
    form_powers: List[Optional[float]] = []
    speeds: List[Optional[float]] = []
    hrs: List[Optional[float]] = []

    for rmsg in fit.get_messages("record"):
        native_pwr: Optional[float] = None
        stryd_pwr: Optional[float] = None
        cad: Optional[float] = None
        lss: Optional[float] = None
        fpwr: Optional[float] = None
        spd: Optional[float] = None
        hr: Optional[float] = None

        for fld in rmsg.fields:
            fname = fld.name
            val = fld.value
            dev = is_dev_field(fld)
            if fname == "heart_rate" and not dev:
                fv = _safe_float(val)
                if fv is not None and fv > 0:
                    hr = fv
            elif fname == "cadence" and not dev:
                cad = _safe_float(val)
            elif fname in ("enhanced_speed", "speed") and not dev and spd is None:
                fv = _safe_float(val)
                if fv is not None and fv >= 0:
                    spd = fv
            elif fname == "power" and not dev:
                native_pwr = _safe_float(val)
            elif dev and fname == "Power":
                stryd_pwr = _safe_float(val)
            elif dev and fname == "Form Power":
                fpwr = _safe_float(val)
            elif dev and fname == "Leg Spring Stiffness":
                lss = _safe_float(val)

        if sport == "Run":
            powers.append(stryd_pwr)
        elif sport == "Bike":
            powers.append(native_pwr)
        else:
            powers.append(None)

        cadences.append(cad)
        lss_vals.append(lss)
        form_powers.append(fpwr)
        speeds.append(spd)
        hrs.append(hr)

    # Lap summaries (capped to 25 entries for compact context)
    laps: List[Dict[str, Any]] = []
    for idx, lap_msg in enumerate(fit.get_messages("lap"), start=1):
        if idx > 25:
            break
        lv = lap_msg.get_values()
        lap_entry: Dict[str, Any] = {
            "lap": idx,
            "duration_sec": _round_opt(_safe_float(lv.get("total_timer_time")) or _safe_float(lv.get("total_elapsed_time")), 1),
            "distance_m": _round_opt(_safe_float(lv.get("total_distance")), 1),
            "avg_hr": _round_opt(_safe_float(lv.get("avg_heart_rate")), 1),
            "avg_cadence": _round_opt(_safe_float(lv.get("avg_cadence")), 1),
        }
        if sport == "Bike":
            lap_entry["avg_power"] = _round_opt(_safe_float(lv.get("avg_power")), 1)
            lap_entry["normalized_power"] = _round_opt(_safe_float(lv.get("normalized_power")), 1)
        laps.append(lap_entry)

    return {
        "powers": powers,
        "cadences": cadences,
        "lss_vals": lss_vals,
        "form_powers": form_powers,
        "speeds": speeds,
        "hrs": hrs,
        "swim_lengths": swim_lengths,
        "laps": laps,
    }


def match_planned_workout(
    *,
    sport: Optional[str] = None,
    workout_code: Optional[str] = None,
    activity_date: Optional[str] = None,
    plan_csv: Optional[Union[str, Path]] = None,
    library_csv: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Lookup planned workout metadata from ``workout_library.csv`` or ``training_plans/*.csv``."""
    lib_path = Path(library_csv) if library_csv is not None else DATA_DIR / "workout_library.csv"
    plan_matches: List[Dict[str, Any]] = []

    if plan_csv is not None:
        p_path = Path(plan_csv)
        if p_path.exists():
            df_p = pd.read_csv(p_path)
            if workout_code and "Code" in df_p.columns:
                sub = df_p[df_p["Code"].astype(str) == str(workout_code)]
                if not sub.empty:
                    plan_matches.append(sub.iloc[0].to_dict())
            elif workout_code and "workout_code" in df_p.columns:
                sub = df_p[df_p["workout_code"].astype(str) == str(workout_code)]
                if not sub.empty:
                    plan_matches.append(sub.iloc[0].to_dict())
    elif workout_code:
        # Search standard daily plans in training_plans/ for matching Code
        for cand_name in ("level0_hybrid_20w_daily.csv", "optimized_olympic_16w_daily.csv", "plans_daily.csv"):
            p_path = TRAINING_PLANS_DIR / cand_name
            if not p_path.exists():
                continue
            df_p = pd.read_csv(p_path)
            col = "Code" if "Code" in df_p.columns else ("workout_code" if "workout_code" in df_p.columns else None)
            if col is None:
                continue
            sub = df_p[df_p[col].astype(str) == str(workout_code)]
            if not sub.empty:
                row = sub.iloc[0].to_dict()
                row["_plan_source"] = cand_name
                plan_matches.append(row)
                break

    lib_row: Optional[Dict[str, Any]] = None
    if workout_code and lib_path.exists():
        df_lib = pd.read_csv(lib_path)
        sub_lib = df_lib[df_lib["code"].astype(str) == str(workout_code)]
        if not sub_lib.empty:
            lib_row = sub_lib.iloc[0].to_dict()

    if not plan_matches and lib_row is None:
        return None

    matched = plan_matches[0] if plan_matches else {}
    out: Dict[str, Any] = {
        "code": workout_code or matched.get("Code") or matched.get("workout_code"),
        "sport": (lib_row or matched).get("sport") or (lib_row or matched).get("Sport") or sport,
        "duration_min": _safe_float((lib_row or matched).get("duration_min") or matched.get("Duration_min") or matched.get("Duration")),
        "tss": _safe_float((lib_row or matched).get("tss") or matched.get("TSS")),
        "intensity_factor": _safe_float((lib_row or matched).get("intensity_factor")),
        "intensity_label": matched.get("Intensity"),
        "description": (lib_row or matched).get("description") or matched.get("Description"),
        "source": matched.get("_plan_source") or ("workout_library.csv" if lib_row else None),
        "activity_date": activity_date,
    }
    return out


def analyze_fit_diagnostics(
    file_path: Union[str, Path],
    *,
    run_cp: Optional[float] = None,
    bike_cp: Optional[float] = None,
    swim_css: Optional[float] = None,
    mass_kg: Optional[float] = None,
    planned_code: Optional[str] = None,
    plan_csv: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Parse a single ``.fit`` file and return deterministic coaching & invariant diagnostics."""
    path = Path(file_path)
    r_cp = float(run_cp if run_cp is not None else CURRENT_ATHLETE.run_cp)
    b_cp = float(bike_cp if bike_cp is not None else CURRENT_ATHLETE.bike_cp)
    s_css = float(swim_css if swim_css is not None else CURRENT_ATHLETE.swim_css)

    parsed = parse_fit_file(path, run_cp=r_cp, bike_cp=b_cp, swim_css=s_css)
    if not parsed.ok:
        return {
            "file": str(path),
            "ok": False,
            "parse_error": parsed.parse_error,
        }

    streams = _extract_stream_and_laps(path, parsed.sport)
    missing_streams: List[str] = []

    z_total = sum(parsed.zones7_min.values())
    low_min = parsed.zones7_min.get("Z1", 0.0) + parsed.zones7_min.get("Z2", 0.0)
    zx_zy_min = parsed.zones7_min.get("ZX", 0.0) + parsed.zones7_min.get("ZY", 0.0)
    mod_high_min = (
        parsed.zones7_min.get("Z3", 0.0)
        + parsed.zones7_min.get("ZY", 0.0)
        + parsed.zones7_min.get("Z4", 0.0)
        + parsed.zones7_min.get("Z5", 0.0)
    )

    sport_diag: Dict[str, Any] = {}
    if parsed.sport == "Run":
        if not parsed.has_stryd_power:
            missing_streams.append("stryd_ciq_power")
        if parsed.avg_hr is None:
            missing_streams.append("heart_rate")
        if parsed.avg_leg_spring_stiffness is None:
            missing_streams.append("leg_spring_stiffness")
        if parsed.avg_form_power is None:
            missing_streams.append("form_power")

        fp_ratio = (
            parsed.avg_form_power / parsed.avg_power
            if (parsed.avg_form_power is not None and parsed.avg_power and parsed.avg_power > 0)
            else None
        )
        lss_1, lss_2, lss_chg = _split_half_stats(streams["lss_vals"], positive_only=True)
        cad_1, cad_2, cad_chg = _split_half_stats(streams["cadences"], positive_only=True)
        pwr_1, pwr_2, pwr_chg = _split_half_stats(streams["powers"], positive_only=True)

        valid_speeds = [s for s in streams["speeds"] if s is not None and s > 0.5]
        avg_speed_mps = float(np.mean(valid_speeds)) if valid_speeds else None
        ecor = (
            parsed.avg_power / (avg_speed_mps * float(mass_kg))
            if (mass_kg and mass_kg > 0 and avg_speed_mps and avg_speed_mps > 0 and parsed.avg_power)
            else None
        )
        sport_diag = {
            "has_stryd_power": parsed.has_stryd_power,
            "native_run_power_present_ignored": parsed.has_native_run_power,
            "is_treadmill": parsed.is_treadmill,
            "avg_air_power_w": _round_opt(parsed.avg_air_power, 1),
            "avg_form_power_w": _round_opt(parsed.avg_form_power, 1),
            "form_power_ratio": _round_opt(fp_ratio, 3),
            "avg_lss_kn_m": _round_opt(parsed.avg_leg_spring_stiffness, 2),
            "lss_first_half": lss_1,
            "lss_second_half": lss_2,
            "lss_change_pct": lss_chg,
            "power_first_half_w": pwr_1,
            "power_second_half_w": pwr_2,
            "power_change_pct": pwr_chg,
            "avg_cadence_spm": _round_opt(parsed.avg_cadence, 1),
            "cadence_first_half": cad_1,
            "cadence_second_half": cad_2,
            "cadence_change_pct": cad_chg,
            "avg_speed_mps": _round_opt(avg_speed_mps, 3),
            "ecor_w_per_kg_mps": _round_opt(ecor, 3),
        }

    elif parsed.sport == "Bike":
        valid_pwrs = [p for p in streams["powers"] if p is not None]
        if not valid_pwrs:
            missing_streams.append("power")
        if parsed.avg_hr is None:
            missing_streams.append("heart_rate")

        vi = (
            parsed.normalized_power / parsed.avg_power
            if (parsed.normalized_power is not None and parsed.avg_power and parsed.avg_power > 0)
            else None
        )
        zero_pwr_pct = (
            (sum(1 for p in valid_pwrs if p == 0.0) / len(valid_pwrs)) * 100.0
            if valid_pwrs
            else None
        )
        pwr_1, pwr_2, pwr_chg = _split_half_stats(streams["powers"], positive_only=False)
        cad_1, cad_2, cad_chg = _split_half_stats(streams["cadences"], positive_only=True)
        is_indoor = (parsed.sub_sport or "").lower() in ("virtual_activity", "indoor_cycling", "trainer") or (
            parsed.distance_m == 0.0 and parsed.duration_sec > 300
        )
        sport_diag = {
            "variability_index": _round_opt(vi, 3),
            "zero_power_pct": _round_opt(zero_pwr_pct, 1),
            "power_first_half_w": pwr_1,
            "power_second_half_w": pwr_2,
            "power_change_pct": pwr_chg,
            "avg_cadence_rpm": _round_opt(parsed.avg_cadence, 1),
            "cadence_first_half": cad_1,
            "cadence_second_half": cad_2,
            "cadence_change_pct": cad_chg,
            "positional_context": (
                "indoor_neo2t_aero_baseline"
                if is_indoor
                else f"outdoor_edge530_aero_vs_hoods_delta_{CURRENT_ATHLETE.aero_position_watts_delta:.0f}W"
            ),
            "neo2t_lr_balance_ignored": True,
        }

    elif parsed.sport == "Swim":
        slens = streams["swim_lengths"]
        if not slens:
            missing_streams.append("pool_length_records")
        pace_100 = (
            (parsed.duration_sec / (parsed.distance_m / 100.0))
            if (parsed.duration_sec > 0 and parsed.distance_m > 0)
            else None
        )
        css_pace_100 = (100.0 / (s_css / 60.0)) if s_css > 0 else None
        pace_1, pace_2, pace_chg = _split_half_stats([x["pace_100_sec"] for x in slens], positive_only=True)
        sw_1, sw_2, sw_chg = _split_half_stats([x["swolf"] for x in slens], positive_only=True)
        sr_1, sr_2, sr_chg = _split_half_stats([x["stroke_rate"] for x in slens], positive_only=True)
        rest_sec = max(0.0, parsed.elapsed_sec - parsed.duration_sec) if parsed.elapsed_sec > 0 else None
        sport_diag = {
            "active_lengths": parsed.active_lengths,
            "rest_lengths": parsed.rest_lengths,
            "drill_lengths": parsed.drill_lengths,
            "active_duration_min": _round_opt(parsed.duration_sec / 60.0, 2),
            "rest_duration_min": _round_opt(rest_sec / 60.0, 2) if rest_sec is not None else None,
            "active_ratio": _round_opt(parsed.duration_sec / parsed.elapsed_sec, 3) if parsed.elapsed_sec > 0 else None,
            "pace_per_100m_sec": _round_opt(pace_100, 2),
            "css_pace_per_100m_sec": _round_opt(css_pace_100, 2),
            "pace_first_half_sec": pace_1,
            "pace_second_half_sec": pace_2,
            "pace_change_pct": pace_chg,
            "avg_swolf": _round_opt(parsed.avg_swolf, 2),
            "swolf_first_half": sw_1,
            "swolf_second_half": sw_2,
            "swolf_change_pct": sw_chg,
            "avg_stroke_rate": _round_opt(parsed.avg_stroke_rate, 1),
            "stroke_rate_first_half": sr_1,
            "stroke_rate_second_half": sr_2,
            "stroke_rate_change_pct": sr_chg,
        }

    act_date = parsed.start_time.date().isoformat() if parsed.start_time else None
    planned = match_planned_workout(
        sport=parsed.sport,
        workout_code=planned_code,
        activity_date=act_date,
        plan_csv=plan_csv,
    )
    planned_comparison: Optional[Dict[str, Any]] = None
    moderate_rut_flag = False
    if (
        parsed.intensity_factor is not None
        and parsed.intensity_factor > 0.78
        and planned
        and str(planned.get("intensity_label") or "").upper() == "EASY"
    ):
        moderate_rut_flag = True
    if planned is not None:
        dur_min = parsed.duration_sec / 60.0
        p_dur = planned.get("duration_min")
        p_tss = planned.get("tss")
        p_if = planned.get("intensity_factor")
        planned_comparison = {
            "planned": planned,
            "duration_err_pct": _round_opt(((dur_min - p_dur) / p_dur) * 100.0, 1) if p_dur else None,
            "tss_err_pct": _round_opt(((parsed.tss - p_tss) / p_tss) * 100.0, 1) if (p_tss and parsed.tss is not None) else None,
            "if_err_pct": _round_opt(((parsed.intensity_factor - p_if) / p_if) * 100.0, 1)
            if (p_if and parsed.intensity_factor is not None)
            else None,
            "moderate_intensity_rut_reclassified_hard": moderate_rut_flag,
        }

    return {
        "file": str(path),
        "ok": True,
        "date": act_date,
        "start_time": parsed.start_time.isoformat() if parsed.start_time else None,
        "sport": parsed.sport,
        "sub_sport": parsed.sub_sport,
        "device": parsed.device_name,
        "duration_min": _round_opt(parsed.duration_sec / 60.0, 2),
        "elapsed_min": _round_opt(parsed.elapsed_sec / 60.0, 2),
        "distance_m": _round_opt(parsed.distance_m, 1),
        "avg_power_w": _round_opt(parsed.avg_power, 1),
        "normalized_power_w": _round_opt(parsed.normalized_power, 1),
        "intensity_factor": _round_opt(parsed.intensity_factor, 3),
        "tss": _round_opt(parsed.tss, 1),
        "mechanical_strain": _round_opt(parsed.mechanical_strain, 1),
        "ans_cost": _round_opt(parsed.ans_cost_val, 1),
        "avg_hr": _round_opt(parsed.avg_hr, 1),
        "max_hr": _round_opt(parsed.max_hr, 1),
        "efficiency_factor": _round_opt(parsed.efficiency_factor, 3),
        "decoupling_pct": _round_opt(parsed.decoupling_pct, 2),
        "zones7_min": {z: _round_opt(parsed.zones7_min[z], 2) for z in ZONES7},
        "polarity": {
            "low_z1_z2_pct": _round_opt((low_min / z_total) * 100.0, 1) if z_total > 0 else None,
            "mod_high_pct": _round_opt((mod_high_min / z_total) * 100.0, 1) if z_total > 0 else None,
            "zone_x_y_min": _round_opt(zx_zy_min, 2),
        },
        "moderate_intensity_rut_flag": moderate_rut_flag,
        "sport_diagnostics": sport_diag,
        "laps": streams["laps"],
        "planned_comparison": planned_comparison,
        "missing_streams": missing_streams,
    }
