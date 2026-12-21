"""Multi-week block brief: FIT window selection, 48h safety peaks, deadlift-run collisions and ``build_review_brief``.

Split from the former single-file ``triplan.io.workout_review`` (TASK-090); behaviour unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

import numpy as np

from triplan.control.actuals import ActualsStore
from triplan.control.mpc import ClosedLoopMPCController
from triplan.io.fit_ingest import (
    deduplicate_activities,
    parse_fit_file,
)
from triplan.io.garmin_wellness import compute_wellness_snapshot, default_wellness_dir
from triplan.io.workout_review.fit_diagnostics import _DATE_PREFIX_RE, _round_opt, analyze_fit_diagnostics
from triplan.io.workout_review.lifting import summarize_lifting_window
from triplan.paths import DATA_DIR
from triplan.physiology.athlete_profile import (
    CHARTER_MAX_48H_AEROBIC_TSS,
    CHARTER_MAX_48H_ANS_COST,
    CHARTER_MAX_48H_MECH_STRAIN,
    CURRENT_ATHLETE,
)
from triplan.physiology.load_model import ZONES7


def _select_fit_files_for_window(
    fit_dir: Path,
    start_date: str,
    end_date: str,
) -> List[Path]:
    """Return ``*.fit`` files likely overlapping ``[start_date, end_date]`` (fast date-prefix filter)."""
    if not fit_dir.exists():
        return []
    start_buf = (date.fromisoformat(start_date) - timedelta(days=1)).isoformat()
    end_buf = (date.fromisoformat(end_date) + timedelta(days=1)).isoformat()
    selected: List[Path] = []
    for f in sorted(fit_dir.glob("*.fit")):
        m = _DATE_PREFIX_RE.match(f.name)
        if m:
            d_str = m.group(1)
            if start_buf <= d_str <= end_buf:
                selected.append(f)
        else:
            selected.append(f)
    return selected


def _rolling_48h_peaks(daily_map: Mapping[str, Mapping[str, float]]) -> Dict[str, float]:
    """Compute peak 2-day rolling TSS, mechanical strain, and ANS cost across ``daily_map``."""
    if not daily_map:
        return {"peak_48h_tss": 0.0, "peak_48h_mech_strain": 0.0, "peak_48h_ans_cost": 0.0}
    dates = sorted(daily_map.keys())
    cur = date.fromisoformat(dates[0])
    end = date.fromisoformat(dates[-1])
    peak_tss = 0.0
    peak_mech = 0.0
    peak_ans = 0.0
    while cur <= end:
        d0 = cur.isoformat()
        d1 = (cur + timedelta(days=1)).isoformat()
        tss = daily_map.get(d0, {}).get("tss", 0.0) + daily_map.get(d1, {}).get("tss", 0.0)
        mech = daily_map.get(d0, {}).get("mech_strain", 0.0) + daily_map.get(d1, {}).get("mech_strain", 0.0)
        ans = daily_map.get(d0, {}).get("ans_cost", 0.0) + daily_map.get(d1, {}).get("ans_cost", 0.0)
        peak_tss = max(peak_tss, tss)
        peak_mech = max(peak_mech, mech)
        peak_ans = max(peak_ans, ans)
        cur += timedelta(days=1)
    return {
        "peak_48h_tss": round(peak_tss, 1),
        "peak_48h_mech_strain": round(peak_mech, 1),
        "peak_48h_ans_cost": round(peak_ans, 1),
    }


def _check_deadlift_run_collisions(
    dl_dates: Sequence[str],
    run_activities: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Check HEUR-004 same-day or adjacent-day (+1d) deadlift-to-run collisions."""
    if not dl_dates or not run_activities:
        return []
    dl_set = {date.fromisoformat(d) for d in dl_dates}
    collisions: List[Dict[str, Any]] = []
    for act in run_activities:
        adate_str = act.get("date")
        if not adate_str:
            continue
        adate = date.fromisoformat(adate_str)
        if adate in dl_set:
            collisions.append({"type": "same_day", "date": adate_str, "file": Path(act["file"]).name})
        elif (adate - timedelta(days=1)) in dl_set:
            collisions.append(
                {
                    "type": "next_day_after_deadlift",
                    "deadlift_date": (adate - timedelta(days=1)).isoformat(),
                    "run_date": adate_str,
                    "file": Path(act["file"]).name,
                }
            )
    return collisions


