"""Output of the analyses as an Excel workbook, charts and a written summary."""

import re
import tomllib
from collections.abc import Callable
from datetime import datetime
from importlib.resources import files
from numbers import Integral
from pathlib import Path
from typing import Any

import pandas as pd

from shipcast.eda.runner import EdaResult
from shipcast.exceptions import InvalidInputError
from shipcast.quality._inputs import column_names

_WORKBOOK, _SUMMARY, _CHARTS = "eda_tables.xlsx", "eda_summary.md", "charts"
_MAX_COLUMN_WIDTH = 60
_WIDTH_SAMPLE_ROWS, _WIDTH_SCALE, _WIDTH_PADDING = 200, 1.3, 2
_EXCEL_MAX_DATA_ROWS = 1_048_576 - 1
_EXCEL_INTEGER_LIMIT = 10**15
# Control characters other than tab, line feed and carriage return.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def write_report(
    result: EdaResult,
    folder: Path | str,
    *,
    synthetic: bool = False,
    max_rows: int = 100_000,
) -> list[Path]:
    """Write an Excel workbook, one PNG per chart and a Markdown summary.

    Charts use the full tables even if the workbook is truncated. Numbered
    driver charts share the drivers sheet. Existing files with the same names
    are replaced.

    Requires matplotlib and openpyxl (``pip install "shipcast[report]"``).

    Args:
        result: Output of :func:`shipcast.eda.run_eda`.
        folder: Folder for the files, created if needed. Results of real data
            must stay outside the repository.
        synthetic: Mark the files as made from synthetic data.
        max_rows: Largest number of rows written per sheet. The workbook and the
            summary say where a table was cut.

    Returns:
        Paths of the written files.

    Raises:
        InvalidInputError: If ``max_rows`` is outside Excel's data row range.
    """
    if not 1 <= max_rows <= _EXCEL_MAX_DATA_ROWS:
        raise InvalidInputError(f"max_rows must be between 1 and {_EXCEL_MAX_DATA_ROWS}")
    labels = tomllib.loads(files("shipcast.eda").joinpath("labels.toml").read_text("utf-8"))
    folder = Path(folder)
    prefix = "synthetic_" if synthetic else ""
    charts = folder / _CHARTS
    charts.mkdir(parents=True, exist_ok=True)

    workbook = folder / f"{prefix}{_WORKBOOK}"
    _write_workbook(result, workbook, labels, max_rows)
    images = {}
    for name, draw in _chart_functions(result).items():
        images[name] = charts / f"{prefix}{name}.png"
        draw().savefig(images[name])
    summary = folder / f"{prefix}{_SUMMARY}"
    text = _summary_text(result, labels, workbook.name, images, synthetic, max_rows)
    summary.write_text(text, encoding="utf-8")
    return [workbook, summary, *images.values()]


def _chart_functions(result: EdaResult) -> dict[str, Callable]:
    """Return a function that draws the chart of each analysis that has one."""
    from shipcast.eda import plots

    tables = result.tables
    draw = {
        "trend": lambda: plots.plot_trend(tables["trend"], tables.get("level_shifts")),
        "decomposition": lambda: plots.plot_decomposition(tables["decomposition"]),
        "autocorrelation": lambda: plots.plot_correlation(
            tables["autocorrelation"], "Correlation of the total with its past"
        ),
        "monthly_pattern": lambda: plots.plot_monthly_pattern(tables["monthly_pattern"]),
        "month_end": lambda: plots.plot_month_end(tables["month_end"]),
        "group_monthly_pattern": lambda: plots.plot_monthly_pattern(
            tables["group_monthly_pattern"], column_names(result.settings.group_by)
        ),
        "demand_types": lambda: plots.plot_demand_types(tables["demand_types"]),
        "concentration": lambda: plots.plot_concentration(tables["concentration"]),
        "plan_error_by_month": lambda: plots.plot_plan_error(tables["plan_error_by_month"]),
    }
    draw = {name: function for name, function in draw.items() if name in tables}
    if "drivers" in tables:
        for number, (driver, table) in enumerate(tables["drivers"].groupby("driver", sort=False)):
            # Number the files, because a column name may not be a valid file name.
            draw[f"drivers_{number + 1}"] = lambda table=table, driver=driver: (
                plots.plot_correlation(table, f"{driver}: positive lag = before the target")
            )
    return draw


