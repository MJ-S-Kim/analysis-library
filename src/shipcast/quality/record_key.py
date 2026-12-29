"""Checks that every record is identified by a unique key."""

from collections.abc import Sequence
from typing import Literal

import numpy as np
import pandas as pd

from shipcast.exceptions import InvalidInputError

_CHECKS = {
    "Q101": ("null in key", "fail"),
    "Q102": ("identical records", "fail"),
    "Q103": ("same key, different values", "fail"),
    "Q104": ("different key, same values", "review"),
}
_SUMMARY_COLUMNS = ["code", "check", "status", "n_records", "target_share"]


def validate_record_key(records: pd.DataFrame, key: Sequence[str]) -> None:
    """Raise an error unless ``key`` identifies every record.

    Run this before any aggregation, which removes the key and hides duplicates
    in the totals. Only the key columns are used, so for a source read in parts,
    collect these columns from all parts and check them together.

    A row number added while loading always passes and hides real duplicates.
    Use identifiers that come from the source.

    Args:
        records: One row per record.
        key: Columns that together identify a record, such as a document number
            and its line number.

    Raises:
        InvalidInputError: If the table or key is empty, column names repeat,
            key columns are missing, key values are null or unhashable,
            or several records share a key.

    Examples:
        >>> import pandas as pd
        >>> from shipcast.quality import validate_record_key
        >>> records = pd.DataFrame({"document": ["D1", "D1"], "line": [1, 2]})
        >>> validate_record_key(records, ["document", "line"])
        >>> validate_record_key(records, ["document"])
        Traceback (most recent call last):
        ...
        shipcast.exceptions.InvalidInputError: key ['document'] is shared by 2 of 2 records
    """
    key = _validate_columns(records, key)
    keys = _normalize_nulls(records[key])
    n_null = int(keys.isna().any(axis=1).sum())
    if n_null:
        raise InvalidInputError(f"key {key} is null in {n_null} of {len(records)} records")
    n_shared = int(_duplicated(keys, key, keep=False).sum())
    if n_shared:
        raise InvalidInputError(f"key {key} is shared by {n_shared} of {len(records)} records")


