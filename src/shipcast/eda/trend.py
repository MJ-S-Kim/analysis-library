"""Analyses of the total over time: change, seasonality and level shifts."""

from typing import Any

import numpy as np
import pandas as pd

from shipcast.eda._inputs import CORRELATION_Z, require_free_names, total_series
from shipcast.exceptions import InsufficientHistoryError, InvalidInputError
from shipcast.schema import PanelSchema

_SEASONAL_SMOOTHER = 7
_SHUFFLE_QUANTILE = 0.95


def total_by_period(
    panel: pd.DataFrame, schema: PanelSchema, *, season_length: int | None = None
) -> pd.DataFrame:
    """Sum all series and compare each period with earlier ones.

    Args:
        panel: One row per series and period. No period may be absent from
            every series.
        schema: Column roles of ``panel``.
        season_length: Periods per season, such as 12 for monthly data with a
            yearly pattern.

    Returns:
        One row per period with ``total``, ``change`` (relative to the period
        before) and, if ``season_length`` is given, ``season_change`` (relative
        to the same period one season before). Changes from zero are NaN.

    Raises:
        InvalidInputError: If the panel violates the schema or lacks a period.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import total_by_period
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": ["A", "B", "A", "B"],
        ...         "month": pd.to_datetime(["2026-01-01"] * 2 + ["2026-02-01"] * 2),
        ...         "shipped": [10, 30, 20, 40],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product",), freq="MS"
        ... )
        >>> total_by_period(panel, schema)[["total", "change"]].values.tolist()
        [[40.0, nan], [60.0, 0.5]]
    """
    total = total_series(panel, schema)
    result = pd.DataFrame({"total": total, "change": _relative_change(total, 1)})
    if season_length is not None:
        if season_length < 1:
            raise InvalidInputError("season_length must be at least 1")
        result["season_change"] = _relative_change(total, season_length)
    require_free_names([schema.time], result.columns)
    return result.reset_index()


def decompose(
    panel: pd.DataFrame,
    schema: PanelSchema,
    *,
    season_length: int,
    seasonal_smoother: int = _SEASONAL_SMOOTHER,
) -> pd.DataFrame:
    """Split the total into trend, seasonality and remainder with STL.

    With few seasons, part of the noise ends up in the seasonal component. Judge its
    size with :func:`seasonal_strength_limit`.

    Requires statsmodels (``pip install "shipcast[stats]"``).

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        season_length: Periods per season, at least 2.
        seasonal_smoother: Number of seasons over which the seasonal pattern may
            evolve. Odd and at least 3. Larger values keep it more stable.

    Returns:
        One row per period with ``observed``, ``trend``, ``seasonal`` and
        ``remainder``, where the last three add up to the first.

    Raises:
        InsufficientHistoryError: If there are fewer than two full seasons.
        InvalidInputError: If the panel violates the schema, lacks a period, the total
            does not vary or a parameter is out of range.
    """
    total = total_series(panel, schema)
    if season_length < 2 or seasonal_smoother < 3 or seasonal_smoother % 2 == 0:
        raise InvalidInputError(
            "season_length must be at least 2 and seasonal_smoother an odd number from 3"
        )
    if len(total) < 2 * season_length:
        raise InsufficientHistoryError(
            f"decomposition needs {2 * season_length} periods, found {len(total)}"
        )
    require_free_names([schema.time], ["observed", "trend", "seasonal", "remainder"])
    if total.nunique() == 1:
        raise InvalidInputError("the total does not vary")
    fit = _fit_stl(total.to_numpy(), season_length, seasonal_smoother)
    return pd.DataFrame(
        {
            schema.time: total.index,
            "observed": total.to_numpy(),
            "trend": fit.trend,
            "seasonal": fit.seasonal,
            "remainder": fit.resid,
        }
    )


