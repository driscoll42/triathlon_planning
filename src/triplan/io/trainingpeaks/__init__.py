"""TrainingPeaks integration package (split from the former single-file module in TASK-090).

Modules: ``common`` (env/logging), ``constants`` (category + zone tables), ``scrape`` (80/20 library),
``intervals`` (step parser + library payloads), ``calendar_payloads`` (plan-CSV calendar payloads),
``client`` (REST client + ADR-039 live-write gate), ``calendar_sync`` (week scheduling), ``cli``.
Every name the old module exposed is re-exported here so existing imports keep working.
"""

import time  # noqa: F401  (tests patch ``triplan.io.trainingpeaks.time.sleep``)

from triplan.io.trainingpeaks.calendar_payloads import (
    _clean_cell,
    _fallback_zone_description_from_library,
    _finite_or_none,
    _try_parse_calendar_structure,
    build_tp_calendar_workout_payload,
    load_plan_week_workouts,
)
from triplan.io.trainingpeaks.calendar_sync import (
    sync_plan_week_to_calendar,
)
from triplan.io.trainingpeaks.cli import (
    main,
    parse_cli_args,
)
from triplan.io.trainingpeaks.client import (
    LIVE_WRITES_ENV,
    LiveWritesDisabledError,
    TrainingPeaksClient,
    live_calendar_writes_enabled,
    require_live_calendar_writes,
)
from triplan.io.trainingpeaks.common import (
    SOURCE_URL,
    USER_AGENT,
    logger,
    tqdm,
)
from triplan.io.trainingpeaks.constants import (
    ALL_TARGET_CATEGORIES,
    DAY_OFFSETS,
    RUN_TARGET_CATEGORIES,
    SPORT_WORKOUT_TYPE_IDS,
    SWIM_TARGET_CATEGORIES,
    SWIM_ZONE_CSS_MULTIPLIERS,
    SWIM_ZONE_PACE_RANGES,
    TARGET_CATEGORIES,
    ZONE_PACE_RANGES,
    ZONE_POWER_MULTIPLIERS,
    ZONE_POWER_RANGES,
)
from triplan.io.trainingpeaks.intervals import (
    _calculate_block_length,
    _clean_private_keys,
    _parse_block,
    _parse_single_step,
    _split_respecting_parentheses,
    build_tp_workout_payload,
    calculate_estimated_metrics,
    calculate_swim_metrics,
    parse_intervals_to_tp_structure,
)
from triplan.io.trainingpeaks.scrape import (
    clean_description_text,
    fetch_8020_workouts,
    load_8020_swim_workouts_from_library,
)

__all__ = [
    "logger",
    "tqdm",
    "SOURCE_URL",
    "USER_AGENT",
    "RUN_TARGET_CATEGORIES",
    "SWIM_TARGET_CATEGORIES",
    "TARGET_CATEGORIES",
    "ALL_TARGET_CATEGORIES",
    "SPORT_WORKOUT_TYPE_IDS",
    "DAY_OFFSETS",
    "ZONE_POWER_RANGES",
    "ZONE_PACE_RANGES",
    "SWIM_ZONE_PACE_RANGES",
    "ZONE_POWER_MULTIPLIERS",
    "SWIM_ZONE_CSS_MULTIPLIERS",
    "clean_description_text",
    "fetch_8020_workouts",
    "load_8020_swim_workouts_from_library",
    "_parse_single_step",
    "_split_respecting_parentheses",
    "_parse_block",
    "_calculate_block_length",
    "_clean_private_keys",
    "parse_intervals_to_tp_structure",
    "calculate_estimated_metrics",
    "calculate_swim_metrics",
    "build_tp_workout_payload",
    "_fallback_zone_description_from_library",
    "_try_parse_calendar_structure",
    "_clean_cell",
    "_finite_or_none",
    "build_tp_calendar_workout_payload",
    "load_plan_week_workouts",
    "LIVE_WRITES_ENV",
    "LiveWritesDisabledError",
    "live_calendar_writes_enabled",
    "require_live_calendar_writes",
    "TrainingPeaksClient",
    "sync_plan_week_to_calendar",
    "parse_cli_args",
    "main",
]
