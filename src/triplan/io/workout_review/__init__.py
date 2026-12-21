"""Post-workout and multi-week block diagnostic brief generator (PRD-003), split into a package in TASK-090.

``fit_diagnostics`` (FIT streams, laps, planned matching), ``lifting`` (lifting-log window), ``brief`` (block brief
assembly + safety checks), ``render`` (markdown), ``cli`` (``python -m triplan.io.workout_review``). Every name the
old single module exposed (including ``_`` helpers used by tests and ``control.coach``) is re-exported here.
"""

from __future__ import annotations

from triplan.io.workout_review.brief import (  # noqa: F401
    _check_deadlift_run_collisions,
    _rolling_48h_peaks,
    _select_fit_files_for_window,
    build_review_brief,
)
from triplan.io.workout_review.cli import (  # noqa: F401
    main,
)
from triplan.io.workout_review.fit_diagnostics import (  # noqa: F401
    _DATE_PREFIX_RE,
    _extract_stream_and_laps,
    _round_opt,
    _split_half_stats,
    analyze_fit_diagnostics,
    match_planned_workout,
)
from triplan.io.workout_review.lifting import (  # noqa: F401
    summarize_lifting_window,
)
from triplan.io.workout_review.render import (  # noqa: F401
    format_brief_markdown,
)