def summarize_duplicates(
    records: pd.DataFrame,
    key: Sequence[str],
    *,
    target: str,
    similar_on: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Count possible duplicates by kind, without removing any.

    Args:
        records: One row per record, before any aggregation.
        key: Columns expected to identify a record.
        target: Numeric column used to express how much volume is affected.
        similar_on: Columns compared between records with different keys, such
            as date, product, customer and quantity. Defaults to every column
            outside ``key``.

    Returns:
        Table indexed by ``code``, with the following columns.

        - ``check``: what was counted.
        - ``status``: ``ok``, ``fail`` (the key cannot be used), ``review``
          (possibly legitimate) or ``skipped`` (nothing to compare).
        - ``n_records``: number of affected records.
        - ``target_share``: their share of the total absolute target. NaN if
          that total is zero.

        Each record is counted under the first code that applies, so the
        counts and shares can be added up. Records without a target add to the
        count but not to the share. Missing values compare equal within a column.

        - ``Q101``: records with a null in the key.
        - ``Q102``: repeated copies of a fully identical record, not counting
          the first.
        - ``Q103``: records that share a key but differ in other columns.
        - ``Q104``: among the remaining records, all but the first with the
          same values in the compared columns.

    Raises:
        InvalidInputError: If the table or key is empty, columns are missing or have
            repeated names, the target is nonnumeric or infinite, or a column holds values
            that cannot be compared, such as lists.

    Examples:
        >>> import pandas as pd
        >>> from shipcast.quality import summarize_duplicates
        >>> records = pd.DataFrame(
        ...     {
        ...         "document": ["D1", "D1", "D2", "D3"],
        ...         "product": ["A", "A", "A", "B"],
        ...         "shipped": [10, 10, 10, 20],
        ...     }
        ... )
        >>> summary = summarize_duplicates(records, ["document"], target="shipped")
        >>> summary["n_records"].to_dict()
        {'Q101': 0, 'Q102': 1, 'Q103': 0, 'Q104': 1}
    """
    key = _validate_columns(records, key)
    if similar_on is None:
        similar_on = [column for column in records.columns if column not in key]
    else:
        similar_on = _column_names(similar_on)
    missing = sorted({target, *similar_on} - set(records.columns))
    if missing:
        raise InvalidInputError(f"records is missing columns: {missing}")
    dtype = records[target].dtype
    if not pd.api.types.is_numeric_dtype(dtype) or pd.api.types.is_bool_dtype(dtype):
        raise InvalidInputError(f"{target!r} must be a numeric column")

    # Parts read separately can repeat index labels. Use positions for volume lookups.
    records = _normalize_nulls(records)
    records.index = pd.RangeIndex(len(records))
    # Convert first: the absolute value of -128 does not fit in int8.
    volume = pd.Series(records[target].to_numpy(dtype=float, na_value=np.nan)).abs()
    total = volume.sum()
    if np.isinf(total):
        raise InvalidInputError(f"{target!r} has infinite total absolute volume")

    # Each check leaves out the rows counted before it, so that a row has a single explanation.
    null_key = records[key].isna().any(axis=1)
    copy = _duplicated(records, list(records.columns)) & ~null_key
    distinct = records[~null_key & ~copy]
    conflict = _duplicated(distinct, key, keep=False)
    sound = distinct[~conflict]

    rows = [
        _summary_row("Q101", volume[null_key], total),
        _summary_row("Q102", volume[copy], total),
        _summary_row("Q103", volume[conflict[conflict].index], total),
    ]
    if similar_on:
        repeated = _duplicated(sound, similar_on)
        affected = volume[repeated[repeated].index]
        rows.append(_summary_row("Q104", affected, total))
    else:
        rows.append(("Q104", _CHECKS["Q104"][0], "skipped", 0, np.nan))
    return pd.DataFrame(rows, columns=_SUMMARY_COLUMNS).set_index("code")


def _summary_row(code: str, affected: pd.Series, total: float) -> tuple[str, str, str, int, float]:
    """Describe the affected records in one row of the summary."""
    check, status_if_found = _CHECKS[code]
    share = affected.sum() / total if total else np.nan
    return code, check, status_if_found if len(affected) else "ok", len(affected), share


def _normalize_nulls(records: pd.DataFrame) -> pd.DataFrame:
    """Make NaN and NA agree for both null checks and duplicate comparisons."""
    result = records.copy(deep=False)
    for name, dtype in records.dtypes.items():
        # Nullable pandas 2 and Arrow floats can store NaN separately from NA.
        if dtype.kind == "f" and isinstance(dtype, pd.api.extensions.ExtensionDtype):
            result[name] = records[name].astype(float)
    return result


def _duplicated(
    records: pd.DataFrame, columns: list[str], *, keep: Literal["first", False] = "first"
) -> pd.Series:
    """Use the same comparison rules for single and composite keys."""
    try:
        # pandas skips factorization for a single column. This accepts lists
        # and counts different null markers in an object column separately.
        if len(columns) == 1:
            codes, _ = pd.factorize(records[columns[0]])
            return pd.Series(codes, index=records.index).duplicated(keep=keep)
        return records.duplicated(columns, keep=keep)
    except (TypeError, NotImplementedError) as error:
        raise InvalidInputError(f"records has values that cannot be compared: {error}") from error


def _validate_columns(records: pd.DataFrame, key: Sequence[str]) -> list[str]:
    """Return the key as a list of distinct names after checking that its columns exist."""
    key = _column_names(key)
    if not key:
        raise InvalidInputError("key must name at least one column")
    missing = sorted(set(key) - set(records.columns))
    if missing:
        raise InvalidInputError(f"records is missing key columns: {missing}")
    repeated = records.columns[records.columns.duplicated()].unique().tolist()
    if repeated:
        raise InvalidInputError(f"records has repeated column names: {repeated}")
    if records.empty:
        raise InvalidInputError("records is empty")
    return key


def _column_names(columns: Sequence[str]) -> list[str]:
    """Keep distinct names without splitting a single name into characters."""
    return [columns] if isinstance(columns, str) else list(dict.fromkeys(columns))
