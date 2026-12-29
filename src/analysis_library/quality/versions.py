"""Checks on the publication history of plans."""

from collections.abc import Sequence

import pandas as pd

from analysis_library.exceptions import InvalidInputError
from analysis_library.quality._findings import finding, skipped, to_table
from analysis_library.quality._inputs import (
    column_names,
    normalize_nulls,
    require_datetime,
    require_table,
)


def check_versions(
    plans: pd.DataFrame, *, keys: Sequence[str], period: str, published_at: str
) -> pd.DataFrame:
    """Check whether plans can be reconstructed as they were known in the past.

    If most plans have a single version (``Q504``), earlier revisions were
    probably overwritten. Models that use such plans look better in a backtest
    than they will be in practice.

    Args:
        plans: One row per plan and published version.
        keys: Columns that identify a plan, including ``period`` and excluding
            ``published_at``, which distinguishes its versions.
        period: Datetime column with the first day of the planned period.
        published_at: Datetime column with the publication time of a version.

    Returns:
        Result table described in the module README, with codes ``Q501`` to
        ``Q504``.

    Raises:
        InvalidInputError: If the table is empty, columns are missing or have a
            wrong type, only one time column has a time zone, the plan keys
            omit ``period`` or include ``published_at``, or a key is null.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.quality import check_versions
        >>> plans = pd.DataFrame(
        ...     {
        ...         "month": pd.to_datetime(["2026-05-01", "2026-05-01", "2026-06-01"]),
        ...         "published": pd.to_datetime(["2026-04-10", "2026-05-12", "2026-05-12"]),
        ...     }
        ... )
        >>> found = check_versions(
        ...     plans, keys=["month"], period="month", published_at="published"
        ... )
        >>> found["n_affected"].to_dict()
        {'Q501': 0, 'Q502': 0, 'Q503': 1, 'Q504': 1}
    """
    keys = column_names(keys)
    if period not in keys:
        raise InvalidInputError(f"keys must include the period column {period!r}")
    if published_at in keys:
        raise InvalidInputError(f"keys must exclude the publication time {published_at!r}")
    require_table(plans, [*keys, published_at], "plans")
    for column in (period, published_at):
        require_datetime(plans, column)
    plans = normalize_nulls(plans[[*keys, published_at]])
    if plans[keys].isna().any(axis=None):
        raise InvalidInputError("plans has null values in keys")

    published = plans[published_at]
    dated = plans[published.notna()]
    rows = [finding("Q501", int(published.isna().sum()), len(plans), column=published_at)]
    if dated.empty:
        reason = "no publication times"
        return to_table(rows + [skipped(code, reason) for code in ("Q502", "Q503", "Q504")])

    # Compare pandas and Arrow timestamps on the same footing.
    times = pd.DatetimeIndex(dated[published_at])
    starts = pd.DatetimeIndex(dated[period])
    if (times.tz is None) != (starts.tz is None):
        raise InvalidInputError("period and published_at must both have a time zone or neither")
    late = times > starts
    n_versions = dated.drop_duplicates().groupby(keys, observed=True).size()
    rows += [
        finding("Q502", int(dated.duplicated().sum()), len(plans), column=published_at),
        finding("Q503", int(late.sum()), len(plans), column=published_at),
        finding("Q504", int((n_versions == 1).sum()), len(n_versions), column=published_at),
    ]
    return to_table(rows)
