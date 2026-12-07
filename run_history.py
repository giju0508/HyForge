"""Small in-memory history of independent simulation result snapshots.

The UI may freely edit objects returned by a record's ``config``, ``dataframe``
or ``metrics`` properties: each access returns a defensive deep copy. This
keeps earlier calculations unchanged when inputs or displayed results change.
No calculation, Tk dependency, disk persistence or global state is required.
"""
from __future__ import annotations

import copy
import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from numbers import Integral, Real
from types import MappingProxyType
from typing import Any

import pandas as pd


def _copy_dataframe(frame: pd.DataFrame) -> pd.DataFrame:
    """Pandas deep=True alone does not copy mutable objects inside object cells."""
    result = frame.copy(deep=True)
    for position, dtype in enumerate(frame.dtypes):
        if dtype == object:
            result.isetitem(position, frame.iloc[:, position].map(copy.deepcopy))
    result.attrs = copy.deepcopy(frame.attrs)
    return result


def _config_value(config, key, default=""):
    return config.get(key, default) if isinstance(config, Mapping) else getattr(config, key, default)


def _finite_number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite number.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    return number


def _scalar_values(metrics):
    """Keep raw scalar values; unavailable/nonfinite numbers become None."""
    values = {}
    for key, value in metrics.items():
        if not isinstance(key, str):
            continue
        if value is None or isinstance(value, (str, bool)):
            values[key] = value
        elif isinstance(value, Integral):
            values[key] = int(value)
        elif isinstance(value, Real):
            value = float(value)
            values[key] = value if math.isfinite(value) else None
    return values


@dataclass(frozen=True, slots=True)
class RunRecord:
    """An immutable public record with defensively copied result payloads."""

    id: int
    label: str
    created_at: datetime
    eps_avg: float
    optimum: float | None
    _config: Any = field(repr=False, compare=False)
    _dataframe: pd.DataFrame = field(repr=False, compare=False)
    _metrics: dict = field(repr=False, compare=False)

    @property
    def config(self):
        return copy.deepcopy(self._config)

    @property
    def dataframe(self):
        return _copy_dataframe(self._dataframe)

    @property
    def metrics(self):
        return copy.deepcopy(self._metrics)

    @property
    def termination_reason(self):
        return self._dataframe.attrs.get(
            "termination_reason", self._metrics.get("termination_reason", "duration_reached")
        )

    @property
    def is_partial(self):
        return self.termination_reason == "combustion_model_limit"

    @property
    def scalar_metrics(self):
        """Read-only comparison values, without formatting or nested warnings.

        NaN/infinite numeric metrics map to None for safe rendering/export; the
        complete original metrics remain available through ``metrics``.
        """
        values = _scalar_values(self._metrics)
        # The dataframe is the authoritative solver result if a caller supplied
        # a stale summary dictionary; comparison must never hide a partial run.
        values["termination_reason"] = self.termination_reason
        return MappingProxyType(values)


class RunHistory:
    """Store up to six recent runs, ordered oldest to newest.

    ``get`` returns None for a missing/evicted ID. ``clear`` removes records but
    never reuses an ID, so UI selection IDs cannot silently refer to a new run.
    """

    MAX_CAPACITY = 6

    def __init__(self, capacity=6):
        if isinstance(capacity, bool) or not isinstance(capacity, Integral) or not 1 <= capacity <= self.MAX_CAPACITY:
            raise ValueError("History capacity must be an integer from 1 to 6.")
        self._capacity = int(capacity)
        self._records = deque(maxlen=self._capacity)
        self._next_id = 1

    @property
    def capacity(self):
        return self._capacity

    @property
    def records(self):
        return tuple(self._records)

    def __len__(self):
        return len(self._records)

    def append(self, cfg, df, metrics, eps_avg, optimum=None):
        if not isinstance(df, pd.DataFrame):
            raise TypeError("A run snapshot requires a pandas DataFrame.")
        if not isinstance(metrics, Mapping):
            raise TypeError("Run metrics must be a mapping.")
        expansion = _finite_number(eps_avg, "Average expansion ratio")
        optimum_value = None if optimum is None else _finite_number(optimum, "Reference optimum O/F")
        config = copy.deepcopy(cfg)
        dataframe = _copy_dataframe(df)
        metric_values = copy.deepcopy(dict(metrics))
        fuel = str(_config_value(config, "fuel_key", "custom")).upper()
        oxidizer = str(_config_value(config, "oxidizer_key", "gox")).upper()
        if oxidizer == "N2O":
            oxidizer += "(l, NBP)" if _config_value(config, "n2o_reference", "liquid_nbp") == "liquid_nbp" else "(g)"
        core = str(_config_value(config, "core_type", "unknown"))
        core_name = {"single": "Single port", "multiport": "Multiport", "finocyl": "Finocyl"}.get(core, core)
        run = RunRecord(
            id=self._next_id,
            label=f"#{self._next_id} · {fuel} / {oxidizer} · {core_name}",
            created_at=datetime.now(timezone.utc),
            eps_avg=expansion,
            optimum=optimum_value,
            _config=config,
            _dataframe=dataframe,
            _metrics=metric_values,
        )
        self._records.append(run)
        self._next_id += 1
        return run

    def get(self, run_id):
        if isinstance(run_id, bool) or not isinstance(run_id, Integral):
            return None
        return next((record for record in self._records if record.id == run_id), None)

    def clear(self):
        self._records.clear()
