"""Execution of every analysis that the data allows."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from analysis_library.eda._inputs import DEFAULT_WEEKMASK, business_calendar, require_free_names
from analysis_library.eda.month_end import month_end_share, monthly_pattern
from analysis_library.eda.profile import profile_columns
from analysis_library.eda.relation import lagged_correlation, plan_error
from analysis_library.eda.series import (
    DEFAULT_VOLUME_CUT,
    DEMAND_SEGMENTS,
    classify_demand,
    compare_demand_levels,
    compare_groups,
    concentration,
    segment_demand,
    summarize_demand_types,
)
from analysis_library.eda.trend import (
    autocorrelation,
    component_strength,
    decompose,
    find_level_shifts,
    seasonal_strength_limit,
    total_by_period,
)
from analysis_library.exceptions import (
    AnalysisLibraryError,
    InsufficientHistoryError,
    InvalidInputError,
)
from analysis_library.panel import build_panel
from analysis_library.quality._inputs import (
    as_float,
    column_names,
    require_datetime,
    require_table,
    share_of,
)
from analysis_library.schema import PanelSchema


@dataclass(frozen=True)
class EdaSettings:
    """Choices that depend on the data and the business, not on the package.

    Attributes:
        season_length: Periods per season at ``schema.freq``.
        max_lag: Largest lag in periods for correlations.
        shift_window: Periods compared on each side of a possible level shift.
        shift_min_change: Smallest relative level shift to report.
        month_end_days: Business days that count as the end of the month.
        group_by: Series columns to compare, such as a warehouse.
        rank_by: Series columns to rank by volume, such as a customer.
        demand_freqs: Frequencies at which to classify demand. Series that are
            intermittent by day may be smooth by week.
        holidays: Days off besides the weekly ones.
        weekmask: Working days from Monday to Sunday, where 1 is a working day.
        fill_value: Set to 0 only if a period without records means no demand.
            Demand classification is skipped unless this is zero.
        demand_levels: Columns that identify a series at each level of aggregation
            to compare, such as ``(("customer",), ("region",), ())``, where the empty
            entry is the total. Columns outside ``schema.series`` are allowed.
            Exclude the time, target and result names of :func:`classify_demand`.
            The default levels are ``schema.series``, ``rank_by``, ``group_by`` and
            the total.
    """

    season_length: int
    max_lag: int
    shift_window: int
    shift_min_change: float
    month_end_days: int
    group_by: tuple[str, ...] = ()
    rank_by: tuple[str, ...] = ()
    demand_freqs: tuple[str, ...] = ("D", "W-MON", "MS")
    holidays: tuple[date | str, ...] = ()
    weekmask: str = DEFAULT_WEEKMASK
    fill_value: float | None = None
    demand_levels: tuple[tuple[str, ...], ...] = ()


@dataclass
class EdaResult:
    """Tables, key figures and skipped analyses of one run.

    Attributes:
        schema: Column roles used in the run.
        settings: Choices used in the run.
        tables: Result tables by analysis name, in reading order.
        facts: Key figures by analysis name, used in the written summary.
        skipped: Reason by analysis name for each analysis that could not run.
    """

    schema: PanelSchema
    settings: EdaSettings
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)


def run_eda(
    records: pd.DataFrame,
    schema: PanelSchema,
    settings: EdaSettings,
    *,
    companions: pd.DataFrame | None = None,
    plan: str | None = None,
    drivers: Sequence[str] = (),
) -> EdaResult:
    """Run every analysis and explain each one that could not run.

    One failing analysis does not stop the others. Its reason is recorded in
    ``skipped``, so that a missing result is never mistaken for a clean one.

    Args:
        records: One row per record. Check it with :mod:`analysis_library.quality` first.
        schema: Column roles of ``records``.
        settings: Choices of the analyses.
        companions: Optional table with one row per series and period at
            ``schema.freq``, holding the plan and the drivers. Rows for which
            the target has no row are not used, but the key figures of
            ``plan_error`` say how many plans that concerns.
        plan: Column of ``companions`` with the planned quantity, in the version
            known when the forecast is due.
        drivers: Columns of ``companions`` that may lead the target.

    Returns:
        Tables, key figures and skipped analyses.

    Raises:
        InvalidInputError: If the records violate the schema, or ``plan`` or
            ``drivers`` are given without ``companions``.
    """
    if companions is None and (plan is not None or drivers):
        raise InvalidInputError("plan and drivers need companions")
    drivers = column_names(drivers)
    # An index with the name of a column would make grouping ambiguous.
    records = records.reset_index(drop=True)
    panel = build_panel(records, schema, fill_value=settings.fill_value)
    result = EdaResult(schema, settings)

    _run(result, "profile", lambda: _with_facts(profile_columns(records), _profile_facts))
    _run(result, "trend", lambda: _trend(panel, schema, settings))
    _run(result, "level_shifts", lambda: _level_shifts(panel, schema, settings))
    _run(result, "decomposition", lambda: _decomposition(panel, schema, settings))
    _run(result, "autocorrelation", lambda: _autocorrelation(panel, schema, settings))
    _run(result, "monthly_pattern", lambda: _monthly_pattern(records, schema, settings, ()))
    _run(result, "month_end", lambda: _month_end(records, schema, settings, ()))
    _run(result, "groups", lambda: _groups(panel, schema, settings))
    _run(
        result,
        "group_monthly_pattern",
        lambda: _monthly_pattern(records, schema, settings, _required(settings, "group_by")),
    )
    _run(
        result,
        "group_month_end",
        lambda: _month_end(records, schema, settings, _required(settings, "group_by")),
    )
    _run(result, "demand_types", lambda: _demand_types(records, schema, settings))
    _run(result, "demand_classes", lambda: _demand_classes(panel, schema, settings))
    _run(result, "demand_levels", lambda: _demand_levels(records, schema, settings))
    _run(result, "demand_segments", lambda: _demand_segments(records, schema, settings))
    _run(result, "concentration", lambda: _concentration(panel, schema, settings))
    _run(result, "plan_error", lambda: _plan_error(panel, companions, schema, plan, ()))
    _run(
        result, "plan_error_by_month", lambda: _plan_error(panel, companions, schema, plan, "month")
    )
    _run(result, "drivers", lambda: _drivers(panel, companions, schema, settings, drivers))
    return result


Outcome = tuple[pd.DataFrame, dict[str, Any]]


def _run(result: EdaResult, name: str, analysis: Callable[[], Outcome]) -> None:
    """Store the outcome of one analysis, or the reason why it could not run."""
    try:
        result.tables[name], result.facts[name] = analysis()
    except AnalysisLibraryError as error:
        result.skipped[name] = str(error)
    except ModuleNotFoundError as error:
        result.skipped[name] = f"{error.name} is not installed"


def _with_facts(table: pd.DataFrame, facts: Callable[[pd.DataFrame], dict[str, Any]]) -> Outcome:
    return table, facts(table)


def _required(settings: EdaSettings, name: str) -> tuple[str, ...]:
    """Return a grouping setting, or explain that it is missing."""
    columns = getattr(settings, name)
    if not columns:
        raise InvalidInputError(f"{name} is not set")
    return tuple(column_names(columns))


def _require_filled(settings: EdaSettings) -> None:
    """Explain that intermittency cannot be judged without zeros."""
    if settings.fill_value != 0:
        raise InvalidInputError("demand classification requires fill_value=0 for missing periods")


def _profile_facts(table: pd.DataFrame) -> dict[str, Any]:
    return {
        "n_records": int(table["n_records"].iloc[0]),
        "n_columns": len(table),
        "n_with_missing": int((table["missing_share"] > 0).sum()),
    }


def _trend(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    table = total_by_period(panel, schema, season_length=settings.season_length)
    times, total = table[schema.time], table["total"]
    return table, {
        "start": times.iloc[0],
        "end": times.iloc[-1],
        "n_periods": len(table),
        "mean": total.mean(),
        "cv": total.std(ddof=0) / total.mean() if total.mean() > 0 else np.nan,
        "peak": times[total.idxmax()],
        "peak_total": total.max(),
        "median_season_change": table["season_change"].dropna().median(),
    }


def _level_shifts(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    table = find_level_shifts(
        panel, schema, window=settings.shift_window, min_change=settings.shift_min_change
    )
    periods = panel[schema.time].drop_duplicates().sort_values()
    return table, {
        "n_shifts": len(table),
        "min_change": settings.shift_min_change,
        "window": settings.shift_window,
        # Without these, no shift found could be read as no shift anywhere.
        "first_checked": periods.iloc[settings.shift_window],
        "last_checked": periods.iloc[-settings.shift_window],
    }


def _decomposition(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    table = decompose(panel, schema, season_length=settings.season_length)
    strength = component_strength(table)
    return table, {
        "trend_strength": strength["trend"],
        "seasonal_strength": strength["seasonal"],
        "seasonal_limit": seasonal_strength_limit(table, season_length=settings.season_length),
        "season_length": settings.season_length,
        "n_seasons": len(table) / settings.season_length,
    }


def _autocorrelation(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    table = autocorrelation(panel, schema, max_lag=settings.max_lag)
    strongest = table.loc[table["correlation"].abs().idxmax()]
    return table, {
        "strongest_lag": int(strongest["lag"]),
        "strongest": strongest["correlation"],
        "n_exceeding": int(table["exceeds_limit"].sum()),
        "max_lag": settings.max_lag,
    }


def _monthly_pattern(
    records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings, by: tuple[str, ...]
) -> Outcome:
    pattern = _complete_months(records, schema, settings, by)
    # Months have different lengths. Keep only days that exist in every month.
    shortest = pattern.groupby([*by, "month"], observed=True).size().min()
    pattern = pattern[pattern["days_left"] < shortest]
    grouped = pattern.groupby([*by, "days_left"], observed=True)
    table = grouped["cumulative_share"].quantile([0.25, 0.5, 0.75]).unstack()
    table.columns = ["cumulative_q25", "cumulative_median", "cumulative_q75"]
    table.insert(0, "median_share", grouped["share"].median())
    table = table.reset_index().sort_values(
        [*by, "days_left"], ascending=[True] * len(by) + [False]
    )
    table = table.reset_index(drop=True)
    spread = (table["cumulative_q75"] - table["cumulative_q25"]).max()
    return table, {"n_months": pattern["month"].nunique(), "largest_spread": spread}


def _complete_months(
    records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings, by: tuple[str, ...]
) -> pd.DataFrame:
    """Return the monthly pattern without a first or last month that is cut off."""
    calendar = {"holidays": settings.holidays, "weekmask": settings.weekmask}
    pattern = monthly_pattern(records, schema, by=by, **calendar)
    if pattern.empty:
        raise InsufficientHistoryError("no month with a positive total")
    # Judge by the dates of all records. A single group may simply ship rarely, and a
    # month without volume has no pattern but may still be complete.
    days = business_calendar(**calendar)
    first = records[schema.time].min().date()
    last = records[schema.time].max().date()
    first_month, last_month = pd.Timestamp(first).replace(day=1), pd.Timestamp(last).replace(day=1)
    cut = set()
    if first > np.busday_offset(first_month.date(), 0, roll="forward", busdaycal=days):
        cut.add(first_month)
    if last < np.busday_offset(
        (last_month + pd.offsets.MonthEnd()).date(), 0, roll="backward", busdaycal=days
    ):
        cut.add(last_month)
    pattern = pattern[~pattern["month"].isin(cut)]
    if pattern.empty:
        raise InsufficientHistoryError("no complete month")
    return pattern


def _month_end(
    records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings, by: tuple[str, ...]
) -> Outcome:
    pattern = _complete_months(records, schema, settings, by)
    table = month_end_share(pattern, last_days=settings.month_end_days)
    quarter_end = table["is_quarter_end"]
    facts = {
        "last_days": settings.month_end_days,
        "median": table["share"].median(),
        "even": table["even_share"].median(),
        "smallest": table["share"].min(),
        "largest": table["share"].max(),
        "n_quarter_ends": table.loc[quarter_end, "month"].nunique(),
        "quarter_end": table.loc[quarter_end, "share"].median(),
        "other_months": table.loc[~quarter_end, "share"].median(),
    }
    if by:
        median = table.groupby(list(by), observed=True)["share"].median()
        facts |= {
            "highest_group": _label(median.idxmax()),
            "highest": median.max(),
            "lowest_group": _label(median.idxmin()),
            "lowest": median.min(),
        }
    return table, facts


def _groups(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    by = _required(settings, "group_by")
    table = compare_groups(panel, schema, by=by)
    # A row containing float statistics can round integer identifiers.
    return table, {
        "n_groups": len(table),
        "largest_group": _label(tuple(table[name].iloc[0] for name in by)),
        "largest_share": table["share"].iloc[0],
        "lowest_cv": table["cv"].min(),
        "highest_cv": table["cv"].max(),
    }


def _calendar(freq: str, settings: EdaSettings) -> dict[str, Any]:
    """Exclude idle days off from the interval between demands in daily panels."""
    if pd.tseries.frequencies.to_offset(freq) != pd.offsets.Day():
        return {}
    return {"weekmask": settings.weekmask, "holidays": settings.holidays}


def _demand_types(records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    """Repeat the classification at several frequencies to support choosing one."""
    _require_filled(settings)
    if not settings.demand_freqs:
        raise InvalidInputError("demand_freqs is not set")
    tables, facts = [], []
    for freq in dict.fromkeys(settings.demand_freqs):
        at_freq = replace(schema, freq=freq)
        panel = build_panel(records, at_freq, fill_value=settings.fill_value)
        classes = classify_demand(panel, at_freq, **_calendar(freq, settings))
        table = summarize_demand_types(classes)
        table.insert(0, "freq", freq)
        tables.append(table)
        regular = classes["type"].isin(["smooth", "erratic"])
        share = classes["volume_share"]
        volume = f"{share[regular].sum():.0%}" if share.notna().any() else "-"
        facts.append(f"{freq} {regular.mean():.0%} ({volume})")
    return pd.concat(tables, ignore_index=True), {"frequent": ", ".join(facts)}


def _demand_classes(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    _require_filled(settings)
    table = classify_demand(panel, schema, **_calendar(schema.freq, settings))
    return table, {"n_series": len(table), "freq": schema.freq}


def _demand_levels(records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    """Classify demand at several levels to see whether grouping series helps."""
    _require_filled(settings)
    if not settings.demand_freqs:
        raise InvalidInputError("demand_freqs is not set")
    # An unset choice would otherwise stand for the total and put it out of order.
    defaults = (schema.series, settings.rank_by, settings.group_by)
    table = compare_demand_levels(
        records,
        schema,
        levels=settings.demand_levels or (*filter(None, defaults), ()),
        freqs=settings.demand_freqs,
        weekmask=settings.weekmask,
        holidays=settings.holidays,
    )
    shares = [
        f"{level} "
        + ", ".join(
            f"{freq} {'-' if pd.isna(share) else format(share, '.0%')}"
            for freq, share in zip(rows["freq"], rows["frequent_volume_share"], strict=True)
        )
        for level, rows in table.groupby("level", sort=False)
    ]
    return table, {"frequent_volume": "; ".join(shares)}


def _demand_segments(records: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    """Segment the ranked groups, such as customers, rather than the finest series."""
    _require_filled(settings)
    by_group = replace(schema, series=_required(settings, "rank_by"))
    panel = build_panel(records, by_group, fill_value=settings.fill_value)
    classes = classify_demand(panel, by_group, **_calendar(schema.freq, settings))
    table = segment_demand(classes)
    facts = {"n_groups": len(table), "freq": schema.freq, "volume_cut": DEFAULT_VOLUME_CUT}
    for name in DEMAND_SEGMENTS:
        chosen = table["segment"] == name
        facts[f"n_{name}"] = int(chosen.sum())
        facts[f"share_{name}"] = table.loc[chosen, "volume_share"].sum()
    return table, facts


def _concentration(panel: pd.DataFrame, schema: PanelSchema, settings: EdaSettings) -> Outcome:
    table = concentration(panel, schema, by=_required(settings, "rank_by"))
    # The first rank at which the target share is reached, not the last one below it.
    n_for_80 = int((table["cumulative_share"] < 0.8 - 1e-12).sum()) + 1
    return table, {
        "n_groups": len(table),
        "largest_share": table["share"].iloc[0],
        "n_for_80": n_for_80,
        "share_for_80": n_for_80 / len(table),
    }


def _join_companions(
    panel: pd.DataFrame, companions: pd.DataFrame | None, schema: PanelSchema, columns: list[str]
) -> pd.DataFrame:
    """Add companion columns to the panel."""
    keys = list(schema.keys)
    require_table(companions, [*keys, *columns], "companions")
    require_datetime(companions, schema.time)
    if companions[keys].isna().any(axis=None):
        raise InvalidInputError("companions has null values in key columns")
    if companions.duplicated(keys).any():
        raise InvalidInputError("companions has more than one row per series and period")
    clash = sorted(set(columns) & set(panel.columns))
    if clash:
        raise InvalidInputError(f"companion columns clash with panel columns: {clash}")
    other = companions[[*keys, *columns]].reset_index(drop=True)
    # Match build_panel's native datetime dtype even for Arrow timestamps.
    other[schema.time] = pd.DatetimeIndex(other[schema.time])
    try:
        return panel.merge(other, on=keys, how="left")
    except ValueError as error:  # Key types differ, such as text and numbers.
        raise InvalidInputError(f"companions cannot be joined: {error}") from error


def _plan_error(
    panel: pd.DataFrame,
    companions: pd.DataFrame | None,
    schema: PanelSchema,
    plan: str | None,
    by: str | tuple[str, ...],
) -> Outcome:
    if plan is None:
        raise InvalidInputError("no plan given")
    if by:
        require_free_names(schema.series, [by])
    joined = _join_companions(panel, companions, schema, [plan])
    if not by:
        omitted = _plans_without_actual(joined, companions, schema, plan)
        if not joined[plan].notna().any():
            raise InvalidInputError(
                f"no comparable plan: {omitted['n_plans_left_out']} plans without a panel row, "
                f"{len(joined)} panel rows without a plan"
            )
    table = plan_error(joined, schema, plan=plan, by=by)
    names = ["wape", "volume_error", "timing_error", "bias"]
    if not by:
        first = table.iloc[0]
        return table, {
            **first[names].to_dict(),
            **omitted,
            "n_without_plan": int(first["n_without_plan"]),
            "n_compared": int(first["n_compared"]),
        }
    defined = table.dropna(subset=["wape"])
    worst = defined.loc[defined["wape"].idxmax()] if not defined.empty else None
    return table, {
        "n_defined": len(defined),
        "worst_month": worst["month"] if worst is not None else pd.NaT,
        "worst": worst["wape"] if worst is not None else np.nan,
        "n_over": int((defined["bias"] > 0).sum()),
    }


def _plans_without_actual(
    joined: pd.DataFrame, companions: pd.DataFrame, schema: PanelSchema, plan: str
) -> dict[str, Any]:
    """Count the plans within the panel's range that found no row to compare with."""
    times = pd.DatetimeIndex(companions[schema.time])
    in_range = (times >= joined[schema.time].min()) & (times <= joined[schema.time].max())
    planned = companions.loc[in_range, list(schema.keys)].copy()
    planned[schema.time] = times[in_range]
    volume = as_float(companions.loc[in_range], plan)
    if np.isinf(volume).any():
        raise InvalidInputError(f"{plan!r} contains infinite values")
    matched = pd.MultiIndex.from_frame(planned).isin(
        pd.MultiIndex.from_frame(joined[list(schema.keys)])
    )
    left_out = ~matched & volume.notna()
    n_left_out = int(left_out.sum())
    share = share_of(volume, left_out)
    return {"n_plans_left_out": n_left_out, "share_left_out": share}


def _drivers(
    panel: pd.DataFrame,
    companions: pd.DataFrame | None,
    schema: PanelSchema,
    settings: EdaSettings,
    drivers: Sequence[str],
) -> Outcome:
    if not drivers:
        raise InvalidInputError("no drivers given")
    joined = _join_companions(panel, companions, schema, list(drivers))
    tables, best = [], []
    for driver in drivers:
        table = lagged_correlation(joined, schema, driver=driver, max_lag=settings.max_lag)
        table.insert(0, "driver", driver)
        tables.append(table)
        leading = table[(table["lag"] > 0) & table["correlation"].notna()]
        if len(leading):
            strongest = leading.loc[leading["correlation"].abs().idxmax()]
            best.append(
                f"{driver} {int(strongest['lag'])}"
                f" ({strongest['correlation']:.2f} / {strongest['limit']:.2f})"
            )
    return pd.concat(tables, ignore_index=True), {"strongest": ", ".join(best) or "-"}


def _label(value: Any) -> str:
    """Return a group key as text."""
    return " / ".join(map(str, value)) if isinstance(value, tuple) else str(value)
