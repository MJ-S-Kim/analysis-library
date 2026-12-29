"""Analyses that relate the target to plans and other variables."""

from collections.abc import Sequence

import numpy as np
import pandas as pd

from shipcast.eda._inputs import CORRELATION_Z, panel_values, require_free_names, total_series
from shipcast.exceptions import InsufficientHistoryError, InvalidInputError
from shipcast.quality._inputs import column_names
from shipcast.schema import PanelSchema

_MIN_PAIRS = 3

_ERROR_COLUMNS = (
    "wape", "volume_error", "timing_error", "bias", "n_compared", "n_without_plan",
)  # fmt: skip


def lagged_correlation(
    panel: pd.DataFrame,
    schema: PanelSchema,
    *,
    driver: str,
    max_lag: int,
    difference: bool = True,
) -> pd.DataFrame:
    """Check whether another variable moves before the target.

    Args:
        panel: One row per series and period, including ``driver``.
        schema: Column roles of ``panel``.
        driver: Numeric column that may lead the target. Its sum over all series
            is used, so it must be a quantity that can be added up.
        max_lag: Largest shift in periods, in both directions.
        difference: Compare changes instead of levels. Two series that merely
            grow together are highly correlated in levels at every lag.

    Returns:
        One row per lag with ``correlation``, ``limit``, ``exceeds_limit`` and
        ``n_pairs``. At a positive lag the driver comes **before** the target.
        At lag k, pair target[t] with driver[t-k]. The limit is an approximate
        pointwise 95% white-noise reference using the remaining pair count.
        Differencing can induce serial dependence. The reference does not
        account for this, small samples or searching multiple lags.

    Raises:
        InsufficientHistoryError: If a lag leaves fewer than 3 pairs.
        InvalidInputError: If the panel violates the schema, lacks a period, has
            null or infinite drivers, or ``max_lag`` is negative.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import lagged_correlation
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": "A",
        ...         "month": pd.date_range("2026-01-01", periods=8, freq="MS"),
        ...         "ordered": [1, 5, 2, 8, 3, 9, 1, 4],
        ...         "shipped": [0, 1, 5, 2, 8, 3, 9, 1],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product",), freq="MS"
        ... )
        >>> result = lagged_correlation(panel, schema, driver="ordered", max_lag=2)
        >>> int(result.loc[result["correlation"].idxmax(), "lag"])
        1
    """
    if max_lag < 0:
        raise InvalidInputError("max_lag must not be negative")
    target, other = total_series(panel, schema), total_series(panel, schema, driver)
    if difference:
        target, other = target.diff().iloc[1:], other.diff().iloc[1:]
    if len(target) - max_lag < _MIN_PAIRS:
        raise InsufficientHistoryError(f"too few periods for max_lag={max_lag}")

    rows = []
    for lag in range(-max_lag, max_lag + 1):
        pairs = pd.DataFrame({"target": target, "driver": other.shift(lag)}).dropna()
        # Correlation is undefined for a constant, and numpy would warn about it.
        varies = pairs.nunique().min() > 1
        correlation = pairs["target"].corr(pairs["driver"]) if varies else np.nan
        limit = CORRELATION_Z / np.sqrt(len(pairs))
        rows.append((lag, correlation, limit, abs(correlation) > limit, len(pairs)))
    columns = ["lag", "correlation", "limit", "exceeds_limit", "n_pairs"]
    return pd.DataFrame(rows, columns=columns)


