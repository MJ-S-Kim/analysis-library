"""One chart per result table.

Every function takes a table returned by an analysis and returns a figure. The
text is in English because fonts for other languages are missing on some systems.
"""

from collections.abc import Sequence

import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator, PercentFormatter

# Colorblind-safe and used by meaning: the first for data, the second for a contrast.
_MAIN, _CONTRAST = "#257de0", "#f47230"
_SURFACE, _TEXT, _MUTED, _GRID = "#ffffff", "#191919", "#666666", "#e4e4e4"
_WIDTH, _HEIGHT, _DPI = 9.0, 4.2, 200
_MAX_PANELS = 8
_SHARE_TOP = 1.03
_SINGLE_DAY_MARKER = "o"
_NOISE_LABEL = "white noise (approx. 95%)"


def plot_trend(trend: pd.DataFrame, shifts: pd.DataFrame | None = None) -> Figure:
    """Draw the total over time and mark level shifts.

    Args:
        trend: Output of :func:`shipcast.eda.total_by_period`.
        shifts: Output of :func:`shipcast.eda.find_level_shifts`.
    """
    figure, (axes,) = _figure("Total per period")
    time = trend.columns[0]
    axes.plot(trend[time], trend["total"], color=_MAIN, linewidth=2)
    axes.yaxis.set_major_formatter(FuncFormatter(_compact))
    if trend["total"].min() >= 0:
        axes.set_ylim(bottom=0)
    if shifts is not None:
        for _, shift in shifts.iterrows():
            axes.axvline(shift[time], color=_MUTED, linewidth=1)
            axes.annotate(
                f"{shift['change']:+.0%}",
                (shift[time], 1),
                xycoords=("data", "axes fraction"),
                xytext=(4, -10),
                textcoords="offset points",
                color=_TEXT,
                fontsize=9,
            )
    return figure


def plot_decomposition(components: pd.DataFrame) -> Figure:
    """Draw the parts of the total below one another.

    Args:
        components: Output of :func:`shipcast.eda.decompose`.
    """
    names = ["observed", "trend", "seasonal", "remainder"]
    figure, all_axes = _figure("Trend and seasonality", rows=4, height=7.0, share_x=True)
    for axes, name in zip(all_axes, names, strict=True):
        axes.plot(components[components.columns[0]], components[name], color=_MAIN, linewidth=1.5)
        axes.set_title(name, loc="left", fontsize=9, color=_MUTED)
        axes.yaxis.set_major_formatter(FuncFormatter(_compact))
        axes.yaxis.set_major_locator(MaxNLocator(4))
    return figure


def plot_correlation(table: pd.DataFrame, title: str = "Correlation by lag") -> Figure:
    """Draw correlations by lag with the range expected from noise.

    Args:
        table: Output of :func:`shipcast.eda.autocorrelation` or
            :func:`shipcast.eda.lagged_correlation`.
        title: Title of the chart.
    """
    figure, (axes,) = _figure(title)
    axes.fill_between(
        table["lag"], -table["limit"], table["limit"], color=_GRID, linewidth=0, label=_NOISE_LABEL
    )
    axes.bar(table["lag"], table["correlation"], width=0.5, color=_MAIN, label="correlation")
    axes.axhline(0, color=_MUTED, linewidth=1)
    axes.set_ylim(-1, 1)
    axes.xaxis.set_major_locator(MaxNLocator(integer=True))
    axes.set_xlabel("lag in periods")
    _legend(axes)
    return figure


