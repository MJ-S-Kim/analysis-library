"""Analyses that compare the series of a panel with one another."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd

from analysis_library.eda._inputs import (
    all_periods,
    business_calendar,
    panel_values,
    require_columns,
    require_free_names,
)
from analysis_library.exceptions import InvalidInputError
from analysis_library.panel import build_panel
from analysis_library.quality._inputs import column_names
from analysis_library.schema import PanelSchema

_CLASS_COLUMNS = ("n_periods", "n_active", "volume", "volume_share", "adi", "cv2", "type")
_DEFAULT_ADI_CUT = 1.32
DEFAULT_VOLUME_CUT = 0.8
_FREQUENT_TYPES = ("smooth", "erratic")
DEMAND_SEGMENTS = (
    "frequent_large",
    "frequent_small",
    "infrequent_large",
    "infrequent_small",
    "too_few",
    "no_demand",
)
_TOTAL_LABEL, _TOTAL_COLUMN = "(total)", "__total__"
_RANK_COLUMNS = ("rank", "volume", "share", "cumulative_share")
_GROUP_COLUMNS = ("volume", "share", "mean", "cv", "zero_share")


def classify_demand(
    panel: pd.DataFrame,
    schema: PanelSchema,
    *,
    adi_cut: float = _DEFAULT_ADI_CUT,
    cv2_cut: float = 0.49,
    weekmask: str | None = None,
    holidays: Sequence[date | str] = (),
) -> pd.DataFrame:
    """Classify each series by how often and how regularly demand occurs.

    Periods before the first demand of a series are ignored, so that a new series
    is not mistaken for an intermittent one.

    Args:
        panel: One row per series and period, with zeros where there was no
            demand. Build it with ``fill_value=0``.
        schema: Column roles of ``panel``.
        adi_cut: Average interval between demands from which it is infrequent.
        cv2_cut: Squared coefficient of variation from which sizes are erratic.
            Both defaults come from Syntetos, Boylan and Croston (2005) and are
            starting points to be checked against the data.
        weekmask: Working days from Monday to Sunday, such as ``"1111100"``, for
            daily panels only. Days off with zero net volume are ignored.
            Nonzero days off count as periods, including net returns. Only
            positive periods count as active.
        holidays: Further days off, used only with ``weekmask``.

    Returns:
        One row per series with ``n_periods``, ``n_active`` (periods with positive
        demand), ``volume``, ``volume_share``, ``adi``, ``cv2`` and ``type``:
        ``smooth``, ``erratic``, ``intermittent``, ``lumpy``, ``too_few`` (one active
        period) or ``no_demand`` (none). ``volume_share`` is NaN unless the total is
        positive. Net returns can yield negative shares or shares above one.

    Raises:
        InvalidInputError: If the panel violates the schema, a series column
            clashes with a result name, a series lacks a row for some period,
            or ``weekmask`` is used with a non-daily frequency.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.eda import classify_demand
        >>> months = pd.date_range("2026-01-01", periods=4, freq="MS")
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": ["A"] * 4 + ["B"] * 4,
        ...         "month": [*months, *months],
        ...         "shipped": [10, 11, 10, 11, 5, 0, 0, 5],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product",), freq="MS"
        ... )
        >>> classify_demand(panel, schema)["type"].tolist()
        ['smooth', 'intermittent']
    """
    values = panel_values(panel, schema)
    periods = all_periods(values[schema.time], schema.freq)
    series, target = list(schema.series), schema.target
    require_free_names(series, _CLASS_COLUMNS)
    if (values.groupby(series, observed=True).size() != len(periods)).any():
        raise InvalidInputError("every series needs a row per period; use fill_value=0")

    if weekmask is not None and pd.tseries.frequencies.to_offset(schema.freq) != pd.offsets.Day():
        raise InvalidInputError("weekmask applies to daily panels only")

    active = values[target] > 0
    shipped = values[active].groupby(series, observed=True)
    result = values.groupby(series, observed=True)[target].sum().to_frame("volume")
    result.insert(0, "n_active", shipped.size().reindex(result.index, fill_value=0))
    first = (
        values[schema.time]
        .where(active)
        .groupby([values[name] for name in series], observed=True)
        .transform("min")
    )
    counted = values[schema.time] >= first
    if weekmask is not None:
        counted &= (values[target] != 0) | _is_working_day(values[schema.time], weekmask, holidays)
    n_periods = counted.groupby([values[name] for name in series], observed=True).sum()
    result.insert(0, "n_periods", n_periods)
    total = result["volume"].sum()
    result["volume_share"] = result["volume"] / total if total > 0 else np.nan
    result["adi"] = result["n_periods"] / result["n_active"].where(result["n_active"] > 0)
    result["cv2"] = (shipped[target].std(ddof=0) / shipped[target].mean()) ** 2

    frequent, regular = result["adi"] < adi_cut, result["cv2"] < cv2_cut
    result["type"] = np.select(
        [
            result["n_active"] == 0,
            result["n_active"] == 1,  # One active period says nothing about variation.
            frequent & regular,
            frequent,
            regular,
        ],
        ["no_demand", "too_few", "smooth", "erratic", "intermittent"],
        default="lumpy",
    )
    return result.reset_index()


def summarize_demand_types(classes: pd.DataFrame) -> pd.DataFrame:
    """Compare the number and the volume of series per demand type.

    Many intermittent series matter little if they carry a small volume.

    Args:
        classes: Output of :func:`classify_demand`.

    Returns:
        One row per type with ``n_series``, ``series_share`` and ``volume_share``.

    Raises:
        InvalidInputError: If required columns are missing.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.eda import summarize_demand_types
        >>> classes = pd.DataFrame(
        ...     {"type": ["smooth", "lumpy", "lumpy"], "volume_share": [0.8, 0.15, 0.05]}
        ... )
        >>> summarize_demand_types(classes)["n_series"].tolist()
        [2, 1]
    """
    require_columns(classes, ["type", "volume_share"])
    grouped = classes.groupby("type")
    result = pd.DataFrame(
        {
            "n_series": grouped.size(),
            "series_share": grouped.size() / len(classes),
            "volume_share": grouped["volume_share"].sum(min_count=1),
        }
    )
    return result.sort_values("n_series", ascending=False, kind="stable").reset_index()


def segment_demand(
    classes: pd.DataFrame, *, volume_cut: float = DEFAULT_VOLUME_CUT
) -> pd.DataFrame:
    """Place each series by how often it has demand and how much volume it carries.

    The demand type alone does not say whether an infrequent series matters. A
    rare but large one needs attention of its own, while many rare and small ones
    can be forecast together.

    Args:
        classes: Output of :func:`classify_demand`. To segment customers rather
            than finer series, classify a panel built with the customer as its
            only series column.
        volume_cut: Share of total net volume to reach, starting with the largest
            series. All series tied at the boundary are large. Only positive net
            volumes qualify, but returns reduce the total.

    Returns:
        ``classes`` from the largest to the smallest volume, with ``active_share``
        (part of the counted periods with demand, the inverse of ``adi``),
        ``large`` and ``segment``: ``frequent_large``, ``frequent_small``,
        ``infrequent_large``, ``infrequent_small``, or the types ``too_few`` and
        ``no_demand``, whose frequency cannot be judged. A ``too_few`` series can
        be ``large`` even though only one period has positive net volume.

    Raises:
        InvalidInputError: If required columns are missing, result names clash,
            ``volume_cut`` is outside (0, 1], or the total net volume is not positive.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.eda import segment_demand
        >>> classes = pd.DataFrame(
        ...     {
        ...         "customer": ["A", "B", "C"],
        ...         "volume": [15, 60, 25],
        ...         "adi": [4.0, 1.0, 5.0],
        ...         "type": ["intermittent", "smooth", "lumpy"],
        ...     }
        ... )
        >>> segment_demand(classes)[["customer", "segment"]].values.tolist()
        [['B', 'frequent_large'], ['C', 'infrequent_large'], ['A', 'infrequent_small']]
    """
    require_columns(classes, ["volume", "adi", "type"])
    require_free_names(classes.columns, ["active_share", "large", "segment"])
    if not 0 < volume_cut <= 1:
        raise InvalidInputError(f"volume_cut must be above 0 and at most 1, got {volume_cut}")
    total = classes["volume"].sum()
    if not total > 0:
        raise InvalidInputError("the total volume must be positive")
    result = classes.sort_values("volume", ascending=False, kind="stable").reset_index(drop=True)
    result["active_share"] = 1 / result["adi"]
    # Include the series that crosses the cut. The tolerance absorbs rounding in the sum.
    volume = result["volume"]
    before = volume.cumsum().shift(fill_value=0) / total
    smallest_large = volume[(before < volume_cut * (1 - 1e-12)) & (volume > 0)].min()
    # Without the ties, the order of the rows would decide which equal series are large.
    result["large"] = volume >= smallest_large
    frequency = np.where(result["type"].isin(_FREQUENT_TYPES), "frequent_", "infrequent_")
    segment = pd.Series(frequency) + np.where(result["large"], "large", "small")
    result["segment"] = segment.mask(result["type"].isin(["too_few", "no_demand"]), result["type"])
    return result


def compare_demand_levels(
    records: pd.DataFrame,
    schema: PanelSchema,
    *,
    levels: Sequence[Sequence[str]],
    freqs: Sequence[str],
    adi_cut: float = _DEFAULT_ADI_CUT,
    weekmask: str | None = None,
    holidays: Sequence[date | str] = (),
) -> pd.DataFrame:
    """Measure how far aggregation removes intermittency.

    Records are summed at every combination of level and frequency, and the series
    are classified anew each time. Periods without records count as no demand, so
    use this only if that is what they mean.

    Args:
        records: One row per record.
        schema: Column roles of ``records``. ``series`` and ``freq`` are replaced
            by each level and frequency.
        levels: Columns of ``records`` that identify a series, one entry per
            level, such as ``[["customer"], ["region"], []]``. An empty entry
            stands for the total. Grouping columns can be outside ``schema.series``.
            Exclude the time, target and result names of :func:`classify_demand`
            such as ``type`` and ``volume``.
        freqs: Frequencies to compare, such as ``["D", "W-MON", "MS"]``.
        adi_cut: Average interval between demands from which it is infrequent.
        weekmask: Working days, used for daily frequencies only. See
            :func:`classify_demand`.
        holidays: Further days off, used only with ``weekmask``.

    Returns:
        One row per level and frequency with ``level``, ``freq``, ``n_series``,
        ``frequent_series_share`` and ``frequent_volume_share``: the parts of the
        series and of the volume that belong to ``smooth`` or ``erratic`` series.
        Series with fewer than two positive periods count only in the denominators.
        Net returns can put the volume share below zero or above one. It is NaN
        unless the total net volume is positive.

    Raises:
        InvalidInputError: If ``levels`` or ``freqs`` is empty, or the records
            cannot be aggregated or classified.

    Examples:
        Two customers that each order every other month form a steady region.

        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.eda import compare_demand_levels
        >>> records = pd.DataFrame(
        ...     {
        ...         "region": "X",
        ...         "customer": ["A", "B", "A", "B"],
        ...         "date": pd.date_range("2026-01-01", periods=4, freq="MS"),
        ...         "shipped": 10,
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="date", target="shipped", series=("region", "customer"), freq="MS"
        ... )
        >>> table = compare_demand_levels(
        ...     records, schema, levels=[["customer"], ["region"]], freqs=["MS"]
        ... )
        >>> table[["level", "frequent_volume_share"]].values.tolist()
        [['customer', 0.0], ['region', 1.0]]
    """
    levels = list(dict.fromkeys(tuple(column_names(level)) for level in levels))
    freqs = list(dict.fromkeys(freqs))
    if not levels or not freqs:
        raise InvalidInputError("levels and freqs must not be empty")
    rows = []
    for level in levels:
        # A panel needs a series column, so the total is a single constant series.
        table = records if level else records.assign(**{_TOTAL_COLUMN: 0})
        for freq in freqs:
            at_level = replace(schema, series=level or (_TOTAL_COLUMN,), freq=freq)
            panel = build_panel(table, at_level, fill_value=0)
            is_daily = pd.tseries.frequencies.to_offset(freq) == pd.offsets.Day()
            calendar = {"weekmask": weekmask, "holidays": holidays} if is_daily else {}
            classes = classify_demand(panel, at_level, adi_cut=adi_cut, **calendar)
            frequent = classes["type"].isin(_FREQUENT_TYPES)
            rows.append(
                {
                    "level": " / ".join(level) or _TOTAL_LABEL,
                    "freq": freq,
                    "n_series": len(classes),
                    "frequent_series_share": frequent.mean(),
                    # Undefined shares would otherwise add up to zero.
                    "frequent_volume_share": (
                        classes.loc[frequent, "volume_share"].sum()
                        if classes["volume_share"].notna().any()
                        else np.nan
                    ),
                }
            )
    return pd.DataFrame(rows)


def concentration(panel: pd.DataFrame, schema: PanelSchema, *, by: Sequence[str]) -> pd.DataFrame:
    """Rank groups by volume and accumulate their shares (Pareto analysis).

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        by: Series columns that form the groups, such as a customer.

    Returns:
        One row per group from the largest to the smallest, with ``rank``,
        ``volume``, ``share`` and ``cumulative_share``.

    Raises:
        InvalidInputError: If the panel violates the schema, ``by`` is empty or
            not part of ``schema.series``, or the total is not positive.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.eda import concentration
        >>> panel = pd.DataFrame(
        ...     {
        ...         "customer": ["A", "B", "C"],
        ...         "month": pd.Timestamp("2026-01-01"),
        ...         "shipped": [20, 70, 10],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("customer",), freq="MS"
        ... )
        >>> concentration(panel, schema, by=["customer"])["cumulative_share"].tolist()
        [0.7, 0.9, 1.0]
    """
    by = _series_columns(schema, by)
    require_free_names(by, _RANK_COLUMNS)
    volume = panel_values(panel, schema).groupby(by, observed=True)[schema.target].sum()
    total = volume.sum()
    if total <= 0:
        raise InvalidInputError("the total volume must be positive")
    result = volume.sort_values(ascending=False, kind="stable").to_frame("volume").reset_index()
    result.insert(0, "rank", range(1, len(result) + 1))
    result["share"] = result["volume"] / total
    result["cumulative_share"] = result["volume"].cumsum() / total
    return result


def compare_groups(panel: pd.DataFrame, schema: PanelSchema, *, by: Sequence[str]) -> pd.DataFrame:
    """Compare the size and the stability of groups over time.

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        by: Series columns that form the groups, such as a warehouse.

    Returns:
        One row per group with ``volume``, ``share``, ``mean`` and ``cv``
        (coefficient of variation) of its total per period, and ``zero_share``,
        the part of all periods in which its total is zero. Absent rows count as
        zero here. ``share`` is NaN unless the total is positive. Net returns can
        yield negative shares or shares above one.

    Raises:
        InvalidInputError: If the panel violates the schema or lacks a period, or
            ``by`` is empty or not part of ``schema.series``.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library import PanelSchema
        >>> from analysis_library.eda import compare_groups
        >>> panel = pd.DataFrame(
        ...     {
        ...         "site": ["X", "X", "Y"],
        ...         "month": pd.to_datetime(["2026-01-01", "2026-02-01", "2026-01-01"]),
        ...         "shipped": [30, 50, 20],
        ...     }
        ... )
        >>> schema = PanelSchema(time="month", target="shipped", series=("site",), freq="MS")
        >>> compare_groups(panel, schema, by=["site"])["zero_share"].tolist()
        [0.0, 0.5]
    """
    by = _series_columns(schema, by)
    require_free_names(by, _GROUP_COLUMNS)
    values = panel_values(panel, schema)
    periods = all_periods(values[schema.time], schema.freq)
    totals = values.groupby([*by, schema.time], observed=True)[schema.target].sum()
    wide = totals.unstack(schema.time, fill_value=0.0).reindex(columns=periods, fill_value=0.0)
    volume, mean = wide.sum(axis=1), wide.mean(axis=1)
    result = pd.DataFrame(
        {
            "volume": volume,
            "share": volume / volume.sum() if volume.sum() > 0 else np.nan,
            "mean": mean,
            "cv": wide.std(axis=1, ddof=0) / mean.where(mean > 0),
            "zero_share": (wide == 0).mean(axis=1),
        }
    )
    return result.sort_values("volume", ascending=False, kind="stable").reset_index()


def _is_working_day(times: pd.Series, weekmask: str, holidays: Sequence[date | str]) -> np.ndarray:
    """Mark working days."""
    days = pd.DatetimeIndex(times).tz_localize(None).to_numpy().astype("datetime64[D]")
    return np.is_busday(days, busdaycal=business_calendar(weekmask, holidays))


def _series_columns(schema: PanelSchema, by: Sequence[str]) -> list[str]:
    """Return grouping columns after checking that they are part of the series."""
    by = column_names(by)
    if not by or not set(by) <= set(schema.series):
        raise InvalidInputError(f"by must name columns among {list(schema.series)}, got {by}")
    return by
