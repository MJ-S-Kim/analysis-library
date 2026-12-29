"""Aggregation of individual records into one row per series and period."""

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset

from shipcast.exceptions import InvalidInputError
from shipcast.schema import PanelSchema

_PERIOD_START_OFFSETS = (
    pd.offsets.Day,
    pd.offsets.Week,
    pd.offsets.MonthBegin,
    pd.offsets.QuarterBegin,
    pd.offsets.YearBegin,
)


def build_panel(
    records: pd.DataFrame, schema: PanelSchema, *, fill_value: float | None = None
) -> pd.DataFrame:
    """Sum records into one row per series and period.

    The same records can be aggregated by day, week or month by changing only
    ``schema.freq``. Each period is stamped with its first day.

    Args:
        records: One row per event, such as a shipment, or an already
            aggregated table with a finer frequency.
        schema: Column roles of ``records``. ``known_future`` is not used.
        fill_value: Value given to periods without records, usually 0. The
            periods run from the first to the last one in ``records`` and are
            the same for every series. If omitted, these rows stay absent, so
            that "no demand" and "no data" are never confused silently.

    Returns:
        The series, time and target columns, sorted by series and time.

    Raises:
        InvalidInputError: If columns are missing or have a wrong type, values
            are null or infinite, filling would risk rounding integers,
            ``fill_value`` is not finite, or ``schema.freq`` does not describe
            periods stamped with their first day.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.panel import build_panel
        >>> records = pd.DataFrame(
        ...     {
        ...         "product": "A",
        ...         "date": pd.to_datetime(["2026-01-05", "2026-01-30", "2026-03-02"]),
        ...         "shipped": [10, 5, 7],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="date", target="shipped", series=("product",), freq="MS"
        ... )
        >>> build_panel(records, schema)["shipped"].tolist()
        [15, 7]
        >>> build_panel(records, schema, fill_value=0)["shipped"].tolist()
        [15, 0, 7]
    """
    offset = _period_offset(schema.freq)
    _validate_records(records, schema)
    if fill_value is not None and not (
        pd.api.types.is_integer(fill_value)
        or (pd.api.types.is_float(fill_value) and np.isfinite(fill_value))
    ):
        raise InvalidInputError(f"fill_value must be a finite number, got {fill_value!r}")

    keys = list(schema.keys)
    stamped = records[[*schema.series, schema.target]].copy(deep=False)
    stamped[schema.time] = _period_start(records[schema.time], offset)
    # pandas 3 can sum in float16, which overflows even at 40,000 + 40,000.
    if stamped[schema.target].dtype == np.float16:
        stamped[schema.target] = stamped[schema.target].astype(np.float32)
    panel = stamped.groupby(keys, observed=True, as_index=False)[schema.target].sum()
    if fill_value is None:
        return panel
    return _fill_periods(panel, schema, offset, fill_value)


def _period_offset(freq: str) -> pd.offsets.BaseOffset:
    """Return the offset of a frequency whose periods start on their stamp."""
    try:
        offset = to_offset(freq)
    except ValueError as error:
        raise InvalidInputError(f"unknown freq: {freq!r}") from error
    # Other offsets, such as month ends, would silently put a date in the wrong period.
    if not isinstance(offset, _PERIOD_START_OFFSETS) or offset.n != 1:
        raise InvalidInputError(
            f"freq must be a single day, week or period start such as 'D', 'W-MON' or 'MS', "
            f"got {freq!r}"
        )
    return offset


def _period_start(times: pd.Series, offset: pd.offsets.BaseOffset) -> pd.DatetimeIndex:
    """Map each time to the first day of its period."""
    days = pd.DatetimeIndex(times).normalize()
    if isinstance(offset, pd.offsets.Day):
        return days
    # Offsets work on one date at a time, so convert each distinct day only once.
    start_by_day = {day: offset.rollback(day) for day in days.unique()}
    return days.map(start_by_day).astype(days.dtype)


