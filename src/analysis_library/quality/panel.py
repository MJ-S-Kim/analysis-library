"""Checks on the completeness of a panel."""

import pandas as pd

from analysis_library.exceptions import InvalidInputError
from analysis_library.quality._findings import finding, skipped, to_table
from analysis_library.quality._inputs import (
    as_float,
    normalize_nulls,
    require_datetime,
    require_table,
    share_of,
)
from analysis_library.schema import PanelSchema


def check_panel(
    panel: pd.DataFrame, schema: PanelSchema, *, min_periods: int, inactive_periods: int
) -> pd.DataFrame:
    """Check whether the series of a panel are complete and long enough.

    Use a panel built **without** ``fill_value``. Once gaps are filled with
    zeros, "no demand" and "no data" cannot be told apart, and ``Q401`` and
    ``Q402`` are always ``ok``.

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        min_periods: Number of periods a series needs, from its first nonzero
            value to the end of the panel. It has no default because it depends
            on the frequency and the model.
        inactive_periods: Number of periods without a nonzero value at the
            start or end of the panel after which a series counts as starting
            late or stopped.

    Returns:
        Result table described in the module README, with codes ``Q401`` to
        ``Q406``. Series that are always zero are excluded from ``Q403``
        through ``Q405``, but can still have gaps (``Q402``).

    Raises:
        InvalidInputError: If the table is empty, columns are missing or have a
            wrong type, keys or targets are null, a key repeats, a time does
            not match ``schema.freq``, or a parameter is less than 1.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.quality import check_panel
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": ["A", "A", "A", "B"],
        ...         "month": pd.to_datetime(
        ...             ["2026-01-01", "2026-02-01", "2026-04-01", "2026-04-01"]
        ...         ),
        ...         "shipped": [1, 2, 3, 4],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product",), freq="MS"
        ... )
        >>> found = check_panel(panel, schema, min_periods=2, inactive_periods=2)
        >>> found["n_affected"].to_dict()
        {'Q401': 1, 'Q402': 0, 'Q403': 1, 'Q404': 0, 'Q405': 1, 'Q406': 0}
    """
    if min_periods < 1 or inactive_periods < 1:
        raise InvalidInputError("min_periods and inactive_periods must be at least 1")
    value, series, position, n_periods = _locate(panel, schema)
    n_series = int(series.max()) + 1

    present = position.unique()
    absent = pd.Index(range(n_periods)).difference(present)
    extent = position.groupby(series).agg(["min", "max", "size"])
    # Only count periods that other series have, since the rest are already in Q401.
    available = pd.Series(1, index=present).reindex(range(n_periods), fill_value=0).cumsum()
    first_row, last_row = available.loc[extent["min"]], available.loc[extent["max"]]
    n_expected = last_row.to_numpy() - first_row.to_numpy() + 1
    n_gaps = int((n_expected - extent["size"]).sum())

    active = position[value != 0].groupby(series[value != 0]).agg(["min", "max"])
    always_zero = pd.Index(range(n_series)).difference(active.index)
    flagged = {
        "Q403": active.index[active["min"] >= inactive_periods],
        "Q404": active.index[active["max"] < n_periods - inactive_periods],
        "Q405": active.index[n_periods - active["min"] < min_periods],
        "Q406": always_zero,
    }
    rows = [
        finding("Q401", len(absent), n_periods),
        finding("Q402", n_gaps, int(n_expected.sum())),
    ]
    for code, members in flagged.items():
        if active.empty and code != "Q406":
            rows.append(skipped(code, "no series with a nonzero value"))
        elif code in ("Q403", "Q404") and n_periods <= inactive_periods:
            reason = (
                f"inactive_periods is {inactive_periods}, but the panel has {n_periods} periods"
            )
            rows.append(skipped(code, reason))
        else:
            share = share_of(value, series.isin(members))
            rows.append(finding(code, len(members), n_series, target_share=share))
    return to_table(rows)


def _locate(
    panel: pd.DataFrame, schema: PanelSchema
) -> tuple[pd.Series, pd.Series, pd.Series, int]:
    """Return the value, series number and period number of each row."""
    keys = list(schema.keys)
    if not schema.series:
        raise InvalidInputError("schema.series must name at least one column")
    require_table(panel, [*keys, schema.target], "panel")
    require_datetime(panel, schema.time)
    value = as_float(panel, schema.target)
    key_values = normalize_nulls(panel[keys])
    if key_values.isna().any(axis=None) or value.isna().any():
        raise InvalidInputError("key and target columns must not contain nulls")
    if key_values.duplicated().any():
        raise InvalidInputError("panel has more than one row per series and period")

    times = pd.DatetimeIndex(panel[schema.time])
    periods = pd.date_range(times.min(), times.max(), freq=schema.freq, unit=times.unit)
    position = pd.Series(periods.get_indexer(times))
    if (position < 0).any():
        raise InvalidInputError(f"{schema.time!r} has times that do not match {schema.freq!r}")
    series = key_values.groupby(list(schema.series), observed=True, sort=False).ngroup()
    return value, pd.Series(series.to_numpy()), position, len(periods)
