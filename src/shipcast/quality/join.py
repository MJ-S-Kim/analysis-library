"""Checks to run before joining two tables."""

from collections.abc import Sequence

import numpy as np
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

_REPEATS_ALLOWED = {
    "one_to_one": (False, False),
    "many_to_one": (True, False),
    "one_to_many": (False, True),
}


def check_join(
    left: pd.DataFrame,
    right: pd.DataFrame,
    *,
    on: Sequence[str],
    relationship: str,
    target: str,
) -> pd.DataFrame:
    """Check what a join would lose or repeat, without joining.

    Args:
        left: Table whose records should be kept, such as shipments.
        right: Table that adds columns to it.
        on: Key columns, which must have the same names in both tables.
        relationship: Expected relationship from left to right:
            ``"one_to_one"``, ``"many_to_one"`` or ``"one_to_many"``.
        target: Numeric column of ``left`` whose total must not change.

    Returns:
        Result table described in the module README, with codes ``Q601`` to
        ``Q607``. For ``Q607``, ``target_share`` is the volume that the join
        would **add** relative to the total, so 1.0 means a doubled total.

    Raises:
        InvalidInputError: If a table is empty, columns are missing, a key is
            text in one table and numeric in the other, ``relationship`` is
            unknown, or ``target`` is not numeric.

    Examples:
        >>> import pandas as pd
        >>> from shipcast.quality import check_join
        >>> shipments = pd.DataFrame({"document": ["D1", "D2"], "shipped": [10, 30]})
        >>> details = pd.DataFrame({"document": ["D1", "D1"], "box": [1, 2]})
        >>> found = check_join(
        ...     shipments, details, on=["document"], relationship="one_to_one", target="shipped"
        ... )
        >>> found.loc[["Q603", "Q606", "Q607"], "n_affected"].tolist()
        [1, 2, 1]
        >>> float(found.loc["Q607", "target_share"])
        0.25
    """
    on = column_names(on)
    if not on:
        raise InvalidInputError("on must name at least one column")
    if relationship not in _REPEATS_ALLOWED:
        raise InvalidInputError(f"relationship must be one of {sorted(_REPEATS_ALLOWED)}")
    require_table(left, [*on, target], "left")
    require_table(right, on, "right")
    value = as_float(left, target)
    left_key, right_key = normalize_nulls(left[on]), normalize_nulls(right[on])
    _require_same_kind(left_key, right_key)

    left_null, right_null = _null_rows(left_key), _null_rows(right_key)
    n_right_matches = _count_matches(left_key, right_key[~right_null.to_numpy()], left_null)
    n_left_matches = _count_matches(right_key, left_key[~left_null.to_numpy()], right_null)
    left_repeats, right_repeats = _REPEATS_ALLOWED[relationship]

    unmatched = ~left_null & (n_right_matches == 0)
    repeated = n_right_matches > 1
    total = value.abs().sum()
    added = (value.abs() * (n_right_matches - 1))[repeated].sum()
    return to_table(
        [
            finding(
                "Q601", int(left_null.sum()), len(left), target_share=share_of(value, left_null)
            ),
            finding("Q602", int(right_null.sum()), len(right)),
            finding(
                "Q603", int(unmatched.sum()), len(left), target_share=share_of(value, unmatched)
            ),
            finding("Q604", int((~right_null & (n_left_matches == 0)).sum()), len(right)),
            _repeated_keys("Q605", left_key, left_null, left_repeats),
            _repeated_keys("Q606", right_key, right_null, right_repeats),
            finding(
                "Q607",
                int(repeated.sum()),
                len(left),
                target_share=added / total if total else np.nan,
            ),
        ]
    )


def _null_rows(key: pd.DataFrame) -> pd.Series:
    """Mark rows with a null in the key."""
    return pd.Series(key.isna().any(axis=1).to_numpy())


def _count_matches(key: pd.DataFrame, other: pd.DataFrame, is_null: pd.Series) -> pd.Series:
    """Count the rows of ``other`` that match each row of ``key``."""
    names = list(key.columns)
    counts = other.groupby(names, observed=True).size().rename("_n_matches").reset_index()
    matches = key.merge(counts, on=names, how="left")["_n_matches"]
    # pandas joins null to null, but a missing key is not a match.
    return matches.fillna(0).astype(int).mask(is_null, 0)


def _repeated_keys(code: str, key: pd.DataFrame, is_null: pd.Series, allowed: bool) -> dict:
    """Count records whose key repeats although the relationship forbids it."""
    if allowed:
        return skipped(code, "repeats are expected in this relationship")
    repeated = pd.Series(key.duplicated(keep=False).to_numpy()) & ~is_null
    return finding(code, int(repeated.sum()), len(key))


def _require_same_kind(left: pd.DataFrame, right: pd.DataFrame) -> None:
    """Reject keys that can never match because only one side is numeric."""
    for name in left.columns:
        kinds = [pd.api.types.is_numeric_dtype(table[name].dtype) for table in (left, right)]
        if kinds[0] != kinds[1]:
            raise InvalidInputError(
                f"{name!r} is numeric in one table only; read codes as text in both"
            )