def component_strength(components: pd.DataFrame) -> pd.Series:
    """Measure how much trend and seasonality stand out from the remainder.

    Args:
        components: Output of :func:`decompose`.

    Returns:
        ``trend`` and ``seasonal``, each from 0 (none) to 1 (dominant). NaN if the
        component and the remainder do not vary.

    Raises:
        InvalidInputError: If a component column is missing.

    Examples:
        >>> import pandas as pd
        >>> from shipcast.eda import component_strength
        >>> components = pd.DataFrame(
        ...     {"trend": [1, 1, 1, 1], "seasonal": [2, -2, 2, -2], "remainder": [1, 1, -1, -1]}
        ... )
        >>> component_strength(components).to_dict()
        {'trend': 0.0, 'seasonal': 0.8}
    """
    missing = sorted({"trend", "seasonal", "remainder"} - set(components.columns))
    if missing:
        raise InvalidInputError(f"components is missing columns: {missing}")
    remainder = components["remainder"]
    strength = {}
    for name in ("trend", "seasonal"):
        variance = (components[name] + remainder).var()
        strength[name] = max(0.0, 1 - remainder.var() / variance) if variance > 0 else np.nan
    return pd.Series(strength)


def seasonal_strength_limit(
    components: pd.DataFrame,
    *,
    season_length: int,
    seasonal_smoother: int = _SEASONAL_SMOOTHER,
    n_shuffles: int = 200,
    seed: int = 0,
) -> float:
    """Return the 95th percentile of seasonal strength after shuffling.

    Refit STL to permutations of the detrended observations. This descriptive
    reference measures how much apparent seasonality STL can extract after
    randomizing the order. It is not a calibrated significance threshold:
    detrending is estimated and shuffling breaks serial dependence. With few
    cycles even a real pattern may fall below the reference.

    Requires statsmodels (``pip install "shipcast[stats]"``).

    Args:
        components: Output of :func:`decompose`.
        season_length: Value used in :func:`decompose`.
        seasonal_smoother: Value used in :func:`decompose`.
        n_shuffles: Number of repetitions.
        seed: Seed of the random order, for repeatable results.

    Returns:
        Empirical quantile, or NaN for constant detrended values.

    Raises:
        InvalidInputError: If a component column is missing or ``n_shuffles`` is
            less than 1.
    """
    if n_shuffles < 1:
        raise InvalidInputError("n_shuffles must be at least 1")
    component_strength(components)  # Validates the columns.
    detrended = (components["seasonal"] + components["remainder"]).to_numpy()
    if np.ptp(detrended) == 0:
        return np.nan
    rng = np.random.default_rng(seed)
    strengths = []
    for _ in range(n_shuffles):
        fit = _fit_stl(rng.permutation(detrended), season_length, seasonal_smoother)
        parts = {"trend": fit.trend, "seasonal": fit.seasonal, "remainder": fit.resid}
        strengths.append(component_strength(pd.DataFrame(parts))["seasonal"])
    return float(np.quantile(strengths, _SHUFFLE_QUANTILE))


def autocorrelation(panel: pd.DataFrame, schema: PanelSchema, *, max_lag: int) -> pd.DataFrame:
    """Correlate the total with its own past.

    Requires statsmodels (``pip install "shipcast[stats]"``).

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        max_lag: Largest distance in periods.

    Returns:
        One row per lag with ``correlation``, ``limit`` (an approximate pointwise
        95% white-noise reference) and ``exceeds_limit``.

    Raises:
        InsufficientHistoryError: If there are not more than ``max_lag`` periods.
        InvalidInputError: If the panel violates the schema, lacks a period, does
            not vary, or ``max_lag`` is less than 1.
    """
    from statsmodels.tsa.stattools import acf

    total = total_series(panel, schema)
    if max_lag < 1:
        raise InvalidInputError("max_lag must be at least 1")
    if len(total) <= max_lag:
        raise InsufficientHistoryError(f"needs more than {max_lag} periods, found {len(total)}")
    if total.nunique() == 1:
        raise InvalidInputError("the total does not vary")
    correlation = acf(total.to_numpy(), nlags=max_lag, fft=False)[1:]
    limit = CORRELATION_Z / np.sqrt(len(total))
    return pd.DataFrame(
        {
            "lag": range(1, max_lag + 1),
            "correlation": correlation,
            "limit": limit,
            "exceeds_limit": np.abs(correlation) > limit,
        }
    )


