"""Checks that every record is identified by a unique key."""

from collections.abc import Sequence

import numpy as np
import pandas as pd

from shipcast.exceptions import InvalidInputError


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
        InvalidInputError: If ``key`` is empty, its columns are missing or
            contain nulls, column names are repeated, or several records share
            a key.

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
    n_null = int(_has_null(records[key]).sum())
    if n_null:
        raise InvalidInputError(f"key {key} is null in {n_null} of {len(records)} records")
    n_shared = int(records.duplicated(key, keep=False).sum())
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
        count but not to the share.

        - ``Q101``: records with a null in the key.
        - ``Q102``: repeated copies of a fully identical record, not counting
          the first.
        - ``Q103``: records that share a key but differ in other columns.
        - ``Q104``: records whose key is sound but whose compared columns
          repeat an earlier record.

    Raises:
        InvalidInputError: If ``key`` is empty, columns are missing or have
            repeated names, the target is not numeric, or a column holds values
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
    # Rows are looked up by label below, and parts read separately repeat their labels.
    records = records.reset_index(drop=True)
    if similar_on is None:
        similar_on = [column for column in records.columns if column not in key]
    similar_on = list(similar_on)
    missing = sorted({target, *similar_on} - set(records.columns))
    if missing:
        raise InvalidInputError(f"records is missing columns: {missing}")
    if not pd.api.types.is_numeric_dtype(records[target]):
        raise InvalidInputError(f"{target!r} must be a numeric column")

    # Each check leaves out the rows counted before it, so that a row has a single explanation.
    null_key = _has_null(records[key])
    try:
        copy = records.duplicated() & ~null_key
    except TypeError as error:
        raise InvalidInputError(f"records has values that cannot be compared: {error}") from error
    distinct = records[~null_key & ~copy]
    conflict = distinct.duplicated(key, keep=False)
    sound = distinct[~conflict]

    # Convert first: the absolute value of -128 does not fit in int8.
    volume = pd.Series(records[target].to_numpy(dtype=float, na_value=np.nan)).abs()
    rows = [
        _summary_row("Q101", "null in key", volume[null_key], volume, "fail"),
        _summary_row("Q102", "identical records", volume[copy], volume, "fail"),
        _summary_row(
            "Q103", "same key, different values", volume[conflict[conflict].index], volume, "fail"
        ),
    ]
    if similar_on:
        repeated = sound.duplicated(similar_on)
        affected = volume[repeated[repeated].index]
        rows.append(_summary_row("Q104", "different key, same values", affected, volume, "review"))
    else:
        rows.append(("Q104", "different key, same values", "skipped", 0, np.nan))
    columns = ["code", "check", "status", "n_records", "target_share"]
    return pd.DataFrame(rows, columns=columns).set_index("code")


def _summary_row(
    code: str, check: str, affected: pd.Series, volume: pd.Series, status_if_found: str
) -> tuple[str, str, str, int, float]:
    """Describe the affected records in one row of the summary."""
    total = volume.sum()
    share = affected.sum() / total if total else np.nan
    return code, check, status_if_found if len(affected) else "ok", len(affected), share


def _has_null(columns: pd.DataFrame) -> pd.Series:
    """Tell for each row whether any of its values is null."""
    null = columns.isna()
    for name, dtype in columns.dtypes.items():
        # In nullable columns isna() can miss NaN, which pandas 2 keeps apart from NA.
        if dtype.kind == "f":
            null[name] |= np.isnan(columns[name].to_numpy(dtype=float, na_value=np.nan))
    return null.any(axis=1)


def _validate_columns(records: pd.DataFrame, key: Sequence[str]) -> list[str]:
    """Return the key as a list of distinct names after checking that its columns exist."""
    # A plain string would be split into characters.
    key = [key] if isinstance(key, str) else list(dict.fromkeys(key))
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