def plan_error(
    panel: pd.DataFrame, schema: PanelSchema, *, plan: str, by: Sequence[str] = ()
) -> pd.DataFrame:
    """Split absolute plan error into monthly net error and within-month cancellation.

    Only errors of opposite sign in the same series and month can offset each
    other. Timing differences can cause this, as can unrelated forecast errors.

    Args:
        panel: One row per series and period, more detailed than a month for the
            timing to be visible. A plan without a row is not compared, which
            may hide over-planning. A panel built with ``fill_value=0`` fills
            gaps for observed series only. ``plan`` must be the version known when the
            forecast is due, see :func:`shipcast.backtest.select_snapshot`.
        schema: Column roles of ``panel``.
        plan: Numeric column with the planned quantity. Rows where it is null are
            left out and counted.
        by: Grouping columns among the series columns, or ``"month"``.

    Returns:
        One row per group, or a single row, with the following columns. All errors
        use the sum of absolute actuals on compared rows as denominator.
        They are NaN when this sum is zero.

        - ``wape``: total absolute error.
        - ``volume_error``: part that remains after summing each series by month.
        - ``timing_error``: part that cancels within each series and month.
        - ``bias``: plan minus actual. Positive means over-planning.
        - ``n_compared`` and ``n_without_plan``: number of rows.

    Raises:
        InvalidInputError: If the panel violates the schema, ``by`` is invalid, or
            no row has a plan.

    Examples:
        >>> import pandas as pd
        >>> from shipcast import PanelSchema
        >>> from shipcast.eda import plan_error
        >>> panel = pd.DataFrame(
        ...     {
        ...         "product": "A",
        ...         "date": pd.to_datetime(["2026-01-05", "2026-01-06"]),
        ...         "shipped": [60, 40],
        ...         "planned": [40, 70],
        ...     }
        ... )
        >>> schema = PanelSchema(
        ...     time="date", target="shipped", series=("product",), freq="D"
        ... )
        >>> result = plan_error(panel, schema, plan="planned")
        >>> result[["wape", "volume_error", "timing_error"]].values.tolist()
        [[0.5, 0.1, 0.4]]
    """
    by = column_names(by)
    if not set(by) <= {*schema.series, "month"}:
        raise InvalidInputError(f"by must name series columns or 'month', got {by}")
    require_free_names(by, _ERROR_COLUMNS)
    require_free_names(
        [*schema.keys, schema.target, plan],
        ["_month", "_all", "_error", "_abs_error", "_abs_actual"],
    )
    values = panel_values(panel, schema, (plan,))
    times = pd.DatetimeIndex(values[schema.time]).tz_localize(None)
    # Avoid the name "month", which may be a column of the panel.
    values["_month"] = times.to_period("M").to_timestamp()
    has_plan = values[plan].notna()
    if not has_plan.any():
        raise InvalidInputError(f"{plan!r} has no usable value")

    # A panel column called "month" is meant only if it belongs to the series.
    groups = ["_month" if c == "month" and c not in schema.series else c for c in by]
    values["_all"] = 0
    keys = groups or ["_all"]
    compared = values[has_plan].copy()
    compared["_error"] = compared[plan] - compared[schema.target]
    compared["_abs_error"] = compared["_error"].abs()
    compared["_abs_actual"] = compared[schema.target].abs()
    fine = compared.groupby(keys, observed=True)[["_error", "_abs_error", "_abs_actual"]].sum()

    cells = list(dict.fromkeys([*keys, *schema.series, "_month"]))
    by_month = compared.groupby(cells, observed=True)["_error"].sum().abs()
    coarse = by_month.groupby(level=keys, observed=True).sum()
    actual = fine["_abs_actual"].where(fine["_abs_actual"] > 0)
    # The triangle inequality rules out negative cancellation except for rounding.
    cancellation = (fine["_abs_error"] - coarse).clip(lower=0)
    grouped = has_plan.groupby([values[c] for c in keys], observed=True)
    result = pd.DataFrame(
        {
            "wape": fine["_abs_error"] / actual,
            "volume_error": coarse / actual,
            "timing_error": cancellation / actual,
            "bias": fine["_error"] / actual,
            "n_compared": grouped.sum(),
            "n_without_plan": (~has_plan).groupby([values[c] for c in keys], observed=True).sum(),
        }
    )
    result = result.reset_index()
    return result.rename(columns={"_month": "month"}).drop(columns="_all", errors="ignore")
