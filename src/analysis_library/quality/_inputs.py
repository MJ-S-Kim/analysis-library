"""Input handling shared by the checks."""

from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd

from analysis_library.exceptions import InvalidInputError


def column_names(columns: Sequence[str]) -> list[str]:
    """Keep distinct names without splitting a single name into characters."""
    return [columns] if isinstance(columns, str) else list(dict.fromkeys(columns))


def require_table(data: pd.DataFrame, columns: Iterable[str], name: str) -> None:
    """Check that a table has rows, unambiguous names and the needed columns."""
    missing = sorted(set(columns) - set(data.columns))
    if missing:
        raise InvalidInputError(f"{name} is missing columns: {missing}")
    repeated = data.columns[data.columns.duplicated()].unique().tolist()
    if repeated:
        raise InvalidInputError(f"{name} has repeated column names: {repeated}")
    if data.empty:
        raise InvalidInputError(f"{name} is empty")


def require_datetime(data: pd.DataFrame, column: str) -> None:
    """Check that a column holds datetimes."""
    if not pd.api.types.is_datetime64_any_dtype(data[column].dtype):
        raise InvalidInputError(f"{column!r} must be a datetime column")


def as_float(data: pd.DataFrame, column: str) -> pd.Series:
    """Return a numeric column as float with a clean index and NaN for every null."""
    dtype = data[column].dtype
    if not pd.api.types.is_numeric_dtype(dtype) or pd.api.types.is_bool_dtype(dtype):
        raise InvalidInputError(f"{column!r} must be a numeric column")
    return pd.Series(data[column].to_numpy(dtype=float, na_value=np.nan))


def normalize_nulls(records: pd.DataFrame) -> pd.DataFrame:
    """Make NaN and NA agree for null checks and comparisons, and give rows a clean index."""
    # Parts read separately repeat their labels, and an index can share its name with a column.
    result = records.reset_index(drop=True)
    for name, dtype in records.dtypes.items():
        # Nullable pandas 2 and Arrow floats can store NaN separately from NA.
        if dtype.kind == "f" and isinstance(dtype, pd.api.extensions.ExtensionDtype):
            result[name] = result[name].astype(float)
    return result


def share_of(volume: pd.Series, affected: pd.Series) -> float:
    """Return the share of the total absolute volume held by the affected rows."""
    total = volume.abs().sum()
    # A single infinite quantity makes every share meaningless.
    return volume[affected].abs().sum() / total if 0 < total < np.inf else np.nan
