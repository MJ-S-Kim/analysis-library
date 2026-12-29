"""Checks that every record is identified by a unique key."""

from collections.abc import Sequence

import pandas as pd

from shipcast.exceptions import InvalidInputError
from shipcast.quality._findings import finding, skipped, to_table
from shipcast.quality._inputs import (
    as_float,
    column_names,
    normalize_nulls,
    require_table,
    share_of,
)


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
            key columns are missing, key values are null, or several records
            share a key.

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
    keys = normalize_nulls(records[key])
    n_null = int(keys.isna().any(axis=1).sum())
    if n_null:
        raise InvalidInputError(f"key {key} is null in {n_null} of {len(records)} records")
    n_shared = int(keys.duplicated(keep=False).sum())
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
        Result table described in the module README.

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
            repeated names, the target is not numeric, or a column holds
            values that cannot be compared, such as lists.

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
        >>> summary["n_affected"].to_dict()
        {'Q101': 0, 'Q102': 1, 'Q103': 0, 'Q104': 1}
    """
    key = _validate_columns(records, key)
    if similar_on is None:
        similar_on = [column for column in records.columns if column not in key]
    else:
        similar_on = column_names(similar_on)
    require_table(records, [target, *similar_on], "records")
    volume = as_float(records, target)
    # Parts read separately can repeat index labels. Use positions for volume lookups.
    records = normalize_nulls(records)
    records.index = pd.RangeIndex(len(records))

    # Each check leaves out the rows counted before it, so that a row has a single explanation.
    null_key = records[key].isna().any(axis=1)
    try:
        copy = records.duplicated() & ~null_key
    except (TypeError, NotImplementedError) as error:
        # Arrow raises NotImplementedError for list columns instead of TypeError.
        raise InvalidInputError(f"records has values that cannot be compared: {error}") from error
    distinct = records[~null_key & ~copy]
    conflict = distinct.duplicated(key, keep=False)
    sound = distinct[~conflict]

    affected = {
        "Q101": null_key,
        "Q102": copy,
        "Q103": conflict.reindex(records.index, fill_value=False),
    }
    if similar_on:
        repeated = sound.duplicated(similar_on)
        affected["Q104"] = repeated.reindex(records.index, fill_value=False)
    rows = [
        finding(code, int(rows.sum()), len(records), target_share=share_of(volume, rows))
        for code, rows in affected.items()
    ]
    if not similar_on:
        rows.append(skipped("Q104", "no columns to compare outside the key"))
    return to_table(rows)


def _validate_columns(records: pd.DataFrame, key: Sequence[str]) -> list[str]:
    """Return the key as a list of distinct names after checking that its columns exist."""
    key = column_names(key)
    if not key:
        raise InvalidInputError("key must name at least one column")
    require_table(records, key, "records")
    return key
