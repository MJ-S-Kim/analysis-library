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
        would **add** relative to the left table's total absolute volume.
        A left join doubles that volume when the share is 1.0. Null keys
        never match here, even though pandas would join them to each other.

    Raises:
        InvalidInputError: If a table is empty, columns are missing, a key is
            a number or date in only one table, ``relationship`` is unknown, or
            ``target`` is not numeric.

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
    _prepare_keys(left_key, right_key)

    # How many rows of each table hold the key of each row.
    in_left, in_right = _count_keys(left_key, right_key)
    of_left, of_right = slice(None, len(left)), slice(len(left), None)
    left_null, right_null = left_key.isna().any(axis=1), right_key.isna().any(axis=1)
    n_matches = pd.Series(in_right[of_left])
    unmatched = ~left_null & (n_matches == 0)
    repeated = n_matches > 1

    total = value.abs().sum()
    added = (value.abs() * (n_matches - 1))[repeated].sum()
    left_repeats, right_repeats = _REPEATS_ALLOWED[relationship]
    return to_table(
        [
            finding(
                "Q601", int(left_null.sum()), len(left), target_share=share_of(value, left_null)
            ),
            finding("Q602", int(right_null.sum()), len(right)),
            finding(
                "Q603", int(unmatched.sum()), len(left), target_share=share_of(value, unmatched)
            ),
            finding("Q604", int((~right_null & (in_left[of_right] == 0)).sum()), len(right)),
            _repeated_keys("Q605", in_left[of_left], left_repeats),
            _repeated_keys("Q606", in_right[of_right], right_repeats),
            finding(
                "Q607",
                int(repeated.sum()),
                len(left),
                target_share=added / total if 0 < total < np.inf else np.nan,
            ),
        ]
    )


def _count_keys(left: pd.DataFrame, right: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Count the rows of each table that hold the key of each row, left rows first."""
    both = pd.concat([left, right], ignore_index=True)
    number = both.groupby(list(both.columns), observed=True, sort=False).ngroup()
    # Keys containing a null have no number. pandas would join them to each other, but a
    # missing key is not a match, so they are counted as zero.
    number = number.fillna(-1).to_numpy(dtype=int)
    counts = []
    for part in (number[: len(left)], number[len(left) :]):
        per_key = np.bincount(part[part >= 0], minlength=number.max() + 1)
        # The extra last element is what number -1 selects.
        counts.append(np.append(per_key, 0)[number])
    return counts[0], counts[1]


def _repeated_keys(code: str, n_rows: np.ndarray, allowed: bool) -> dict:
    """Count records whose key repeats although the relationship forbids it."""
    if allowed:
        return skipped(code, "repeats are expected in this relationship")
    return finding(code, int((n_rows > 1).sum()), len(n_rows))


def _prepare_keys(left: pd.DataFrame, right: pd.DataFrame) -> None:
    """Check key types and preserve integer precision in the two working tables."""
    for name in left.columns:
        types = [
            dtype.categories.dtype if isinstance(dtype, pd.CategoricalDtype) else dtype
            for dtype in (left[name].dtype, right[name].dtype)
        ]
        for is_kind in (pd.api.types.is_numeric_dtype, pd.api.types.is_datetime64_any_dtype):
            if is_kind(types[0]) != is_kind(types[1]):
                raise InvalidInputError(
                    f"{name!r} has type {left[name].dtype} in left but {right[name].dtype} in "
                    "right; read codes as text in both"
                )
        # Concatenating signed and unsigned integers can round distinct IDs to one float.
        if {dtype.kind for dtype in types} == {"i", "u"}:
            left[name] = left[name].astype(object)
