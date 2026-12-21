"""Calendar-workout payloads built from the generated plan CSVs (TASK-087).

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from triplan.io.trainingpeaks.constants import DAY_OFFSETS, SPORT_WORKOUT_TYPE_IDS
from triplan.io.trainingpeaks.intervals import _clean_private_keys, parse_intervals_to_tp_structure
from triplan.paths import DATA_DIR


def _fallback_zone_description_from_library(code: str) -> Optional[str]:
    """Build a 'N minutes Zone Z' string from data/workout_library.csv when description lacks zones."""
    lib_path = DATA_DIR / "workout_library.csv"
    if not lib_path.is_file() or not code:
        return None
    try:
        df = pd.read_csv(lib_path)
    except Exception:
        return None
    match = df[df["code"] == code]
    if match.empty:
        return None
    row = match.iloc[0]
    parts: List[str] = []
    zone_cols = [
        ("z1_min", "Zone 1"),
        ("z2_min", "Zone 2"),
        ("zx_min", "Zone X"),
        ("z3_min", "Zone 3"),
        ("zy_min", "Zone Y"),
        ("z4_min", "Zone 4"),
        ("z5_min", "Zone 5"),
    ]
    for col, label in zone_cols:
        val = row.get(col, 0.0)
        if pd.notna(val) and float(val) > 0:
            mins = float(val)
            mins_str = str(int(mins)) if mins.is_integer() else f"{mins:.1f}"
            parts.append(f"{mins_str} minutes {label}")
    return ", ".join(parts) if parts else None


def _try_parse_calendar_structure(
    description: str,
    sport: str,
    metric: str,
    code: str = "",
) -> Optional[Dict[str, Any]]:
    """Best-effort structured step parser for Run/Bike/Swim calendar workouts."""
    if sport not in ("run", "bike", "swim"):
        return None
    blocks: List[Dict[str, Any]] = []
    if description:
        try:
            blocks = parse_intervals_to_tp_structure(description, metric=metric, sport=sport)
        except Exception:
            blocks = []
    if not blocks and code:
        fallback_desc = _fallback_zone_description_from_library(code)
        if fallback_desc:
            try:
                blocks = parse_intervals_to_tp_structure(fallback_desc, metric=metric, sport=sport)
            except Exception:
                blocks = []
    if not blocks:
        return None
    _clean_private_keys(blocks)
    intensity_metric_str = "percentOfFtp" if metric == "power" else "percentOfThresholdPace"
    primary_metric = "distance" if sport == "swim" else "duration"
    struct: Dict[str, Any] = {
        "structure": blocks,
        "primaryLengthMetric": primary_metric,
        "primaryIntensityMetric": intensity_metric_str,
        "primaryIntensityTargetOrRange": "range",
    }
    if sport == "swim":
        struct["visualizationDistanceUnit"] = "meter"
    return struct


def _clean_cell(value: Any) -> str:
    """Return a stripped string for a CSV cell, mapping None/NaN to ''."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return str(value).strip()


def _finite_or_none(value: Any) -> Optional[float]:
    """Parse a numeric CSV cell; None for blank/NaN/non-finite so JSON stays valid."""
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def build_tp_calendar_workout_payload(
    workout_row: Dict[str, Any],
    athlete_id: int,
    workout_day: str,
    metric: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Build a TrainingPeaks athlete calendar POST payload for a planned workout row.

    Returns ``None`` for ``Rest`` days. Supports ``Run``, ``Bike``, ``Swim``,
    ``Brick``, and ``Strength`` rows from generated daily plan CSVs.
    """
    sport_raw = str(workout_row.get("Sport") or workout_row.get("sport") or "").strip()
    sport = sport_raw.lower()
    if not sport or sport == "rest" or sport == "-":
        return None

    code = _clean_cell(workout_row.get("Code") or workout_row.get("code")) or sport_raw
    description = _clean_cell(workout_row.get("Description") or workout_row.get("description"))
    dur_raw = workout_row.get("Duration_min", workout_row.get("Duration", workout_row.get("duration", 0.0)))
    tss_raw = workout_row.get("TSS", workout_row.get("tss", 0.0))
    duration_min = _finite_or_none(dur_raw) or 0.0
    tss_val = _finite_or_none(tss_raw)
    tss_planned = round(tss_val, 1) if tss_val is not None else None

    total_time_hours = round(duration_min / 60.0, 4) if duration_min > 0 else None
    if_planned: Optional[float] = None
    if total_time_hours and total_time_hours > 0 and tss_planned and tss_planned > 0:
        if_planned = round((tss_planned / (total_time_hours * 100.0)) ** 0.5, 2)

    resolved_metric = metric or ("pace" if sport == "swim" else "power")
    structure_dict = _try_parse_calendar_structure(description, sport, resolved_metric, code=code)

    return {
        "athleteId": int(athlete_id),
        "workoutDay": workout_day,
        "workoutTypeValueId": SPORT_WORKOUT_TYPE_IDS.get(sport, 100),
        "title": code,
        "description": description,
        "totalTimePlanned": total_time_hours,
        "tssPlanned": tss_planned,
        "ifPlanned": if_planned,
        "completed": False,
        "structure": structure_dict,
    }


def load_plan_week_workouts(
    plan_csv: Path,
    week: int,
    start_date: str,
) -> List[Dict[str, Any]]:
    """
    Load non-rest workouts for ``week`` from a generated daily plan CSV and
    assign ``workoutDay`` (``YYYY-MM-DD``) relative to ``start_date`` (Monday).
    """
    anchor = date.fromisoformat(start_date)
    if anchor.weekday() != 0:
        raise ValueError(f"start_date {start_date} is a {anchor.strftime('%A')}; it must be a Monday")
    df = pd.read_csv(plan_csv)
    week_df = df[df["Week"] == int(week)]
    if week_df.empty:
        raise ValueError(f"No rows found for Week {week} in {plan_csv}")

    items: List[Dict[str, Any]] = []
    for _, row in week_df.iterrows():
        row_dict = row.to_dict()
        sport = str(row_dict.get("Sport") or "").strip().lower()
        if not sport or sport == "rest" or sport == "-":
            continue
        day_str = str(row_dict.get("Day") or "").strip().lower()[:3]
        if day_str not in DAY_OFFSETS:
            raise ValueError(f"Unrecognized Day '{row_dict.get('Day')}' in {plan_csv}")
        wkt_date = (anchor + timedelta(days=DAY_OFFSETS[day_str])).isoformat()
        row_dict["workout_day"] = wkt_date
        items.append(row_dict)
    return items