def _write_workbook(result: EdaResult, path: Path, labels: dict, max_rows: int) -> None:
    """Write an overview followed by one sheet per table."""
    overview = labels["overview"]
    rows = []
    # Follow the order of the labels, so that skipped analyses keep their place.
    for name, label in labels["analysis"].items():
        if name in result.tables:
            status, note = overview["done"], _cut_note(result.tables[name], labels, max_rows)
        elif name in result.skipped:
            status, note = overview["skipped"], result.skipped[name]
        else:
            continue
        rows.append((name, label["title"], label["question"], status, note))
    if overview["sheet"].casefold() in {name.casefold() for name in result.tables}:
        raise InvalidInputError("the overview sheet name clashes with an analysis")
    sheets = {overview["sheet"]: pd.DataFrame(rows, columns=overview["columns"])}
    sheets |= {name: table.head(max_rows) for name, table in result.tables.items()}

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, table in sheets.items():
            _for_excel(table).to_excel(writer, sheet_name=name, index=False, freeze_panes=(1, 0))
            sheet = writer.sheets[name]
            for cells in sheet.iter_rows():
                for cell in cells:
                    # Codes like "=A1" and "#N/A" must stay literal text.
                    if cell.data_type in {"f", "e"}:
                        cell.data_type = "s"
            for cells in sheet.iter_cols(
                min_row=1, max_row=min(len(table) + 1, _WIDTH_SAMPLE_ROWS)
            ):
                width = max(len(str(cell.value)) for cell in cells if cell.value is not None)
                letter = cells[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    width * _WIDTH_SCALE + _WIDTH_PADDING, _MAX_COLUMN_WIDTH
                )


def _for_excel(table: pd.DataFrame) -> pd.DataFrame:
    """Keep local times and sanitize both column names and values."""
    # pandas 2 can keep the original time zone when mapping a Categorical.
    return table.astype(object).map(_excel_value).rename(columns=_excel_value)


def _excel_value(value: Any) -> Any:
    """Preserve codes Excel would round and remove unsupported XML characters."""
    if isinstance(value, str):
        return _CONTROL.sub("\ufffd", value)
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.replace(tzinfo=None)
    if isinstance(value, Integral) and abs(int(value)) >= _EXCEL_INTEGER_LIMIT:
        return str(value)
    return value


def _cut_note(table: pd.DataFrame, labels: dict, max_rows: int) -> str:
    """Say that a sheet does not hold the whole table."""
    if len(table) <= max_rows:
        return ""
    return labels["report"]["truncated"].format(limit=max_rows, total=len(table))


def _summary_text(
    result: EdaResult,
    labels: dict,
    workbook: str,
    images: dict[str, Path],
    synthetic: bool,
    max_rows: int,
) -> str:
    """Write the key figures of each analysis with what to check about them."""
    report = labels["report"]
    lines = [f"# {report['title']}", ""]
    if synthetic:
        lines += [report["synthetic"], ""]
    lines += [report["notice"].format(workbook=workbook), ""]
    for name, label in labels["analysis"].items():
        if name not in result.tables:
            continue
        lines += [f"## {label['title']}", "", f"**{label['question']}**", ""]
        lines += [f"- {_fill(label['fact'], result.facts[name])}"]
        lines += [f"- {report['check']}: {label['check']}"]
        note = _cut_note(result.tables[name], labels, max_rows)
        lines += [f"- {report['sheet']}: `{name}`{f' ({note})' if note else ''}", ""]
        for image_name, path in images.items():
            if image_name == name or image_name.startswith(f"{name}_") and name == "drivers":
                lines += [f"![{label['title']}]({_CHARTS}/{path.name})", ""]
    if result.skipped:
        lines += [f"## {report['skipped']}", ""]
        for name, reason in result.skipped.items():
            lines += [f"- {labels['analysis'][name]['title']}: {reason}"]
        lines += [""]
    return "\n".join(lines)


def _fill(template: str, facts: dict[str, Any]) -> str:
    """Insert key figures, showing a dash for those that are undefined."""
    return template.format_map({name: _Fact(value) for name, value in facts.items()})


class _Fact:
    """A value whose format falls back to a dash when it is missing."""

    def __init__(self, value: Any) -> None:
        self.value = value

    def __format__(self, spec: str) -> str:
        return "-" if pd.isna(self.value) else format(self.value, spec)
