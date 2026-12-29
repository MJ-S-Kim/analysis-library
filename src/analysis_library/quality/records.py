"""Checks on the time and the quantity of individual records."""

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

from analysis_library.exceptions import InvalidInputError
from analysis_library.quality._findings import finding, skipped, to_table
from analysis_library.quality._inputs import (
    as_float,
    column_names,
    require_datetime,
    require_table,
    share_of,
)


def check_records(
    records: pd.DataFrame,
    *,
    time: str,
    target: str,
    by: Sequence[str] = (),
    expected_start: date | str | None = None,
    expected_end: date | str | None = None,
    outlier_factor: float = 3.0,
    busy_day_factor: float = 5.0,
    month_change_factor: float = 2.0,
) -> pd.DataFrame:
    """Check the time and the target of records before aggregation.

    A result marked ``review`` is not an error by itself. In particular, a real
    surge at the end of a month appears in ``Q306`` and ``Q307``.

    Args:
        records: One row per record.
        time: Datetime column.
        target: Numeric column.
        by: Columns that separate records of a different scale, such as
            product. Extreme values are then judged within each group. Without
            it, a wrong unit in a small product can hide among larger ones.
        expected_start: First valid day.
        expected_end: Last valid day, included entirely.
        outlier_factor: Number of interquartile ranges beyond the quartiles at
            which a value is extreme. The comparison uses logarithms of absolute
            values because quantities are usually skewed.
        busy_day_factor: A day is unusual if it has more than this many times
            the median number of records per active day.
        month_change_factor: A month is unusual if its number of records is
            more than this many times larger or smaller than in the month
            before. The first and last months are ignored because they may be
            incomplete.

    Returns:
        Result table described in the module README, with codes ``Q301`` to
        ``Q308``. When a group's quartiles coincide, ``Q306`` reports how
        many values differ from that common value in its ``note``.

    Raises:
        InvalidInputError: If the table is empty, columns are missing or have a
            wrong type, or a factor is out of range.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.quality import check_records
        >>> records = pd.DataFrame(
        ...     {
        ...         "date": pd.to_datetime(["2026-01-05", "2026-01-06", "2062-01-07"]),
        ...         "shipped": [10, -10, 20],
        ...     }
        ... )
        >>> found = check_records(
        ...     records, time="date", target="shipped", expected_end="2026-12-31"
        ... )
        >>> found.loc[["Q302", "Q304"], "n_affected"].tolist()
        [1, 1]
    """
    by = column_names(by)
    require_table(records, [time, target, *by], "records")
    require_datetime(records, time)
    if outlier_factor <= 0 or busy_day_factor <= 1 or month_change_factor <= 1:
        raise InvalidInputError(
            "outlier_factor must be positive, and the other factors must exceed 1"
        )
    value = as_float(records, target)
    day = pd.Series(pd.DatetimeIndex(records[time]).normalize())

    outside = _outside(day, expected_start, expected_end)
    rows = [_records_finding("Q301", day.isna(), value, time)]
    if outside is None:
        rows.append(skipped("Q302", "no expected_start or expected_end given"))
    elif day.isna().all():
        rows.append(skipped("Q302", "no dates"))
    else:
        rows.append(_records_finding("Q302", outside, value, time))
        # Wrong dates would add months without records and distort the checks below.
        day = day.mask(outside)
    rows.append(_records_finding("Q303", value.isna(), value, target))
    if value.isna().all():
        rows += [skipped(code, "no target values") for code in ("Q304", "Q305", "Q306")]
    else:
        rows += [
            _records_finding("Q304", value < 0, value, target),
            _records_finding("Q305", value == 0, value, target),
            _extreme_values(value, records[by], outlier_factor, target),
        ]
    rows += [
        _busy_days(day, value, busy_day_factor, time),
        _changed_months(day, value, month_change_factor, time),
    ]
    return to_table(rows)


def _records_finding(code: str, affected: pd.Series, value: pd.Series, column: str) -> dict:
    """Describe a check that marks individual records."""
    return finding(
        code,
        int(affected.sum()),
        len(value),
        column=column,
        target_share=share_of(value, affected),
    )


def _outside(day: pd.Series, start: date | str | None, end: date | str | None) -> pd.Series | None:
    """Mark days outside the expected range, or return None if there is no range."""
    if start is None and end is None:
        return None
    outside = pd.Series(False, index=day.index)
    if start is not None:
        outside |= day < _as_day(start, day)
    if end is not None:
        outside |= day > _as_day(end, day)
    return outside


def _as_day(bound: date | str, day: pd.Series) -> pd.Timestamp:
    """Return a bound as a midnight comparable with the data."""
    stamp = pd.Timestamp(bound).normalize()
    return stamp.tz_localize(day.dt.tz) if stamp.tz is None else stamp


def _extreme_values(value: pd.Series, groups: pd.DataFrame, factor: float, column: str) -> dict:
    """Count values far outside the quartiles on a logarithmic scale."""
    if not value.any():
        return skipped("Q306", "no nonzero target values")
    # Infinite values have no place in the quartiles but are extreme by definition.
    size = np.log(value.abs().where((value != 0) & np.isfinite(value)))
    if groups.columns.empty:
        lower, upper = size.quantile(0.25), size.quantile(0.75)
    else:
        keys = [pd.Series(groups[name].array) for name in groups.columns]
        grouped = size.groupby(keys, observed=True, dropna=False)
        lower, upper = grouped.transform("quantile", 0.25), grouped.transform("quantile", 0.75)
    spread = upper - lower
    far = (size < lower - factor * spread) | (size > upper + factor * spread)
    extreme = (far & (spread > 0)) | np.isinf(value)
    # With identical quartiles, every other value would be extreme.
    n_unjudged = int((far & (spread == 0)).sum())
    note = f"{n_unjudged} records not judged, most values in their group are identical"
    if n_unjudged and not extreme.any():
        return skipped("Q306", note)
    return finding(
        "Q306",
        int(extreme.sum()),
        len(value),
        column=column,
        target_share=share_of(value, extreme),
        note=note if n_unjudged else "",
    )


def _busy_days(day: pd.Series, value: pd.Series, factor: float, column: str) -> dict:
    """Count days with many more records than a typical active day."""
    counts = day.value_counts()
    if counts.empty:
        return skipped("Q307", "no valid dates")
    if len(counts) == 1:
        return skipped("Q307", "only one active day")
    busy = counts.index[counts > factor * counts.median()]
    return finding(
        "Q307",
        len(busy),
        len(counts),
        column=column,
        target_share=share_of(value, day.isin(busy)),
    )


def _changed_months(day: pd.Series, value: pd.Series, factor: float, column: str) -> dict:
    """Count months whose number of records differs sharply from the month before."""
    month = day.dt.year * 12 + day.dt.month
    counts = month.value_counts()
    if counts.empty:
        return skipped("Q308", "no valid dates")
    # Include months without records, which are the most abrupt change of all.
    inner = counts.reindex(range(int(month.min()) + 1, int(month.max())), fill_value=0)
    if len(inner) < 2:
        return skipped("Q308", "needs at least four months")
    if not inner.any():
        return skipped("Q308", "no records between the first and last months")
    before = inner.shift()
    changed = inner.index[(inner > factor * before) | (inner * factor < before)]
    return finding(
        "Q308",
        len(changed),
        len(inner) - 1,
        column=column,
        target_share=share_of(value, month.isin(changed)),
    )
