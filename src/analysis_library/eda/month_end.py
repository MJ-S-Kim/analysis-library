"""Analyses of how volume is distributed within a month."""

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

from analysis_library.eda._inputs import (
    DEFAULT_WEEKMASK,
    business_calendar,
    require_columns,
    require_free_names,
)
from analysis_library.exceptions import InvalidInputError
from analysis_library.quality._inputs import as_float, require_datetime, require_table
from analysis_library.schema import PanelSchema

_ONE_DAY = np.timedelta64(1, "D")


def monthly_pattern(
    records: pd.DataFrame,
    schema: PanelSchema,
    *,
    by: Sequence[str] = (),
    holidays: Sequence[date | str] = (),
    weekmask: str = DEFAULT_WEEKMASK,
) -> pd.DataFrame:
    """Distribute the volume of each month over its remaining business days.

    Months end on different weekdays, so calendar dates blur the pattern. Counting
    business days back from the end of the month aligns the months. Volume on a
    day off belongs to the business day before it, or to the first business day if
    there is none.

    Args:
        records: Records or a daily panel. The first and last months should be
            complete, since a partial month gives a misleading pattern.
        schema: Column roles of ``records``. ``freq`` is not used.
        by: Columns whose groups get separate patterns, such as a warehouse.
        holidays: Days off besides the weekly ones. They differ by country, so
            analyze sites with different calendars separately.
        weekmask: Working days from Monday to Sunday, where 1 is a working day.

    Returns:
        One row per group, month and business day. ``days_left`` is 0 on the last
        business day, ``share`` is the part of the month's volume on that day, and
        ``cumulative_share`` the part up to and including it. Months whose total is
        not positive are left out, because shares of them have no meaning.

    Raises:
        InvalidInputError: If columns are missing or have a wrong type, a ``by``
            column has the name of a result column, values are null, or a month
            has no business day.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.eda import monthly_pattern
        >>> records = pd.DataFrame(
        ...     {
        ...         "product": "A",
        ...         "date": pd.to_datetime(["2026-01-05", "2026-01-30", "2026-01-31"]),
        ...         "shipped": [40, 50, 10],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="date", target="shipped", series=("product",), freq="D"
        ... )
        >>> pattern = monthly_pattern(records, schema)
        >>> pattern.loc[pattern["share"] > 0, ["days_left", "share"]].values.tolist()
        [[19.0, 0.4], [0.0, 0.6]]
    """
    by = require_columns(records, by)
    require_free_names(by, ["month", "days_left", "value", "share", "cumulative_share"])
    require_table(records, [schema.time, schema.target], "records")
    require_datetime(records, schema.time)
    value = as_float(records, schema.target)
    times = pd.DatetimeIndex(records[schema.time]).tz_localize(None)
    if times.isna().any() or not np.isfinite(value).all() or records[by].isna().any(axis=None):
        raise InvalidInputError("time, target and by columns must not contain nulls")

    month = times.to_period("M")
    business_days = business_calendar(weekmask, holidays)
    calendar = _month_calendar(month.unique().sort_values(), business_days)
    n_days = pd.Series(month).map(calendar["n_days"]).to_numpy()
    day = times.to_numpy().astype("datetime64[D]")
    month_end = pd.Series(month).map(calendar["end"]).to_numpy().astype("datetime64[D]")
    days_left = np.busday_count(day + _ONE_DAY, month_end + _ONE_DAY, busdaycal=business_days)
    # Days off before the first business day have every business day left.
    days_left = np.minimum(days_left, n_days - 1)

    keyed = records[by].reset_index(drop=True).assign(month=month.to_timestamp())
    keyed["days_left"], keyed["value"] = days_left, value
    groups = [*by, "month"]
    daily = keyed.groupby([*groups, "days_left"], observed=True)["value"].sum().reset_index()
    # Days without volume must appear, or medians over months would ignore them.
    months = daily[groups].drop_duplicates()
    lengths = months["month"].dt.to_period("M").map(calendar["n_days"]).to_numpy()
    grid = months.loc[months.index.repeat(lengths)].reset_index(drop=True)
    grid["days_left"] = np.concatenate([np.arange(n)[::-1] for n in lengths])
    result = grid.merge(daily, on=[*groups, "days_left"], how="left").fillna({"value": 0.0})

    total = result.groupby(groups, observed=True)["value"].transform("sum")
    result["share"] = result.pop("value") / total
    result = result[total > 0].copy()
    result["cumulative_share"] = result.groupby(groups, observed=True)["share"].cumsum()
    return result.reset_index(drop=True)


def month_end_share(pattern: pd.DataFrame, *, last_days: int) -> pd.DataFrame:
    """Return the share of each month shipped on its last business days.

    Args:
        pattern: Output of :func:`monthly_pattern`.
        last_days: Number of business days that count as the end of the month.

    Returns:
        One row per group and month with ``share``, ``even_share`` (what an even
        distribution would give) and ``is_quarter_end`` for calendar quarters.

    Raises:
        InvalidInputError: If columns are missing, names clash or ``last_days`` is less than 1.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.eda import month_end_share
        >>> pattern = pd.DataFrame(
        ...     {
        ...         "month": pd.Timestamp("2026-03-01"),
        ...         "days_left": [3, 2, 1, 0],
        ...         "share": [0.1, 0.1, 0.3, 0.5],
        ...         "cumulative_share": [0.1, 0.2, 0.5, 1.0],
        ...     }
        ... )
        >>> month_end_share(pattern, last_days=2)[["share", "even_share"]].values.tolist()
        [[0.8, 0.5]]
    """
    if last_days < 1:
        raise InvalidInputError("last_days must be at least 1")
    required = ["month", "days_left", "share", "cumulative_share"]
    require_table(pattern, required, "pattern")
    groups = [c for c in pattern.columns if c not in required[1:]]
    require_free_names(groups, ["even_share", "is_quarter_end"])
    at_end = pattern.assign(share=pattern["share"].where(pattern["days_left"] < last_days, 0.0))
    grouped = at_end.groupby(groups, observed=True)
    result = grouped["share"].sum().to_frame()
    result["even_share"] = (last_days / grouped.size()).clip(upper=1)
    result = result.reset_index()
    result["is_quarter_end"] = result["month"].dt.month % 3 == 0
    return result


def _month_calendar(months: pd.PeriodIndex, business_days: np.busdaycalendar) -> pd.DataFrame:
    """Return the last day and the number of business days of each month."""
    start = months.to_timestamp().to_numpy().astype("datetime64[D]")
    following = (months + 1).to_timestamp().to_numpy().astype("datetime64[D]")
    n_days = np.busday_count(start, following, busdaycal=business_days)
    if (n_days == 0).any():
        raise InvalidInputError("a month has no business day; check holidays and weekmask")
    # Seconds are the coarsest unit pandas can store.
    end = (following - _ONE_DAY).astype("datetime64[s]")
    return pd.DataFrame({"end": end, "n_days": n_days}, index=months)
