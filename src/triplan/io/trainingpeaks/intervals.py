"""Interval-text parser, structured-step payloads and library-workout metrics.

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from triplan.io.trainingpeaks.constants import (
    SPORT_WORKOUT_TYPE_IDS,
    SWIM_TARGET_CATEGORIES,
    SWIM_ZONE_CSS_MULTIPLIERS,
    SWIM_ZONE_PACE_RANGES,
    ZONE_PACE_RANGES,
    ZONE_POWER_MULTIPLIERS,
    ZONE_POWER_RANGES,
)
from triplan.io.trainingpeaks.scrape import clean_description_text
from triplan.physiology.athlete_profile import CURRENT_ATHLETE

# ============================================================================
# 2. Structured Step Parser (parse_intervals_to_tp_structure)
# ============================================================================

def _parse_single_step(
    token: str,
    context: str = "active",
    metric: str = "power",
    sport: str = "run",
    distance_unit: str = "meter",
) -> Dict[str, Any]:
    """Parse an individual step string like '5 minutes Zone 1', '500 Zone 2', or '60\" rest'."""
    tok = token.strip()
    # Handle swim/interval rest tokens like '60" rest', '15s rest', '1 min rest'
    rest_match = re.match(
        r'^\s*([\d\.]+)\s*("|sec(?:onds?)?|s|min(?:utes?)?)\s*rest\s*$',
        tok,
        re.I,
    )
    if rest_match:
        r_val = float(rest_match.group(1))
        r_unit = rest_match.group(2).lower()
        length_val = round(r_val * 60) if r_unit.startswith("min") else round(r_val)
        return {
            "name": "Rest",
            "length": {"value": length_val, "unit": "second"},
            "targets": [],
            "intensityClass": "rest",
            "openDuration": False,
            "_zone": 0,
        }

    pattern = (
        r"^\s*([\d\.]+)\s*(?:(minutes?|seconds?|miles?|meters?|yards?|min|sec|mi|m|yd)\s+)?"
        r"Zone\s*(\d)(?:\s*uphill)?\s*$"
    )
    m = re.match(pattern, tok, re.I)
    if not m:
        raise ValueError(f"Could not parse interval step: '{token}'")

    val = float(m.group(1))
    unit_str = (m.group(2) or "").lower()
    zone = int(m.group(3))

    if "mile" in unit_str or unit_str == "mi":
        unit = "meter"
        length_val = round(val * 1609.344)
    elif unit_str in ("yd", "yard", "yards"):
        unit = "yard"
        length_val = round(val)
    elif unit_str in ("m", "meter", "meters"):
        unit = "meter"
        length_val = round(val)
    elif "sec" in unit_str:
        unit = "second"
        length_val = round(val)
    elif "min" in unit_str:
        unit = "second"
        length_val = round(val * 60)
    elif sport == "swim":
        unit = distance_unit
        length_val = round(val)
    else:
        raise ValueError(f"Could not parse interval step unit: '{token}'")

    if sport == "swim":
        min_target, max_target = SWIM_ZONE_PACE_RANGES.get(zone, (75, 84))
    elif metric == "power":
        min_target, max_target = ZONE_POWER_RANGES.get(zone, (50, 76))
    else:
        min_target, max_target = ZONE_PACE_RANGES.get(zone, (73, 83))

    if context == "warmUp":
        step_name = "Warm up"
        intensity_class = "warmUp"
    elif context == "coolDown":
        step_name = "Cool Down"
        intensity_class = "coolDown"
    elif context == "rest":
        step_name = "Easy"
        intensity_class = "rest"
    elif context == "recovery":
        step_name = "Recovery"
        intensity_class = "rest"
    elif context == "interval":
        step_name = "Hard"
        intensity_class = "active"
    else:
        step_name = "Active"
        intensity_class = "active"

    return {
        "name": step_name,
        "length": {"value": length_val, "unit": unit},
        "targets": [{"minValue": min_target, "maxValue": max_target}],
        "intensityClass": intensity_class,
        "openDuration": False,
        "_zone": zone,
    }


def _split_respecting_parentheses(text: str, delimiters: str = ",") -> List[str]:
    """Split text by delimiters, respecting balanced parentheses."""
    items: List[str] = []
    current: List[str] = []
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char in delimiters and depth == 0:
            part = "".join(current).strip()
            if part:
                items.append(part)
            current = []
        else:
            current.append(char)
    part = "".join(current).strip()
    if part:
        items.append(part)
    return items


def _parse_block(
    item_str: str,
    is_first: bool = False,
    is_last: bool = False,
    has_preceding_rep: bool = False,
    metric: str = "power",
    sport: str = "run",
    distance_unit: str = "meter",
) -> Dict[str, Any]:
    """Recursively parse a step token or a repeat loop like '3 x (5 min Zone 3 / 3 min Zone 1)'."""
    repeat_match = re.match(r"^(\d+)\s*x\s*\((.*)\)$", item_str.strip(), re.I | re.DOTALL)
    if repeat_match:
        count = int(repeat_match.group(1))
        inner_content = repeat_match.group(2).strip()
        inner_tokens = _split_respecting_parentheses(inner_content, delimiters="/,")

        inner_steps: List[Dict[str, Any]] = []
        for idx, tok in enumerate(inner_tokens):
            if re.match(r"^\d+\s*x\s*\(", tok.strip(), re.I):
                # Nested repeat loop
                nested_block = _parse_block(tok, metric=metric, sport=sport, distance_unit=distance_unit)
                inner_steps.append(nested_block)
            else:
                m_zone = re.search(r"Zone\s*(\d)", tok, re.I)
                z = int(m_zone.group(1)) if m_zone else 1
                # In intervals, first is active interval, second is rest if Zone 1 or 'rest'
                ctx = "rest" if (idx > 0 and (z == 1 or "rest" in tok.lower())) else "interval"
                step_obj = _parse_single_step(
                    tok, context=ctx, metric=metric, sport=sport, distance_unit=distance_unit
                )
                step_obj["type"] = "step"
                inner_steps.append(step_obj)

        return {
            "type": "repetition",
            "length": {"value": count, "unit": "repetition"},
            "steps": inner_steps,
        }
    else:
        m_zone = re.search(r"Zone\s*(\d)", item_str, re.I)
        z = int(m_zone.group(1)) if m_zone else 1
        ctx = "active"
        if "rest" in item_str.lower():
            ctx = "rest"
        elif is_first and z == 1:
            ctx = "warmUp"
        elif is_last and z == 1:
            ctx = "coolDown"
        elif has_preceding_rep and z == 1:
            ctx = "recovery"

        step_obj = _parse_single_step(
            item_str, context=ctx, metric=metric, sport=sport, distance_unit=distance_unit
        )
        return {
            "type": "step",
            "length": {"value": 1, "unit": "repetition"},
            "steps": [step_obj],
        }


def _calculate_block_length(block: Dict[str, Any], primary_unit: Optional[str] = None) -> int:
    """Calculate the cumulative length (seconds or meters/yards) of a block.

    When ``primary_unit`` is provided (e.g., ``'meter'`` for swim workouts that mix
    distance intervals and timed rest), only steps matching distance units are summed
    for timeline ``begin``/``end`` offsets.
    """
    def _matches(step_unit: str) -> bool:
        if primary_unit is None:
            return True
        if primary_unit in ("meter", "yard"):
            return step_unit in ("meter", "yard")
        return step_unit == primary_unit

    if block.get("type") == "repetition":
        rep_count = block["length"]["value"]
        inner_sum = 0
        for s in block.get("steps", []):
            if s.get("type") == "repetition":
                inner_sum += _calculate_block_length(s, primary_unit=primary_unit)
            elif _matches(s["length"]["unit"]):
                inner_sum += s["length"]["value"]
        return rep_count * inner_sum
    else:
        return sum(
            s["length"]["value"]
            for s in block.get("steps", [])
            if _matches(s["length"]["unit"])
        )


def _clean_private_keys(obj: Any) -> None:
    """Recursively remove internal keys (prefixed with '_') before API submission."""
    if isinstance(obj, dict):
        keys_to_remove = [k for k in obj if k.startswith("_")]
        for k in keys_to_remove:
            del obj[k]
        for v in obj.values():
            _clean_private_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            _clean_private_keys(item)


def parse_intervals_to_tp_structure(
    description_text: str,
    metric: str = "power",
    sport: str = "run",
    distance_unit: str = "meter",
) -> List[Dict[str, Any]]:
    """
    Parse 80/20 textual interval syntax into an array of structured step
    dictionaries compatible with TrainingPeaks.

    Handles:
      - Sequential steps separated by commas
      - Repeat loops: 'N x (step1 / step2)'
      - Nested repeat loops recursively
      - Swim distance & rest steps (e.g. '4 x (500 Zone 2, 60" rest)')
      - Correct TrainingPeaks 'begin' and 'end' timeline offsets

    Returns:
      List of top-level step and repetition blocks for 'structure.structure'.
    """
    cleaned_desc = clean_description_text(description_text)
    items = _split_respecting_parentheses(cleaned_desc, delimiters=",")
    primary_unit = distance_unit if sport == "swim" else None

    blocks: List[Dict[str, Any]] = []
    current_offset = 0

    has_rep = False
    for i, it in enumerate(items):
        is_first = (i == 0)
        is_last = (i == len(items) - 1)

        block = _parse_block(
            it,
            is_first=is_first,
            is_last=is_last,
            has_preceding_rep=has_rep,
            metric=metric,
            sport=sport,
            distance_unit=distance_unit,
        )
        block_len = _calculate_block_length(block, primary_unit=primary_unit)

        block["begin"] = current_offset
        block["end"] = current_offset + block_len
        current_offset += block_len

        if block.get("type") == "repetition":
            has_rep = True
        elif has_rep and block.get("type") == "step":
            # Keep recovery context active if immediately following rep
            pass

        blocks.append(block)

    return blocks


def calculate_estimated_metrics(
    blocks: List[Dict[str, Any]], is_distance: bool
) -> Tuple[Optional[float], Optional[float]]:
    """
    Compute estimated TSS and Intensity Factor (IF) for duration-based workouts
    using standard 80/20 power/pace zone multipliers.
    Returns (tssPlanned, ifPlanned).
    """
    if is_distance:
        return None, None

    zone_times: Dict[int, float] = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0}

    def _collect_times(block: Dict[str, Any], multiplier: int = 1) -> None:
        if block.get("type") == "repetition":
            rep_count = block["length"]["value"] * multiplier
            for s in block.get("steps", []):
                if s.get("type") == "repetition":
                    _collect_times(s, rep_count)
                else:
                    z = s.get("_zone", 1)
                    sec = s["length"]["value"]
                    zone_times[z] = zone_times.get(z, 0.0) + (sec * rep_count)
        else:
            for s in block.get("steps", []):
                z = s.get("_zone", 1)
                sec = s["length"]["value"] * multiplier
                zone_times[z] = zone_times.get(z, 0.0) + sec

    for b in blocks:
        _collect_times(b)

    total_sec = sum(zone_times.values())
    if total_sec <= 0:
        return None, None

    total_hours = total_sec / 3600.0
    weighted_sum = sum(
        (ZONE_POWER_MULTIPLIERS.get(z, 0.75) ** 4) * sec
        for z, sec in zone_times.items()
    )
    intensity = (weighted_sum / total_sec) ** 0.25
    tss = round(100.0 * (intensity ** 2) * total_hours, 1)
    if_val = round(intensity, 2)
    return tss, if_val


def calculate_swim_metrics(
    blocks: List[Dict[str, Any]],
    swim_css: Optional[float] = None,
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    """Calibrate active swim duration (hours), distance, sTSS, and sIF from CSS.

    Uses the canonical cubic hydrodynamic drag formula (SPEC.md):
    ``sIF = NSS / CSS``, ``sTSS = (T_active_min / 60) * sIF^3 * 100``.
    Rest steps (``_zone == 0``) are excluded from active swim time and distance.
    """
    css = float(swim_css if swim_css is not None else CURRENT_ATHLETE.swim_css)
    if css <= 0:
        return None, None, None, None

    zone_dists: Dict[int, float] = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0}

    def _collect_dists(block: Dict[str, Any], multiplier: int = 1) -> None:
        if block.get("type") == "repetition":
            rep_count = block["length"]["value"] * multiplier
            for s in block.get("steps", []):
                if s.get("type") == "repetition":
                    _collect_dists(s, rep_count)
                else:
                    z = s.get("_zone", 0)
                    if z in zone_dists and s["length"]["unit"] in ("meter", "yard"):
                        zone_dists[z] += float(s["length"]["value"]) * rep_count
        else:
            for s in block.get("steps", []):
                z = s.get("_zone", 0)
                if z in zone_dists and s["length"]["unit"] in ("meter", "yard"):
                    zone_dists[z] += float(s["length"]["value"]) * multiplier

    for b in blocks:
        _collect_dists(b)

    total_dist = sum(zone_dists.values())
    if total_dist <= 0:
        return None, None, None, None

    active_min = sum(
        dist / (css * SWIM_ZONE_CSS_MULTIPLIERS[z])
        for z, dist in zone_dists.items()
        if dist > 0
    )
    if active_min <= 0:
        return None, None, None, None

    nss = total_dist / active_min
    sif = nss / css
    stss = (active_min / 60.0) * (sif ** 3) * 100.0
    return (
        round(active_min / 60.0, 4),
        float(total_dist),
        round(stss, 1),
        round(sif, 2),
    )


def build_tp_workout_payload(
    workout: Dict[str, Any],
    library_id: int,
    metric: Optional[str] = None,
    sport: Optional[str] = None,
    swim_css: Optional[float] = None,
    distance_unit: str = "meter",
) -> Dict[str, Any]:
    """
    Assemble the complete TrainingPeaks POST/PUT payload for an exercise library item.
    Supports both Running (``workoutTypeId=3``) and Swimming (``workoutTypeId=1``).
    """
    inferred_sport = (sport or workout.get("sport") or "").lower().strip()
    if not inferred_sport:
        cat = str(workout.get("category") or "")
        inferred_sport = "swim" if cat in SWIM_TARGET_CATEGORIES else "run"

    resolved_metric = metric or ("pace" if inferred_sport == "swim" else "power")
    blocks = parse_intervals_to_tp_structure(
        workout["description"],
        metric=resolved_metric,
        sport=inferred_sport,
        distance_unit=distance_unit,
    )

    if inferred_sport == "swim":
        total_time_hours, calc_dist, tss, if_val = calculate_swim_metrics(blocks, swim_css=swim_css)
        distance_meters = float(workout.get("total_distance") or calc_dist or 0.0)
        primary_metric = "distance"
        vis_dist_unit: Optional[str] = distance_unit
        is_distance = True
    else:
        # Determine if primary metric is distance or duration
        is_distance = (
            workout.get("total_distance") is not None
            or "mile" in workout["description"].lower()
            or " mi " in workout["description"].lower()
        )
        tss, if_val = calculate_estimated_metrics(blocks, is_distance)
        total_time_hours = None
        distance_meters = None
        if is_distance:
            if workout.get("total_distance"):
                distance_meters = float(workout["total_distance"])
            else:
                distance_meters = float(blocks[-1]["end"]) if blocks else 0.0
            primary_metric = "distance"
            vis_dist_unit = "mile"
        else:
            if workout.get("total_duration"):
                total_time_hours = round(workout["total_duration"] / 3600.0, 4)
            else:
                total_sec = blocks[-1]["end"] if blocks else 0
                total_time_hours = round(total_sec / 3600.0, 4)
            primary_metric = "duration"
            vis_dist_unit = None

    # Clean internal helper keys (_zone) before final assembly
    _clean_private_keys(blocks)

    intensity_metric_str = "percentOfFtp" if resolved_metric == "power" else "percentOfThresholdPace"

    structure_dict: Dict[str, Any] = {
        "structure": blocks,
        "primaryLengthMetric": primary_metric,
        "primaryIntensityMetric": intensity_metric_str,
        "primaryIntensityTargetOrRange": "range",
    }
    if is_distance and vis_dist_unit:
        structure_dict["visualizationDistanceUnit"] = vis_dist_unit

    payload: Dict[str, Any] = {
        "exerciseLibraryId": int(library_id),
        "exerciseLibraryItemType": "WorkoutTemplate",
        "itemName": workout["code"],
        "workoutTypeId": SPORT_WORKOUT_TYPE_IDS.get(inferred_sport, 3),
        "totalTimePlanned": total_time_hours,
        "distancePlanned": distance_meters,
        "caloriesPlanned": None,
        "tssPlanned": tss,
        "ifPlanned": if_val,
        "velocityPlanned": None,
        "energyPlanned": None,
        "elevationGainPlanned": None,
        "description": workout["description"],
        "coachComments": None,
        "fileAttachments": "",
        "structure": structure_dict,
        "fromLegacy": None,
        "workoutSubTypeId": None,
    }
    return payload


