"""80/20 category maps, TrainingPeaks sport ids and zone/pace/power tables.

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

from typing import Dict, Tuple

# Target 80/20 running categories
RUN_TARGET_CATEGORIES: Dict[str, str] = {
    "RCI": "Run Cruise Intervals",
    "RFF": "Run Fast Finish",
    "RHR": "Run Hill Repeats",
    "RL": "Run Long",
    "RLFF": "Run Long Fast Finish",
    "RLI": "Run Long Intervals",
    "RMI": "Run Mixed Intervals",
    "RSP": "Run Speed Play",
    "RT": "Run Tempo",
}

# Target 80/20 swimming categories
SWIM_TARGET_CATEGORIES: Dict[str, str] = {
    "SRe": "Swim Recovery",
    "SF": "Swim Foundation",
    "SAe": "Swim Aerobic",
    "SCI": "Swim Cruise Intervals",
    "ST": "Swim Tempo",
    "SMI": "Swim Mixed Intervals",
    "SSI": "Swim Speed Intervals",
    "SSP": "Swim Speed Play",
    "STa": "Swim Taper",
    "STT": "Swim Time Trial",
}

# Backwards-compatible default alias
TARGET_CATEGORIES: Dict[str, str] = RUN_TARGET_CATEGORIES
ALL_TARGET_CATEGORIES: Dict[str, str] = {**RUN_TARGET_CATEGORIES, **SWIM_TARGET_CATEGORIES}

SPORT_WORKOUT_TYPE_IDS: Dict[str, int] = {
    "swim": 1,
    "bike": 2,
    "run": 3,
    "brick": 4,
    "strength": 9,
}

DAY_OFFSETS: Dict[str, int] = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}

# 8020 Running Power ranges (% of rFTP / Running FTP)
ZONE_POWER_RANGES: Dict[int, Tuple[int, int]] = {
    1: (50, 76),
    2: (76, 88),
    3: (94, 100),
    4: (103, 120),
    5: (120, 150),
}

# 80/20 Running pace ranges (% of Threshold Pace)
ZONE_PACE_RANGES: Dict[int, Tuple[int, int]] = {
    1: (73, 83),
    2: (84, 91),
    3: (92, 99),
    4: (100, 104),
    5: (105, 111),
}

# 80/20 Swimming pace ranges (% of Critical Swim Speed / CSS)
SWIM_ZONE_PACE_RANGES: Dict[int, Tuple[int, int]] = {
    1: (75, 84),
    2: (84, 91),
    3: (96, 100),
    4: (101, 107),
    5: (108, 115),
}

# 80/20 Power/Pace multipliers for TSS/IF estimation
ZONE_POWER_MULTIPLIERS: Dict[int, float] = {
    1: 0.63,
    2: 0.82,
    3: 0.97,
    4: 1.115,
    5: 1.35,
}

# 80/20 Swim CSS speed multipliers for sTSS/sIF calibration (matches triVariables & library.build)
SWIM_ZONE_CSS_MULTIPLIERS: Dict[int, float] = {
    1: 0.795,
    2: 0.875,
    3: 0.98,
    4: 1.04,
    5: 1.10,
}

