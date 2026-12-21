"""Shared build state passed to every constraint builder (TASK-015, ADR-017)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, cast

import numpy as np

from triplan.solver.engine.carry_in import WeekCarryIn
from triplan.solver.engine.config import DAYS, MUSCLES, SPORTS, EngineOptions, LegacySpec, WeekConfig, WorkoutTable
from triplan.solver.engine.model import WeekModel
from triplan.solver.safety_constraints import ModelHooks, SafetyLimits, Tier1Registry, WorkoutSets

# ``X`` is allocated by calendar.add_variables before any builder reads it; the placeholder is never indexed.
_UNSET_ARRAY = np.empty((0, 7), dtype=np.int64)


@dataclass
class BuildContext:
    """Everything a builder needs: the model buffer, normalized inputs, and the variable registry.

    Builders read ``table`` / ``cfg`` / ``opt`` and write rows (and, for the calendar and goal
    declaration steps, columns) into ``model``. They never talk to HiGHS.
    """
    model: WeekModel
    table: WorkoutTable
    cfg: WeekConfig
    opt: EngineOptions
    limits: SafetyLimits
    sets: WorkoutSets
    allowed: Callable[[int, int], bool]

    sports: List[str] = field(default_factory=lambda: list(SPORTS))
    muscles: List[str] = field(default_factory=lambda: list(MUSCLES))
    days: List[int] = field(default_factory=lambda: list(DAYS))

    # variable registry (filled by calendar.add_variables / goals.declare_goals)
    X: np.ndarray = field(default_factory=lambda: _UNSET_ARRAY)                      # (N, 7) column index of x[i, d]
    s: Optional[np.ndarray] = None                       # (N,) column index of weekly selection s[i] = sum_d x[i, d]
    y: Dict[Tuple[str, int], int] = field(default_factory=dict)
    u: Dict[Tuple[str, int], int] = field(default_factory=dict)
    double: Dict[int, int] = field(default_factory=dict)
    rest: Dict[int, int] = field(default_factory=dict)
    brick: Dict[int, int] = field(default_factory=dict)
    z_split: int = -1                                    # column of the UL/HLM split binary (set by calendar.add_variables)
    goals: Dict[str, Any] = field(default_factory=dict)  # name -> SoftGoal | column index

    key: Optional[np.ndarray] = None                     # bool per workout: key session (TASK-019)
    variety: Optional[np.ndarray] = None                 # per-workout recency weight of the variety penalty (TASK-023)
    carry_in: Optional[Any] = None                       # engine.carry_in.WeekCarryIn (TASK-018)
    hooks: ModelHooks = field(default=cast(ModelHooks, None))  # set by orthopedic.add_tier0_safety before any use
    reg: Optional[Tier1Registry] = None
    run_share_model: Optional[Any] = None

    @property
    def legacy(self) -> LegacySpec:
        """The legacy day-scheduler inputs; only read by builders that run for ``legacy`` presets."""
        assert self.opt.legacy is not None, "legacy builders require EngineOptions.legacy"
        return self.opt.legacy

    @property
    def carry(self) -> WeekCarryIn:
        """The carry-in; only read by builders that run when ``carry_in`` is present."""
        assert self.carry_in is not None, "carry-in builders require ctx.carry_in"
        return self.carry_in

    @property
    def carry_load(self) -> Any:
        """``carry.load`` (the ``LoadCarryIn`` state); present whenever the carry-in is active."""
        load = self.carry.load
        assert load is not None, "load-dynamics builders require carry_in.load"
        return load

    @property
    def n(self) -> int:
        return self.table.n

    def x(self, i: int, d: int) -> int:
        return int(self.X[i, d])

    def x_cols(self, ids) -> np.ndarray:
        """Columns of workouts ``ids`` over all days, workout-major (day inner)."""
        return self.X[np.asarray(list(ids), dtype=np.int64)].ravel()

    def day_cols(self, ids, d: int) -> np.ndarray:
        return self.X[np.asarray(list(ids), dtype=np.int64), d]

    def per_week(self, vals: np.ndarray, ids=None) -> Tuple[np.ndarray, np.ndarray]:
        """(cols, values) of a per-workout coefficient vector summed over the week."""
        ids = np.arange(self.n) if ids is None else np.asarray(list(ids), dtype=np.int64)
        if self.s is not None:
            return self.s[ids], np.asarray(vals, dtype=np.float64)[ids]
        return self.X[ids].ravel(), np.repeat(np.asarray(vals, dtype=np.float64)[ids], 7)
