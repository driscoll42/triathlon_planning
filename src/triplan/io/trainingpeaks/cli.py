"""Command-line controller for the 80/20 library sync.

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import argparse
import json
import os
import re
import sys
from typing import Any, Dict, List, cast

from triplan.io.trainingpeaks.client import TrainingPeaksClient
from triplan.io.trainingpeaks.common import SOURCE_URL, logger, tqdm
from triplan.io.trainingpeaks.constants import ALL_TARGET_CATEGORIES, RUN_TARGET_CATEGORIES, SWIM_TARGET_CATEGORIES
from triplan.io.trainingpeaks.intervals import build_tp_workout_payload
from triplan.io.trainingpeaks.scrape import fetch_8020_workouts, load_8020_swim_workouts_from_library
from triplan.paths import DATA_DIR

# ============================================================================
# 4. Main Controller & Execution Modes
# ============================================================================

def parse_cli_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape missing 80/20 running workouts and sync to TrainingPeaks Workout Library."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=None,
        help="Scrape and generate payloads into preview JSON without uploading (default mode).",
    )
    mode_group.add_argument(
        "--push",
        action="store_true",
        default=False,
        help="Execute upload to TrainingPeaks Exercise Library.",
    )
    parser.add_argument(
        "--sport",
        type=str,
        choices=["run", "swim", "all"],
        default="run",
        help="Sport library to sync: 'run', 'swim', or 'all' (default: 'run').",
    )
    parser.add_argument(
        "--from-library",
        action="store_true",
        default=False,
        help="Ingest swim workouts from canonical data/workout_library.csv instead of scraping HTML.",
    )
    parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="Optional single category filter (e.g., 'RCI', 'RL', 'SCI', 'SF').",
    )
    parser.add_argument(
        "--metric",
        type=str,
        choices=["power", "pace"],
        default="power",
        help="Target intensity metric: 'power' (percentOfFtp) or 'pace' (percentOfThresholdPace). Default: 'power'.",
    )
    default_output = str(DATA_DIR / "parsed_workouts_preview.json")
    default_cache = str(DATA_DIR / "workout_library.html")

    parser.add_argument(
        "--output",
        type=str,
        default=default_output,
        help=f"Output JSON file for generated payloads (default: '{default_output}').",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Force upload/update even if workout already matches target metric in the TP library.",
    )
    parser.add_argument(
        "--source-url",
        type=str,
        default=SOURCE_URL,
        help="80/20 Workout Library URL.",
    )
    parser.add_argument(
        "--html-cache",
        type=str,
        default=default_cache,
        help=f"Local HTML cache file path (default: '{default_cache}').",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_cli_args()

    # Determine execution mode: CLI flag takes precedence, then env var DRY_RUN, default True (dry-run)
    env_dry_run_str = os.getenv("DRY_RUN", "True").strip().lower()
    env_dry_run = env_dry_run_str not in ("false", "0", "no")

    if args.push:
        push_mode = True
    elif args.dry_run:
        push_mode = False
    else:
        push_mode = not env_dry_run
    dry_run = not push_mode

    # Read credentials
    auth_cookie = os.getenv("TP_AUTH_COOKIE", "").strip()
    library_id_str = os.getenv("TP_LIBRARY_ID", "").strip()

    # Determine target categories
    if args.sport == "swim":
        target_cats = SWIM_TARGET_CATEGORIES
    elif args.sport == "all":
        target_cats = ALL_TARGET_CATEGORIES
    else:
        target_cats = RUN_TARGET_CATEGORIES

    if args.category:
        cat_match = next(
            (k for k in target_cats if k.lower() == args.category.strip().lower()),
            None,
        )
        if cat_match is None:
            logger.error(
                "Invalid category '%s'. Must be one of: %s",
                args.category, ", ".join(target_cats.keys())
            )
            sys.exit(1)
        target_cats = {cat_match: target_cats[cat_match]}

    effective_metric = "pace" if args.sport == "swim" else args.metric
    target_intensity_metric = "percentOfFtp" if effective_metric == "power" else "percentOfThresholdPace"

    print("=" * 70)
    print("  80/20 ENDURANCE -> TRAININGPEAKS WORKOUT LIBRARY SYNC")
    print("=" * 70)
    print(f"Mode              : {'PUSH (Upload/Update TrainingPeaks)' if push_mode else 'DRY RUN (Preview only)'}")
    print(f"Sport             : {args.sport.upper()}")
    print(f"Target Metric     : {effective_metric.upper()} ({target_intensity_metric})")
    print(f"Categories        : {', '.join(target_cats.keys())}")
    print(f"TP Library ID     : {library_id_str if library_id_str else '[Not Set]'}")
    print(f"TP Auth Cookie    : {'[Present]' if auth_cookie else '[Missing]'}")
    print(f"Preview Output    : {args.output}")
    print("=" * 70)

    # 1. Scrape & parse 80/20 workouts
    if args.from_library and args.sport == "swim":
        scraped_workouts = load_8020_swim_workouts_from_library(categories=target_cats)
    else:
        scraped_workouts = fetch_8020_workouts(
            url=args.source_url,
            target_categories=target_cats,
            local_cache_file=args.html_cache,
            sport=args.sport,
        )

    if not scraped_workouts:
        logger.error("No workouts found matching the specified categories.")
        sys.exit(1)

    # 2. Build structured TrainingPeaks payloads
    dummy_library_id = int(library_id_str) if (library_id_str and library_id_str.isdigit()) else 0
    payloads: List[Dict[str, Any]] = []

    for wkt in scraped_workouts:
        try:
            w_metric = "pace" if wkt.get("sport") == "swim" else args.metric
            payload = build_tp_workout_payload(wkt, dummy_library_id, metric=w_metric)
            payloads.append(payload)
        except Exception as e:
            logger.error("Failed to build TP payload for %s: %s", wkt["code"], e)

    logger.info("Successfully generated %d structured workout payloads (%s).", len(payloads), args.metric)

    # Always write preview JSON
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(payloads, f, indent=2)
    logger.info("Saved preview payloads to: %s", os.path.abspath(args.output))

    # If dry-run, stop here
    if dry_run:
        print("\n" + "=" * 70)
        print("DRY RUN COMPLETE")
        print(f"Generated {len(payloads)} workout payloads saved to '{args.output}'.")
        print("To push/align these workouts in TrainingPeaks, run with: python sync_8020_to_tp.py --push")
        print("=" * 70)
        return

    # Push Mode: Validate credentials
    if not auth_cookie or not library_id_str:
        logger.error(
            "Missing credentials for --push mode! Please set TP_AUTH_COOKIE and "
            "TP_LIBRARY_ID in your environment or a .env / trainingpeak.env file."
        )
        sys.exit(1)

    library_id = int(library_id_str)
    # Re-stamp correct library_id if it differed
    for p in payloads:
        p["exerciseLibraryId"] = library_id

    client = TrainingPeaksClient(auth_cookie=auth_cookie, library_id=library_id)

    # Fetch existing library items to avoid creating duplicates and detect items to update
    auth_ok, existing_items = client.get_library_items()
    if not auth_ok:
        logger.error(
            "\n" + "=" * 70 + "\n"
            "AUTHENTICATION ERROR (HTTP 401 Unauthorized)\n"
            "Your 'Production_tpAuth' cookie has expired.\n\n"
            "How to fix:\n"
            "1. Log in to https://app.trainingpeaks.com in your web browser.\n"
            "2. Open Developer Tools (F12) -> Application -> Cookies -> https://app.trainingpeaks.com\n"
            "3. Copy the value of 'Production_tpAuth'.\n"
            "4. Paste it into trainingpeak.env or .env as TP_AUTH_COOKIE=\"<new_value>\".\n"
            "5. Re-run: python sync_8020_to_tp.py --push\n" + "=" * 70
        )
        sys.exit(1)

    # Map existing items by name and normalized name
    existing_items_map: Dict[str, Dict[str, Any]] = {}
    for it in existing_items:
        name = it.get("itemName")
        if name:
            existing_items_map[name] = it
            norm_name = re.sub(r"([A-Za-z]+)0+(\d+)", r"\1\2", name)
            existing_items_map[norm_name] = it

    logger.info("Found %d existing items in TrainingPeaks library.", len(existing_items))

    # Execute upload / update
    uploaded_count = 0
    updated_count = 0
    skipped_count = 0
    failed_count = 0

    print(f"\nStarting batch sync (aligning to {args.metric.upper()})...")
    iterator = tqdm(payloads, desc="Syncing workouts", unit="wkt") if tqdm else payloads

    for idx, payload in enumerate(iterator):
        wkt_code = payload["itemName"]
        raw_code = re.sub(r"([A-Za-z]+)0+(\d+)", r"\1\2", wkt_code)

        existing_item = existing_items_map.get(wkt_code) or existing_items_map.get(raw_code)

        if existing_item:
            item_id = existing_item.get("exerciseLibraryItemId")
            curr_metric = (existing_item.get("structure") or {}).get("primaryIntensityMetric")

            # If already matches target metric and not forced, skip
            if curr_metric == target_intensity_metric and not args.force:
                if not tqdm:
                    print(f"[{idx+1}/{len(payloads)}] [SKIP] {wkt_code} already aligned with {target_intensity_metric}.")
                skipped_count += 1
                continue

            # Update existing item in-place
            payload["exerciseLibraryItemId"] = item_id
            success, msg = client.update_workout(cast(int, item_id), payload)
            if success:
                if not tqdm:
                    print(f"[{idx+1}/{len(payloads)}] [UPDATE] {wkt_code} (ID: {item_id}) -> {target_intensity_metric}")
                updated_count += 1
            else:
                if not tqdm:
                    print(f"[{idx+1}/{len(payloads)}] [FAIL] {wkt_code} update failed: {msg}")
                logger.error("Failed to update %s: %s", wkt_code, msg)
                failed_count += 1
                if "401" in msg:
                    logger.error("Authentication expired during update. Aborting.")
                    break
        else:
            # Create new workout item
            success, msg = client.upload_workout(payload)
            if success:
                if not tqdm:
                    print(f"[{idx+1}/{len(payloads)}] [OK] {wkt_code}: {msg}")
                uploaded_count += 1
            else:
                if not tqdm:
                    print(f"[{idx+1}/{len(payloads)}] [FAIL] {wkt_code}: {msg}")
                logger.error("Failed to upload %s: %s", wkt_code, msg)
                failed_count += 1
                if "401" in msg:
                    logger.error("Authentication expired during upload. Aborting.")
                    break

    print("\n" + "=" * 70)
    print("SYNC SUMMARY")
    print("=" * 70)
    print(f"Total Processed       : {len(payloads)}")
    print(f"Successfully Created  : {uploaded_count}")
    print(f"Successfully Updated  : {updated_count}")
    print(f"Skipped (Aligned)     : {skipped_count}")
    print(f"Failed                : {failed_count}")
    print("=" * 70)