def plot_monthly_pattern(pattern: pd.DataFrame, by: Sequence[str] = ()) -> Figure:
    """Draw the cumulative share of a month over its remaining business days.

    Args:
        pattern: Table ``monthly_pattern`` or ``group_monthly_pattern`` of
            :class:`shipcast.eda.EdaResult`.
        by: Grouping columns. Each group gets its own panel, up to eight.
    """
    title = "Cumulative share of the month"
    if not by:
        figure, (axes,) = _figure(title)
        _draw_pattern(axes, pattern)
        _legend(axes)
        return figure
    groups = list(pattern.groupby(list(by), observed=True, sort=False))
    shown = groups[:_MAX_PANELS]
    if len(groups) > len(shown):
        title += f" (first {len(shown)} of {len(groups)} groups)"
    columns = min(len(shown), 4)
    rows = -(-len(shown) // columns)
    figure, all_axes = _figure(title, rows, columns, height=3.0 * rows + 0.8, share_x=True)
    for axes, (name, group) in zip(all_axes, shown, strict=False):
        _draw_pattern(axes, group)
        axes.set_title(
            " / ".join(map(str, name)), loc="left", fontsize=9, color=_TEXT, parse_math=False
        )
    for axes in all_axes[len(shown) :]:
        axes.set_visible(False)
    _legend(all_axes[0])
    return figure


def plot_month_end(shares: pd.DataFrame) -> Figure:
    """Draw the share of each month shipped on its last business days.

    Args:
        shares: Output of :func:`shipcast.eda.month_end_share` without groups.
    """
    figure, (axes,) = _figure("Share of the month on its last business days")
    axes.bar(shares["month"], shares["share"], width=18, color=_MAIN, label="actual")
    axes.plot(
        shares["month"],
        shares["even_share"],
        color=_CONTRAST,
        linewidth=2,
        label="if spread evenly",
    )
    axes.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    _legend(axes)
    return figure


def plot_demand_types(types: pd.DataFrame) -> Figure:
    """Compare the shares of series and volume per demand type and frequency.

    Args:
        types: Table ``demand_types`` of :class:`shipcast.eda.EdaResult`.
    """
    freqs = list(types["freq"].unique())
    order = ["smooth", "erratic", "intermittent", "lumpy", "too_few", "no_demand"]
    order = [name for name in reversed(order) if name in set(types["type"])]
    figure, all_axes = _figure("Demand types", 1, len(freqs), share_y=True)
    for axes, freq in zip(all_axes, freqs, strict=True):
        table = types[types["freq"] == freq].set_index("type")[["series_share", "volume_share"]]
        table = table.reindex(order, fill_value=0)
        position = range(len(order))
        axes.barh(
            [p + 0.2 for p in position], table["series_share"], 0.34, color=_MAIN, label="series"
        )
        axes.barh(
            [p - 0.2 for p in position],
            table["volume_share"],
            0.34,
            color=_CONTRAST,
            label="volume",
        )
        axes.set_yticks(position, order)
        volume = table["volume_share"]
        axes.set_xlim(min(0, volume.min()), max(1, volume.max()))
        axes.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        axes.set_title(freq, loc="left", fontsize=9, color=_TEXT)
        axes.grid(axis="y", visible=False)
        axes.grid(axis="x", color=_GRID, linewidth=0.8)
    _legend(all_axes[-1])
    return figure


def plot_concentration(ranking: pd.DataFrame) -> Figure:
    """Draw the cumulative share of volume over the ranked groups.

    Args:
        ranking: Output of :func:`shipcast.eda.concentration`.
    """
    figure, (axes,) = _figure("Cumulative share of volume by rank")
    marker = "o" if len(ranking) <= 30 else None
    axes.plot(ranking["rank"], ranking["cumulative_share"], color=_MAIN, linewidth=2, marker=marker)
    axes.set_ylim(0, max(_SHARE_TOP, ranking["cumulative_share"].max()))
    axes.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes.xaxis.set_major_locator(MaxNLocator(integer=True))
    axes.set_xlabel("rank by volume")
    return figure


def plot_plan_error(errors: pd.DataFrame) -> Figure:
    """Draw the monthly error of the plan, split into volume and timing.

    Args:
        errors: Output of :func:`shipcast.eda.plan_error` with ``by="month"``.
    """
    figure, (axes,) = _figure("Plan error relative to actuals")
    volume, timing = errors["volume_error"], errors["timing_error"]
    style = {"width": 18, "edgecolor": _SURFACE, "linewidth": 1}
    axes.bar(errors["month"], volume, color=_MAIN, label="wrong monthly volume", **style)
    axes.bar(errors["month"], timing, bottom=volume, color=_CONTRAST, label="wrong timing", **style)
    axes.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    _legend(axes)
    return figure


def _draw_pattern(axes: Axes, pattern: pd.DataFrame) -> None:
    """Draw the median curve with the middle half of the months around it."""
    axes.fill_between(
        pattern["days_left"],
        pattern["cumulative_q25"],
        pattern["cumulative_q75"],
        color=_MAIN,
        alpha=0.15,
        linewidth=0,
        label="middle half of months",
    )
    axes.plot(
        pattern["days_left"],
        pattern["cumulative_median"],
        color=_MAIN,
        linewidth=2,
        label="median",
        marker=_SINGLE_DAY_MARKER if len(pattern) == 1 else None,
    )
    # Time runs to the right, towards the last business day.
    if len(pattern) > 1:
        axes.set_xlim(pattern["days_left"].max(), 0)
    # Returns can put cumulative net volume outside the usual percentage range.
    axes.set_ylim(
        min(0, pattern["cumulative_q25"].min()), max(_SHARE_TOP, pattern["cumulative_q75"].max())
    )
    axes.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes.xaxis.set_major_locator(MaxNLocator(5, integer=True))
    axes.set_xlabel("business days left")


def _figure(
    title: str,
    rows: int = 1,
    columns: int = 1,
    height: float = _HEIGHT,
    share_x: bool = False,
    share_y: bool = False,
) -> tuple[Figure, list[Axes]]:
    """Create a figure with quiet axes, without touching global matplotlib state."""
    figure = Figure(figsize=(_WIDTH, height), dpi=_DPI, layout="constrained", facecolor=_SURFACE)
    grid = figure.subplots(rows, columns, sharex=share_x, sharey=share_y, squeeze=False)
    figure.suptitle(title, x=0.01, ha="left", fontsize=12, color=_TEXT, parse_math=False)
    for axes in grid.flat:
        axes.spines[["top", "right", "left"]].set_visible(False)
        axes.spines["bottom"].set_color(_GRID)
        axes.tick_params(colors=_MUTED, labelsize=9, length=0)
        axes.xaxis.label.set(color=_MUTED, fontsize=9)
        axes.grid(axis="y", color=_GRID, linewidth=0.8)
        axes.set_axisbelow(True)
    return figure, list(grid.flat)


def _legend(axes: Axes) -> None:
    """Place the legend above the plot, where it cannot cover any data."""
    handles, names = axes.get_legend_handles_labels()
    axes.figure.legend(
        handles,
        names,
        loc="outside upper right",
        ncols=len(names),
        frameon=False,
        fontsize=9,
        labelcolor=_TEXT,
    )


def _compact(value: float, _position: int) -> str:
    """Format an axis value without scientific notation."""
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e4, "K")):
        if abs(value) >= size:
            return f"{value / (1e3 if suffix == 'K' else size):,.4g}{suffix}"
    return f"{value:,.4g}"