def find_level_shifts(
    panel: pd.DataFrame, schema: PanelSchema, *, window: int, min_change: float
) -> pd.DataFrame:
    """Find periods at which the typical total differs before and after.

    The median of the ``window`` periods from each point on is compared with the
    median of the ``window`` periods before it. Each split needs a full window
    on both sides and must reduce the sum of absolute deviations. This rule
    can flag steady growth as well as abrupt changes. Short windows, especially
    one or two periods, are sensitive to single surges.

    Args:
        panel: One row per series and period.
        schema: Column roles of ``panel``.
        window: Periods compared on each side. Use a full season, because a
            shorter window mistakes seasonality for a shift.
        min_change: Smallest relative change to report, such as 0.2 for 20%.

    Returns:
        One row per shift with ``before``, ``after`` and ``change``. Of nearby
        candidates within ``window``, only the point that best separates two
        levels is kept. ``change`` is infinite if the level before was zero.

    Raises:
        InsufficientHistoryError: If there are fewer than ``2 * window`` periods.
        InvalidInputError: If the panel violates the schema, lacks a period, or
            a parameter is not positive.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import find_level_shifts
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": "A",
        ...         "month": pd.date_range("2026-01-01", periods=8, freq="MS"),
        ...         "shipped": [10, 11, 10, 11, 20, 21, 20, 21],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product",), freq="MS"
        ... )
        >>> shifts = find_level_shifts(panel, schema, window=3, min_change=0.5)
        >>> shifts["month"].dt.month.tolist(), shifts["change"].tolist()
        ([5], [0.8181818181818182])
    """
    total = total_series(panel, schema)
    require_free_names([schema.time], ["before", "after", "change"])
    if window < 1 or not np.isfinite(min_change) or min_change <= 0:
        raise InvalidInputError("window and min_change must be positive")
    if len(total) < 2 * window:
        raise InsufficientHistoryError(f"needs {2 * window} periods, found {len(total)}")

    split = range(window, len(total) - window + 1)
    result = pd.DataFrame(
        [_compare_sides(total.to_numpy(), point, window) for point in split],
        columns=["before", "after", "gain"],
        index=total.index[window : len(total) - window + 1],
    )
    step = result["after"] - result["before"]
    with np.errstate(divide="ignore", invalid="ignore"):
        result.insert(2, "change", step.to_numpy() / result["before"].abs().to_numpy())
    # Even windows can have different midpoint medians but overlapping median
    # intervals. Then a single level fits just as well as two.
    candidates = result[(result["change"].abs() >= min_change) & (result["gain"] > 0)]
    order = candidates.sort_values("gain", ascending=False, kind="stable").index
    position = pd.Series(range(len(total)), index=total.index)
    kept: list[pd.Timestamp] = []
    for period in order:
        if all(abs(position[period] - position[other]) >= window for other in kept):
            kept.append(period)
    shifts = result.loc[sorted(kept)].drop(columns="gain")
    return shifts.rename_axis(schema.time).reset_index()


def _fit_stl(values: np.ndarray, season_length: int, seasonal_smoother: int) -> Any:
    """Fit STL with settings that hold up with only a few seasons."""
    # Optional dependency, so that the other analyses work without it.
    from statsmodels.tsa.seasonal import STL

    # With three seasons, local lines or robust weights let the seasonal component
    # reproduce the data exactly and leave a remainder of zero.
    return STL(
        values, period=season_length, seasonal=seasonal_smoother, seasonal_deg=0, robust=False
    ).fit()


def _compare_sides(values: np.ndarray, point: int, window: int) -> tuple[float, float, float]:
    """Return the medians around a point and how much better two levels fit than one."""
    before, after = values[point - window : point], values[point : point + window]
    levels = np.median(before), np.median(after)
    both = np.concatenate([before, after])
    one_level = np.abs(both - np.median(both)).sum()
    two_levels = np.abs(before - levels[0]).sum() + np.abs(after - levels[1]).sum()
    return *levels, one_level - two_levels


def _relative_change(total: pd.Series, lag: int) -> pd.Series:
    """Return the change relative to ``lag`` periods before, or NaN after zero."""
    before = total.shift(lag)
    return (total - before) / before.abs().where(before != 0)