def build_review_brief(
    *,
    fit_path: Optional[Union[str, Path]] = None,
    fit_dir: Optional[Union[str, Path]] = None,
    target_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    days: int = 7,
    lifting_json: Optional[Union[str, Path]] = None,
    wellness_dir: Optional[Union[str, Path]] = None,
    actuals_path: Optional[Union[str, Path]] = None,
    record: bool = False,
    planned_code: Optional[str] = None,
    plan_csv: Optional[Union[str, Path]] = None,
    mass_kg: Optional[float] = None,
    run_cp: Optional[float] = None,
    bike_cp: Optional[float] = None,
    swim_css: Optional[float] = None,
    current_week: int = 1,
    last_test_week: int = 0,
) -> Dict[str, Any]:
    """Generate a single-workout or multi-day block telemetry brief (read-only unless ``record=True``)."""
    r_cp = float(run_cp if run_cp is not None else CURRENT_ATHLETE.run_cp)
    b_cp = float(bike_cp if bike_cp is not None else CURRENT_ATHLETE.bike_cp)
    s_css = float(swim_css if swim_css is not None else CURRENT_ATHLETE.swim_css)

    f_dir = Path(fit_dir) if fit_dir is not None else DATA_DIR / "garmin" / "activities" / "fit_files"
    w_dir = Path(wellness_dir) if wellness_dir is not None else default_wellness_dir()
    a_path = Path(actuals_path) if actuals_path is not None else DATA_DIR / "actuals.json"

    # Single-workout mode
    if fit_path is not None:
        fpath = Path(fit_path)
        diag = analyze_fit_diagnostics(
            fpath,
            run_cp=r_cp,
            bike_cp=b_cp,
            swim_css=s_css,
            mass_kg=mass_kg,
            planned_code=planned_code,
            plan_csv=plan_csv,
        )
        act_date = diag.get("date")
        recorded_id: Optional[str] = None
        if record and diag.get("ok"):
            parsed = parse_fit_file(fpath, run_cp=r_cp, bike_cp=b_cp, swim_css=s_css)
            store = ActualsStore(path=a_path, auto_save=True)
            comp = store.record_parsed(parsed, workout_code=planned_code)
            recorded_id = comp.activity_id

        trailing_48h_acts: List[Dict[str, Any]] = []
        lifting_ctx: Dict[str, Any] = {"available": False, "session_count": 0, "sessions": []}
        wellness_ctx: Optional[Dict[str, Any]] = None
        collisions: List[Dict[str, Any]] = []

        if act_date:
            d_obj = date.fromisoformat(act_date)
            prev_day = (d_obj - timedelta(days=1)).isoformat()
            prev_2d = (d_obj - timedelta(days=2)).isoformat()
            cand_files = _select_fit_files_for_window(f_dir, prev_day, act_date)
            parsed_cands = [
                parse_fit_file(f, run_cp=r_cp, bike_cp=b_cp, swim_css=s_css)
                for f in cand_files
            ]
            kept, _ = deduplicate_activities(parsed_cands, window_sec=300.0)
            daily_totals: Dict[str, Dict[str, float]] = defaultdict(lambda: {"tss": 0.0, "mech_strain": 0.0, "ans_cost": 0.0})
            for pa in kept:
                if pa.start_time is None:
                    continue
                pd_str = pa.start_time.date().isoformat()
                if prev_day <= pd_str <= act_date:
                    daily_totals[pd_str]["tss"] += float(pa.tss or 0.0)
                    daily_totals[pd_str]["mech_strain"] += float(pa.mechanical_strain or 0.0)
                    daily_totals[pd_str]["ans_cost"] += float(pa.ans_cost_val or 0.0)
                    trailing_48h_acts.append(
                        {
                            "date": pd_str,
                            "sport": pa.sport,
                            "device": pa.device_name,
                            "duration_min": _round_opt(pa.duration_sec / 60.0, 1),
                            "tss": _round_opt(pa.tss, 1),
                            "mechanical_strain": _round_opt(pa.mechanical_strain, 1),
                            "ans_cost": _round_opt(pa.ans_cost_val, 1),
                            "file": pa.file_path.name,
                        }
                    )
            peaks = _rolling_48h_peaks(daily_totals)
            lifting_ctx = summarize_lifting_window(prev_2d, act_date, lifting_json=lifting_json)
            if diag.get("sport") == "Run":
                collisions = _check_deadlift_run_collisions(lifting_ctx.get("deadlift_dates", []), [diag])
            snap = compute_wellness_snapshot(target_date=act_date, wellness_dir=w_dir)
            wellness_ctx = asdict(snap)
        else:
            peaks = {"peak_48h_tss": 0.0, "peak_48h_mech_strain": 0.0, "peak_48h_ans_cost": 0.0}

        return {
            "mode": "single_workout",
            "recorded_to_actuals": recorded_id,
            "thresholds": {"run_cp": r_cp, "bike_cp": b_cp, "swim_css": s_css},
            "activity": diag,
            "cross_sport_context": {
                "trailing_48h_activities": trailing_48h_acts,
                "rolling_48h_peaks": peaks,
                "caps": {
                    "charter_48h_tss": CHARTER_MAX_48H_AEROBIC_TSS,
                    "charter_48h_mech_strain": CHARTER_MAX_48H_MECH_STRAIN,
                    "charter_48h_ans_cost": CHARTER_MAX_48H_ANS_COST,
                    "athlete_48h_ans_cost": CURRENT_ATHLETE.max_48h_ans_cost,
                },
                "deadlift_run_collisions": collisions,
                "recent_lifting": lifting_ctx,
                "wellness": wellness_ctx,
            },
        }

    # Block / Date-Window mode
    if start_date and end_date:
        s_date, e_date = start_date, end_date
    elif target_date:
        e_date = target_date
        s_date = (date.fromisoformat(e_date) - timedelta(days=max(days, 1) - 1)).isoformat()
    else:
        e_date = date.today().isoformat()
        s_date = (date.fromisoformat(e_date) - timedelta(days=max(days, 1) - 1)).isoformat()

    cand_files = _select_fit_files_for_window(f_dir, s_date, e_date)
    parsed_all = [
        parse_fit_file(f, run_cp=r_cp, bike_cp=b_cp, swim_css=s_css)
        for f in cand_files
    ]
    parse_errors = [{"file": p.file_path.name, "error": p.parse_error} for p in parsed_all if not p.ok]
    kept, dropped = deduplicate_activities(parsed_all, window_sec=300.0)

    # Filter strictly to [s_date, e_date]
    kept_in_window = [
        pa for pa in kept
        if pa.start_time is not None and s_date <= pa.start_time.date().isoformat() <= e_date
    ]
    kept_in_window.sort(key=lambda a: a.start_time or datetime.min)

    store = ActualsStore(path=a_path if record else None, auto_save=record)
    if not record and a_path.exists():
        # Read-only load of existing actuals for CP telemetry baseline if present
        store = ActualsStore(path=a_path, auto_save=False)

    diags_by_sport: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    daily_totals = defaultdict(lambda: {"tss": 0.0, "mech_strain": 0.0, "ans_cost": 0.0})
    endurance_zones: Dict[str, float] = dict.fromkeys(ZONES7, 0.0)
    sport_totals: Dict[str, Dict[str, float]] = defaultdict(
        lambda: {"sessions": 0, "duration_min": 0.0, "tss": 0.0, "mech_strain": 0.0, "ans_cost": 0.0}
    )

    recorded_ids: List[str] = []
    for pa in kept_in_window:
        if record:
            comp = store.record_parsed(pa)
            recorded_ids.append(comp.activity_id)
        elif pa.start_time is not None:
            # Populate in-memory store for CP retest evaluation without touching disk
            from triplan.control.actuals import CompletedActivity

            store.record(CompletedActivity.from_parsed_activity(pa))

        diag = analyze_fit_diagnostics(
            pa.file_path,
            run_cp=r_cp,
            bike_cp=b_cp,
            swim_css=s_css,
            mass_kg=mass_kg,
        )
        diags_by_sport[pa.sport].append(diag)
        d_str = pa.start_time.date().isoformat()  # type: ignore[union-attr]
        daily_totals[d_str]["tss"] += float(pa.tss or 0.0)
        daily_totals[d_str]["mech_strain"] += float(pa.mechanical_strain or 0.0)
        daily_totals[d_str]["ans_cost"] += float(pa.ans_cost_val or 0.0)

        st = sport_totals[pa.sport]
        st["sessions"] += 1
        st["duration_min"] += float(pa.duration_sec) / 60.0
        st["tss"] += float(pa.tss or 0.0)
        st["mech_strain"] += float(pa.mechanical_strain or 0.0)
        st["ans_cost"] += float(pa.ans_cost_val or 0.0)

        if pa.sport in ("Run", "Bike", "Swim"):
            for z in ZONES7:
                endurance_zones[z] += float(pa.zones7_min.get(z, 0.0))

    total_z_min = sum(endurance_zones.values())
    low_min = endurance_zones["Z1"] + endurance_zones["Z2"]
    zx_min = endurance_zones["ZX"]
    mod_high_min = endurance_zones["Z3"] + endurance_zones["ZY"] + endurance_zones["Z4"] + endurance_zones["Z5"]

    lifting_summary = summarize_lifting_window(s_date, e_date, lifting_json=lifting_json)
    peaks = _rolling_48h_peaks(daily_totals)
    collisions = _check_deadlift_run_collisions(
        lifting_summary.get("deadlift_dates", []),
        diags_by_sport.get("Run", []),
    )

    # Weekly single-run max share check (ADR-003 / ADR-022)
    runs_by_iso_week: Dict[str, List[float]] = defaultdict(list)
    for r in diags_by_sport.get("Run", []):
        if r.get("date") and r.get("duration_min") is not None:
            iso = date.fromisoformat(r["date"]).isocalendar()
            wk_key = f"{iso.year}-W{iso.week:02d}"
            runs_by_iso_week[wk_key].append(float(r["duration_min"]))
    run_ceiling_checks: List[Dict[str, Any]] = []
    for wk_key, durs in sorted(runs_by_iso_week.items()):
        tot_r = sum(durs)
        max_r = max(durs)
        ratio = (max_r / tot_r) if tot_r > 0 else 0.0
        run_ceiling_checks.append(
            {
                "iso_week": wk_key,
                "run_count": len(durs),
                "total_run_min": round(tot_r, 1),
                "longest_run_min": round(max_r, 1),
                "max_single_run_ratio": round(ratio, 3),
                "exceeds_32pct_rule": (len(durs) >= 4 and ratio > CURRENT_ATHLETE.max_single_run_vol_ratio),
            }
        )

    cp_retest = {
        "Run": ClosedLoopMPCController.evaluate_cp_retest_from_actuals(
            store,
            "run",
            current_week=current_week,
            last_test_week=last_test_week,
            as_of_date=e_date,
            is_reentry_phase=CURRENT_ATHLETE.reentry_phase,
        ),
        "Bike": ClosedLoopMPCController.evaluate_cp_retest_from_actuals(
            store,
            "bike",
            current_week=current_week,
            last_test_week=last_test_week,
            as_of_date=e_date,
            is_reentry_phase=CURRENT_ATHLETE.reentry_phase,
        ),
    }

    wellness_snap = asdict(compute_wellness_snapshot(target_date=e_date, wellness_dir=w_dir))

    def _sport_rollups(sport_name: str) -> Dict[str, Any]:
        items = diags_by_sport.get(sport_name, [])
        efs = [x["efficiency_factor"] for x in items if x.get("efficiency_factor") is not None]
        decs = [x["decoupling_pct"] for x in items if x.get("decoupling_pct") is not None]
        roll: Dict[str, Any] = {
            "totals": {k: round(v, 1) if isinstance(v, float) else v for k, v in sport_totals[sport_name].items()},
            "mean_ef": _round_opt(float(np.mean(efs)), 3) if efs else None,
            "mean_decoupling_pct": _round_opt(float(np.mean(decs)), 2) if decs else None,
            "activities": items,
        }
        if sport_name == "Run":
            lss_vals = [x["sport_diagnostics"].get("avg_lss_kn_m") for x in items if x["sport_diagnostics"].get("avg_lss_kn_m") is not None]
            fp_ratios = [x["sport_diagnostics"].get("form_power_ratio") for x in items if x["sport_diagnostics"].get("form_power_ratio") is not None]
            roll["mean_lss_kn_m"] = _round_opt(float(np.mean(lss_vals)), 2) if lss_vals else None
            roll["mean_form_power_ratio"] = _round_opt(float(np.mean(fp_ratios)), 3) if fp_ratios else None
            roll["run_ceiling_checks"] = run_ceiling_checks
        elif sport_name == "Bike":
            vis = [x["sport_diagnostics"].get("variability_index") for x in items if x["sport_diagnostics"].get("variability_index") is not None]
            roll["mean_vi"] = _round_opt(float(np.mean(vis)), 3) if vis else None
        elif sport_name == "Swim":
            swolfs = [x["sport_diagnostics"].get("avg_swolf") for x in items if x["sport_diagnostics"].get("avg_swolf") is not None]
            paces = [x["sport_diagnostics"].get("pace_per_100m_sec") for x in items if x["sport_diagnostics"].get("pace_per_100m_sec") is not None]
            roll["mean_swolf"] = _round_opt(float(np.mean(swolfs)), 2) if swolfs else None
            roll["mean_pace_per_100m_sec"] = _round_opt(float(np.mean(paces)), 2) if paces else None
        return roll

    return {
        "mode": "block_review",
        "window": {"start_date": s_date, "end_date": e_date},
        "recorded_to_actuals_count": len(recorded_ids),
        "thresholds": {"run_cp": r_cp, "bike_cp": b_cp, "swim_css": s_css},
        "ingestion": {
            "files_scanned": len(cand_files),
            "parse_errors": parse_errors,
            "dedup_dropped": [
                {"dropped": d.file_path.name, "kept": k.file_path.name, "delta_sec": round(dt, 1)}
                for d, k, dt in dropped
            ],
            "activities_in_window": len(kept_in_window),
        },
        "sports": {
            "Run": _sport_rollups("Run"),
            "Bike": _sport_rollups("Bike"),
            "Swim": _sport_rollups("Swim"),
            "Strength": lifting_summary,
        },
        "cross_sport_summary": {
            "polarity_80_20": {
                "endurance_zone_min": round(total_z_min, 1),
                "low_z1_z2_pct": _round_opt((low_min / total_z_min) * 100.0, 1) if total_z_min > 0 else None,
                "mod_high_pct": _round_opt((mod_high_min / total_z_min) * 100.0, 1) if total_z_min > 0 else None,
                "zone_x_pct": _round_opt((zx_min / total_z_min) * 100.0, 1) if total_z_min > 0 else None,
                "zones7_min": {z: round(endurance_zones[z], 1) for z in ZONES7},
            },
            "rolling_48h_peaks": peaks,
            "caps": {
                "charter_48h_tss": CHARTER_MAX_48H_AEROBIC_TSS,
                "charter_48h_mech_strain": CHARTER_MAX_48H_MECH_STRAIN,
                "charter_48h_ans_cost": CHARTER_MAX_48H_ANS_COST,
                "athlete_48h_ans_cost": CURRENT_ATHLETE.max_48h_ans_cost,
            },
            "deadlift_run_collisions": collisions,
            "cp_retest_evaluation": cp_retest,
            "wellness": wellness_snap,
        },
    }
