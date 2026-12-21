"""Lifting-log window summary.

Split from the former single-file ``triplan.io.workout_review`` (TASK-090); behaviour unchanged.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from triplan.io.fit_ingest import (
    _safe_float,
)
from triplan.io.workout_review.fit_diagnostics import _round_opt
from triplan.paths import DATA_DIR
from triplan.physiology.athlete_profile import (
    CURRENT_ATHLETE,
)


def summarize_lifting_window(
    start_date: str,
    end_date: str,
    *,
    lifting_json: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Summarize structured lifting sessions from ``parsed_lifting_history.json`` in ``[start_date, end_date]``."""
    lpath = Path(lifting_json) if lifting_json is not None else DATA_DIR / "lifting" / "parsed_lifting_history.json"
    if not lpath.exists():
        return {
            "available": False,
            "source": str(lpath),
            "session_count": 0,
            "sessions": [],
        }

    raw = json.loads(lpath.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raw = raw.get("sessions", []) if isinstance(raw, dict) else []

    in_window = [
        s for s in raw
        if isinstance(s, dict) and s.get("date") and start_date <= str(s["date"]) <= end_date
    ]
    in_window.sort(key=lambda s: str(s["date"]))

    pattern_sets: Dict[str, int] = defaultdict(int)
    bb_sets = 0
    db_sets = 0
    other_sets = 0
    total_working_sets = 0
    total_tonnage = 0.0
    total_axial = 0.0
    max_session_axial = 0.0
    best_e1rm_by_lift: Dict[str, float] = {}
    heavy_dl_dates: List[str] = []
    heavy_sq_dates: List[str] = []
    compact_sessions: List[Dict[str, Any]] = []

    for sess in in_window:
        s_date = str(sess["date"])
        s_sets = int(sess.get("total_working_sets") or 0)
        s_tonnage = float(sess.get("total_working_tonnage_lbs") or 0.0)
        s_axial = float(sess.get("estimated_axial_load") or 0.0)
        total_working_sets += s_sets
        total_tonnage += s_tonnage
        total_axial += s_axial
        max_session_axial = max(max_session_axial, s_axial)

        for pat, cnt in (sess.get("movement_pattern_sets") or {}).items():
            pattern_sets[str(pat)] += int(cnt or 0)

        ex_summaries: List[Dict[str, Any]] = []
        for ex in sess.get("exercises") or []:
            ename = str(ex.get("exercise") or "")
            equip = str(ex.get("equipment") or "")
            sets_done = int(ex.get("sets_completed") or 0)
            e1rm = _safe_float(ex.get("best_e1rm_lbs"))
            top_wt = _safe_float(ex.get("top_weight_lbs"))

            if equip == "Barbell":
                bb_sets += sets_done
            elif equip == "Dumbbell":
                db_sets += sets_done
            else:
                other_sets += sets_done

            if e1rm is not None:
                prev = best_e1rm_by_lift.get(ename)
                if prev is None or e1rm > prev:
                    best_e1rm_by_lift[ename] = round(e1rm, 1)

            low_name = ename.lower()
            if "deadlift" in low_name and sets_done > 0 and s_date not in heavy_dl_dates:
                heavy_dl_dates.append(s_date)
            if "squat" in low_name and sets_done > 0 and s_date not in heavy_sq_dates:
                heavy_sq_dates.append(s_date)

            ex_summaries.append(
                {
                    "exercise": ename,
                    "pattern": ex.get("movement_pattern"),
                    "equipment": equip,
                    "sets": sets_done,
                    "top_set": ex.get("top_set"),
                    "top_weight_lbs": top_wt,
                    "best_e1rm_lbs": round(e1rm, 1) if e1rm is not None else None,
                }
            )

        compact_sessions.append(
            {
                "date": s_date,
                "sheets": sess.get("sheets_referenced") or [],
                "working_sets": s_sets,
                "working_tonnage_lbs": round(s_tonnage, 1),
                "estimated_axial_load": round(s_axial, 1),
                "movement_pattern_sets": dict(sess.get("movement_pattern_sets") or {}),
                "exercises": ex_summaries,
            }
        )

    bb_db_denom = bb_sets + db_sets
    bb_share = (bb_sets / bb_db_denom) if bb_db_denom > 0 else None

    return {
        "available": True,
        "source": str(lpath),
        "start_date": start_date,
        "end_date": end_date,
        "session_count": len(compact_sessions),
        "total_working_sets": total_working_sets,
        "total_working_tonnage_lbs": round(total_tonnage, 1),
        "total_axial_load": round(total_axial, 1),
        "max_session_axial_load": round(max_session_axial, 1),
        "movement_pattern_sets": dict(pattern_sets),
        "equipment_sets": {
            "barbell": bb_sets,
            "dumbbell": db_sets,
            "other": other_sets,
            "barbell_share_vs_db": _round_opt(bb_share, 3),
            "meets_60pct_barbell_rule": (bb_share >= CURRENT_ATHLETE.min_barbell_set_share) if bb_share is not None else None,
        },
        "best_e1rm_lbs": best_e1rm_by_lift,
        "deadlift_dates": heavy_dl_dates,
        "squat_dates": heavy_sq_dates,
        "sessions": compact_sessions,
    }
