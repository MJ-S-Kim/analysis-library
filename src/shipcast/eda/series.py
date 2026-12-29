"""Analyses that compare the series of a panel with one another."""

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

from shipcast.eda._inputs import (
    all_periods,
    business_calendar,
    panel_values,
    require_columns,
    require_free_names,
)
from shipcast.exceptions import InvalidInputError
from shipcast.quality._inputs import column_names
from shipcast.schema import PanelSchema

_CLASS_COLUMNS = ("n_periods", "n_active", "volume", "volume_share", "adi", "cv2", "type")
_RANK_COLUMNS = ("rank", "volume", "share", "cumulative_share")
_GROUP_COLUMNS = ("volume", "share", "mean", "cv", "zero_share")


def classify_demand(
    panel: pd.DataFrame,
    schema: PanelSchema,
    *,
    adi_cut: float = 1.32,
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
            daily panels only. Days off are excluded from counts and volumes.
            Otherwise, demand on every working day has an interval of 1.4 days
            and counts as infrequent.
        holidays: Further days off, used only with ``weekmask``.

    Returns:
        One row per series with ``n_periods``, ``n_active`` (periods with positive
        demand), ``volume``, ``volume_share``, ``adi``, ``cv2`` and ``type``:
        ``smooth``, ``erratic``, ``intermittent``, ``lumpy``, ``too_few`` (a single
        demand) or ``no_demand``. Volume shares are undefined if a series has
        negative net volume or the total is zero.

    Raises:
        InvalidInputError: If the panel violates the schema or lacks a row for
            some series and period, or ``weekmask`` is used with another
            frequency than ``"D"`` or leaves no working days.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import classify_demand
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

    if weekmask is not None and schema.freq != "D":
        raise InvalidInputError("weekmask applies to daily panels only")

    if weekmask is not None:
        values = values[_is_working_day(values[schema.time], weekmask, holidays)]
        if values.empty:
            raise InvalidInputError("no working days in the panel")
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
    n_periods = counted.groupby([values[name] for name in series], observed=True).sum()
    result.insert(0, "n_periods", n_periods)
    total = result["volume"].sum()
    result["volume_share"] = (
        result["volume"] / total if total > 0 and result["volume"].min() >= 0 else np.nan
    )
    result["adi"] = result["n_periods"] / result["n_active"].where(result["n_active"] > 0)
    result["cv2"] = (shipped[target].std(ddof=0) / shipped[target].mean()) ** 2

    frequent, regular = result["adi"] < adi_cut, result["cv2"] < cv2_cut
    result["type"] = np.select(
        [
            result["n_active"] == 0,
            result["n_active"] == 1,  # A single demand says nothing about variation.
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
        >>> from shipcast.eda import summarize_demand_types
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
            not part of ``schema.series``, a group volume is negative or the total is not positive.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import concentration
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
    if (volume < 0).any():
        raise InvalidInputError("concentration requires nonnegative group volumes")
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
        zero here. Shares are undefined for negative group volumes or a zero total.

    Raises:
        InvalidInputError: If the panel violates the schema or lacks a period, or
            ``by`` is empty or not part of ``schema.series``.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import compare_groups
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
            "share": volume / volume.sum() if volume.sum() > 0 and volume.min() >= 0 else np.nan,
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