def _fill_periods(
    panel: pd.DataFrame, schema: PanelSchema, offset: pd.offsets.BaseOffset, fill_value: float
) -> pd.DataFrame:
    """Add a row for every period in which a series has no records."""
    times = panel[schema.time]
    periods = pd.date_range(times.min(), times.max(), freq=offset, unit=times.dt.unit)
    series = panel[list(schema.series)]
    first = ~series.duplicated()
    observed = series[first]
    if len(observed) * len(periods) == len(panel):
        return panel

    # groupby sorts by series, then time. Each series occupies one block in the grid.
    series_number = first.to_numpy().cumsum() - 1
    period_number = periods.get_indexer(times)
    assert (period_number >= 0).all()
    position = series_number * len(periods) + period_number

    # Append the fill value once. Missing positions take the last element, so
    # neither a full-grid MultiIndex nor a sort of the filled rows is needed.
    values = _append_fill_value(panel[schema.target], fill_value)
    grid = observed.merge(periods.to_frame(index=False, name=schema.time), how="cross")
    indexer = np.full(len(grid), -1, dtype=np.intp)
    indexer[position] = np.arange(len(panel))
    grid[schema.target] = values.array.take(indexer)
    return grid


def _append_fill_value(target: pd.Series, fill_value: float) -> pd.Series:
    """Choose a common numeric type without silently rounding integer totals."""
    dtype = target.to_numpy().dtype
    if (
        float(fill_value).is_integer()
        and np.iinfo(np.int64).min <= int(fill_value) <= np.iinfo(np.uint64).max
    ):
        fill_value = int(fill_value)
        fill_type = np.min_scalar_type(fill_value)
        if dtype.kind in "iu" and np.iinfo(dtype).min <= fill_value <= np.iinfo(dtype).max:
            fill_type = dtype
    else:
        fill_type = np.dtype(float)

    # Mixing uint64 and signed integers can also promote to float64.
    if np.result_type(dtype, fill_type).kind == "f":
        if dtype.kind in "iu" and max(abs(int(target.min())), abs(int(target.max()))) > 2**53:
            raise InvalidInputError("fill_value would require converting large integers to floats")
        if float(fill_value) != fill_value:
            raise InvalidInputError("fill_value cannot be represented exactly as a float")
    return pd.concat([target, pd.Series([fill_value], dtype=fill_type)], ignore_index=True)


def _validate_records(records: pd.DataFrame, schema: PanelSchema) -> None:
    """Check that the records can be aggregated without losing rows."""
    if not schema.series:
        raise InvalidInputError("schema.series must name at least one column")
    if schema.target in schema.keys:
        raise InvalidInputError("the target cannot be a key column")
    missing = sorted({*schema.keys, schema.target} - set(records.columns))
    if missing:
        raise InvalidInputError(f"records is missing columns: {missing}")
    if records.empty:
        raise InvalidInputError("records is empty")
    if not pd.api.types.is_datetime64_any_dtype(records[schema.time].dtype):
        raise InvalidInputError(f"{schema.time!r} must be a datetime column")
    target = records[schema.target]
    if not pd.api.types.is_numeric_dtype(target) or pd.api.types.is_bool_dtype(target):
        raise InvalidInputError(f"{schema.target!r} must be a numeric column")
    # Grouping drops null keys and sums skip null values, which would hide lost volume.
    n_null = records[[*schema.keys, schema.target]].isna().sum()
    if n_null.any():
        raise InvalidInputError(f"null values found: {n_null[n_null > 0].to_dict()}")
    # In nullable columns isna() can miss NaN, which pandas 2 keeps apart from NA.
    for name in (*schema.series, schema.target):
        column = records[name]
        if column.dtype.kind in "fc" and not np.isfinite(column.to_numpy()).all():
            raise InvalidInputError(f"{name!r} contains NaN or infinite values")
