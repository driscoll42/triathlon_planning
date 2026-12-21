"""80/20 workout-library scraping and the swim-library loader (TASK-002).

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import contextlib
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

import pandas as pd
import requests
from bs4 import BeautifulSoup

from triplan.io.trainingpeaks.common import SOURCE_URL, USER_AGENT, logger
from triplan.io.trainingpeaks.constants import ALL_TARGET_CATEGORIES, RUN_TARGET_CATEGORIES, SWIM_TARGET_CATEGORIES
from triplan.paths import DATA_DIR

# ============================================================================
# 1. Scraping & Parsing (fetch_8020_workouts)
# ============================================================================

def clean_description_text(desc: str) -> str:
    """Normalize HTML artifacts, spacing, and punctuation in description."""
    if not desc:
        return ""
    # Strip HTML tags
    desc = re.sub(r"<[^>]+>", " ", desc)
    # Ensure space between 'Zone' and digit (e.g. 'Zone3' -> 'Zone 3')
    desc = re.sub(r"Zone(\d)", r"Zone \1", desc, flags=re.I)
    # Normalize slashes
    desc = re.sub(r"\s*/\s*", " / ", desc)
    # Collapse multiple whitespaces
    desc = re.sub(r"\s+", " ", desc).strip()
    # Ensure comma after closing parenthesis if followed by next item
    desc = re.sub(r"\)\s*(?=[a-zA-Z0-9])", "), ", desc)
    return desc


def fetch_8020_workouts(
    url: str = SOURCE_URL,
    html_content: Optional[str] = None,
    target_categories: Optional[Dict[str, str]] = None,
    local_cache_file: Optional[str] = "workout_library.html",
    sport: str = "run",
) -> List[Dict[str, Any]]:
    """
    Fetch the 80/20 Workout Library page, filter rows for target categories,
    and extract workout metadata.

    Supports ``sport`` in ``("run", "swim", "all")``.
    """
    sport_norm = sport.lower().strip()
    if target_categories is None:
        if sport_norm == "swim":
            target_categories = SWIM_TARGET_CATEGORIES
        elif sport_norm == "all":
            target_categories = ALL_TARGET_CATEGORIES
        else:
            target_categories = RUN_TARGET_CATEGORIES

    if not html_content:
        # Check local cache first or fetch from web
        fetched = False
        try:
            logger.info("Fetching workout library from %s ...", url)
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
            if resp.status_code == 200:
                html_content = resp.text
                fetched = True
                # Cache response
                if local_cache_file:
                    try:
                        with open(local_cache_file, "w", encoding="utf-8") as f:
                            f.write(html_content)
                    except OSError:
                        pass
        except Exception as e:
            logger.warning("Could not fetch from URL (%s). Checking local cache...", e)

        if not fetched and local_cache_file and os.path.exists(local_cache_file):
            logger.info("Loading workout library from local file: %s", local_cache_file)
            with open(local_cache_file, encoding="utf-8") as f:
                html_content = f.read()

        if not html_content:
            raise RuntimeError(
                f"Failed to fetch {url} and no local cache ({local_cache_file}) available."
            )

    soup = BeautifulSoup(html_content, "html.parser")
    workouts: List[Dict[str, Any]] = []

    # Sort category keys descending by length so RLFF/RLI/RMI are checked before RL
    sorted_cat_keys = sorted(target_categories.keys(), key=len, reverse=True)

    tables = soup.find_all("table")
    for table in tables:
        rows = table.find_all("tr")
        for row in rows[1:]:
            cells = [
                cell.get_text(separator=" ", strip=True)
                for cell in row.find_all(["td", "th"])
            ]
            if not cells:
                continue

            raw_code = cells[0].strip()

            matched_cat = None
            matched_num = None
            for cat in sorted_cat_keys:
                m = re.match(rf"^({re.escape(cat)})(\d+)$", raw_code, re.I)
                if m:
                    matched_cat = cat
                    matched_num = int(m.group(2))
                    break

            if not matched_cat:
                continue

            raw_duration = cells[1].strip() if len(cells) > 1 else ""
            raw_description = cells[2].strip() if len(cells) > 2 else ""
            cleaned_description = clean_description_text(raw_description)

            # Format code with zero-padding (e.g., RCI01, RL01, RFF05)
            normalized_code = f"{matched_cat}{matched_num:02d}"
            cat_name = target_categories[matched_cat]
            title = f"{cat_name} {matched_num:02d}"

            # Parse table duration/distance
            total_duration_sec: Optional[int] = None
            total_distance_m: Optional[int] = None
            row_sport = "swim" if matched_cat in SWIM_TARGET_CATEGORIES else "run"

            if row_sport == "swim":
                if raw_duration:
                    with contextlib.suppress(IndexError, ValueError):
                        total_distance_m = round(float(re.findall(r"[\d\.]+", raw_duration)[0]))
            elif "mi" in raw_duration.lower():
                try:
                    miles_val = float(re.findall(r"[\d\.]+", raw_duration)[0])
                    total_distance_m = round(miles_val * 1609.344)
                except (IndexError, ValueError):
                    pass
            elif raw_duration:
                try:
                    minutes_val = float(re.findall(r"[\d\.]+", raw_duration)[0])
                    total_duration_sec = round(minutes_val * 60)
                except (IndexError, ValueError):
                    pass

            workouts.append({
                "code": normalized_code,
                "title": title,
                "sport": row_sport,
                "total_duration": total_duration_sec,
                "total_distance": total_distance_m,
                "description": cleaned_description,
                "category": matched_cat,
                "category_name": cat_name,
                "raw_code": raw_code,
                "raw_duration": raw_duration,
            })

    # Sort workouts by category and code number
    def sort_key(w: Dict[str, Any]) -> Tuple[str, int]:
        m = re.search(r"(\d+)$", w["code"])
        return (w["category"], int(m.group(1)) if m else 0)

    workouts.sort(key=sort_key)
    logger.info("Scraped %d target workouts across %d categories.", len(workouts), len(target_categories))
    return workouts


def load_8020_swim_workouts_from_library(
    csv_path: Optional[Path] = None,
    categories: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Ingest 80/20 swimming structured workouts from ``data/workout_library.csv``."""
    path = Path(csv_path) if csv_path is not None else (DATA_DIR / "workout_library.csv")
    df = pd.read_csv(path)
    swim_df = df[(df["sport"] == "Swim") & (df["provenance"] == "8020_library")].copy()
    target_cats = categories or SWIM_TARGET_CATEGORIES
    sorted_cat_keys = sorted(target_cats.keys(), key=len, reverse=True)

    workouts: List[Dict[str, Any]] = []
    for _, row in swim_df.iterrows():
        raw_code = str(row["code"]).strip()
        matched_cat = None
        matched_num = None
        for cat in sorted_cat_keys:
            m = re.match(rf"^({re.escape(cat)})(\d+)$", raw_code, re.I)
            if m:
                matched_cat = cat
                matched_num = int(m.group(2))
                break
        if matched_cat is None or matched_num is None:
            continue

        dist_cols = [c for c in ("z1_dist", "z2_dist", "z3_dist", "z4_dist", "z5_dist") if c in swim_df.columns]
        total_dist = sum(float(cast(Any, row[c]) or 0.0) for c in dist_cols)
        normalized_code = f"{matched_cat}{matched_num:02d}"
        cat_name = target_cats[matched_cat]
        workouts.append({
            "code": normalized_code,
            "title": f"{cat_name} {matched_num:02d}",
            "sport": "swim",
            "total_duration": None,
            "total_distance": round(total_dist) if total_dist > 0 else None,
            "description": clean_description_text(str(row.get("description") or "")),
            "category": matched_cat,
            "category_name": cat_name,
            "raw_code": raw_code,
            "raw_duration": str(round(total_dist)) if total_dist > 0 else "",
        })

    workouts.sort(key=lambda w: (w["category"], int(cast(re.Match, re.search(r"(\d+)$", w["code"]))[1])))
    return workouts


