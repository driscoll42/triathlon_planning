"""Markdown rendering of the review brief.

Split from the former single-file ``triplan.io.workout_review`` (TASK-090); behaviour unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


def format_brief_markdown(brief: Dict[str, Any]) -> str:
    """Render a compact Markdown coaching brief from ``build_review_brief()``."""
    lines: List[str] = []
    if brief.get("mode") == "single_workout":
        act = brief["activity"]
        if not act.get("ok"):
            return f"# Workout Brief Error\n\nFailed to parse `{act.get('file')}`: `{act.get('parse_error')}`"
        lines.append(f"# Post-Workout Brief: {act['sport']} ({act.get('date') or 'unknown date'})")
        lines.append(
            f"- **File:** `{Path(act['file']).name}` | **Device:** `{act['device']}` | "
            f"**Duration:** `{act['duration_min']} min` | **TSS:** `{act['tss']}` | "
            f"**Strain:** `{act['mechanical_strain']}` | **ANS:** `{act['ans_cost']}`"
        )
        lines.append(
            f"- **Intensity:** IF `{act['intensity_factor']}` | NP `{act['normalized_power_w']} W` | "
            f"AvgHR `{act['avg_hr']}` | EF `{act['efficiency_factor']}` | Decoupling `{act['decoupling_pct']}%`"
        )
        pol = act["polarity"]
        lines.append(
            f"- **Polarity:** Z1/Z2 `{pol['low_z1_z2_pct']}%` | Mod+High `{pol['mod_high_pct']}%` | "
            f"Zone X+Y `{pol['zone_x_y_min']} min` | Rut Flag: `{act['moderate_intensity_rut_flag']}`"
        )
        if act["sport_diagnostics"]:
            lines.append(f"- **Sport Diagnostics:** `{json.dumps(act['sport_diagnostics'])}`")
        ctx = brief["cross_sport_context"]
        lines.append(
            f"- **48h Context Peaks:** TSS `{ctx['rolling_48h_peaks']['peak_48h_tss']}` | "
            f"Strain `{ctx['rolling_48h_peaks']['peak_48h_mech_strain']}` | "
            f"ANS `{ctx['rolling_48h_peaks']['peak_48h_ans_cost']}`"
        )
        if ctx["deadlift_run_collisions"]:
            lines.append(f"- **HEUR-004 Collisions:** `{ctx['deadlift_run_collisions']}`")
        if act["missing_streams"]:
            lines.append(f"- **Missing Streams:** `{', '.join(act['missing_streams'])}`")
        return "\n".join(lines)

    win = brief["window"]
    lines.append(f"# Block Telemetry Brief: {win['start_date']} to {win['end_date']}")
    ing = brief["ingestion"]
    lines.append(
        f"- **Activities:** {ing['activities_in_window']} in window "
        f"(scanned {ing['files_scanned']}, dedup dropped {len(ing['dedup_dropped'])}, errors {len(ing['parse_errors'])})"
    )
    for sp in ("Run", "Bike", "Swim"):
        sd = brief["sports"][sp]
        t = sd["totals"]
        lines.append(
            f"- **{sp}:** {t['sessions']} sessions | {t['duration_min']} min | "
            f"TSS {t['tss']} | Strain {t['mech_strain']} | Mean EF `{sd['mean_ef']}` | Decoupling `{sd['mean_decoupling_pct']}%`"
        )
    st = brief["sports"]["Strength"]
    lines.append(
        f"- **Strength:** {st['session_count']} sessions | {st.get('total_working_sets', 0)} working sets | "
        f"BB share `{st.get('equipment_sets', {}).get('barbell_share_vs_db')}` | "
        f"Patterns `{st.get('movement_pattern_sets', {})}`"
    )
    cs = brief["cross_sport_summary"]
    pol = cs["polarity_80_20"]
    lines.append(
        f"- **80/20 Polarity:** Low `{pol['low_z1_z2_pct']}%` | Mod+High `{pol['mod_high_pct']}%` | "
        f"Zone X `{pol['zone_x_pct']}%`"
    )
    lines.append(f"- **48h Peaks:** `{cs['rolling_48h_peaks']}`")
    if cs["deadlift_run_collisions"]:
        lines.append(f"- **HEUR-004 Collisions:** `{cs['deadlift_run_collisions']}`")
    return "\n".join(lines)
