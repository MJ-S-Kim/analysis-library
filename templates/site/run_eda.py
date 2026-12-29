"""Run the exploratory analyses and write a workbook, charts and a summary.

Run it from the copied folder, after check_quality.py, with the Python interpreter
in LOADER_GUIDE.md. Fill in [eda] in config.toml first.

The files contain figures from the real data. Do not send them outside or to an
external AI service, and do not copy them into the analysis-library repository.
"""

import tomllib

import pandas as pd
from loader import CONFIG, load

from analysis_library import PanelSchema
from analysis_library.eda import EdaSettings, run_eda, write_report


def load_companions(config: dict) -> dict:
    """Return plans and other variables to compare with the target, if there are any.

    To add them, return ``{"companions": table, "plan": column, "drivers": [columns]}``.
    The table has one row per series and period, stamped with the first day of the period.

    - Use the plan version known when the forecast is due, chosen with
      analysis_library.backtest.select_snapshot(). The final version may include information
      unavailable at the forecast date.
    - Drivers are summed over all series, so they must be quantities that add up.
      Never sum stock levels over time to reach a coarser frequency.
    """
    return {}


def main() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**config["schema"], "series": tuple(config["schema"]["series"])})
    # fill_value is set in [panel] only, so that every script treats gaps the same way.
    settings = EdaSettings(**config["eda"], **config["panel"])

    table: pd.DataFrame = load(config)
    result = run_eda(table, schema, settings, **load_companions(config))
    folder = CONFIG.parent / config["output"]["folder"]
    paths = write_report(result, folder)

    print(f"analyses done : {len(result.tables)}")
    for name, reason in result.skipped.items():
        print(f"skipped       : {name} ({reason})")
    print(f"files written : {len(paths)} in {folder}")


if __name__ == "__main__":
    main()
