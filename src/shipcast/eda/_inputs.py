"""Input handling shared by the analyses."""

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

from shipcast.exceptions import InvalidInputError
from shipcast.quality._inputs import as_float, require_datetime, require_table
from shipcast.schema import PanelSchema


def panel_values(
    panel: pd.DataFrame, schema: PanelSchema, columns: Sequence[str] = ()
) -> pd.DataFrame:
    """Return keys, target and extra numeric columns with the values as floats."""
    keys, values = list(schema.keys), [schema.target, *columns]
    if not schema.series:
        raise InvalidInputError("schema.series must name at least one column")
    require_table(panel, [*keys, *values], "panel")
    require_datetime(panel, schema.time)
    result = panel[keys].reset_index(drop=True)
    if result.isna().any(axis=None):
        raise InvalidInputError("panel has null values in key columns")
    if result.duplicated().any():
        raise InvalidInputError("panel has more than one row per series and period")
    for name in values:
        result[name] = as_float(panel, name)
    if not np.isfinite(result[schema.target]).all():
        raise InvalidInputError(f"{schema.target!r} contains null or infinite values")
    return result


def all_periods(times: pd.Series, freq: str) -> pd.DatetimeIndex:
    """Return every period of the panel, or raise if one is absent from all series."""
    found = pd.DatetimeIndex(times.unique()).sort_values()
    expected = pd.date_range(found[0], found[-1], freq=freq, unit=found.unit)
    if not found.equals(expected):
        raise InvalidInputError(
            f"periods do not form a complete {freq!r} range "
            f"({len(found)} found, {len(expected)} expected)"
        )
    return expected


def total_series(panel: pd.DataFrame, schema: PanelSchema, column: str | None = None) -> pd.Series:
    """Sum one column over all series, giving one value per consecutive period."""
    column = column or schema.target
    values = panel_values(panel, schema, () if column == schema.target else (column,))
    all_periods(values[schema.time], schema.freq)
    if values[column].isna().any():
        raise InvalidInputError(f"{column!r} contains null values")
    return values.groupby(schema.time)[column].sum()


def require_columns(table: pd.DataFrame, by: Sequence[str]) -> list[str]:
    """Return grouping columns as a list after checking that they exist."""
    by = [by] if isinstance(by, str) else list(by)
    missing = sorted(set(by) - set(table.columns))
    if missing:
        raise InvalidInputError(f"missing grouping columns: {missing}")
    return by


def require_free_names(by: Sequence[str], results: Sequence[str]) -> None:
    """Reject grouping columns that a result column would overwrite or duplicate."""
    clash = sorted(set(by) & set(results))
    if clash:
        raise InvalidInputError(f"rename grouping columns that clash with results: {clash}")


def as_days(holidays: Sequence[date | str]) -> np.ndarray:
    """Convert holidays to the day type required by numpy."""
    return np.array([np.datetime64(day, "D") for day in holidays], dtype="datetime64[D]")
