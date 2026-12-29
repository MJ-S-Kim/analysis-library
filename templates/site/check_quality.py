"""Run the quality checks that apply to the loaded table and its panel.

Run it from the copied folder, after check_loader.py prints OK, with the Python
interpreter in LOADER_GUIDE.md. Fill in the [quality.*] settings first.

Joins and plans are checked inside loader.py, where their tables are available.
"""

import tomllib

import pandas as pd
from loader import CONFIG, load

from analysis_library import PanelSchema
from analysis_library.panel import build_panel
from analysis_library.quality import check_columns, check_panel, check_records, summarize_duplicates


def main() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**config["schema"], "series": tuple(config["schema"]["series"])})
    settings = config["quality"]

    table = load(config)
    # Ignore [panel] fill_value here. Filled zeros would hide the periods without data.
    panel = build_panel(table, schema)
    result = pd.concat(
        [
            check_columns(table),
            summarize_duplicates(table, config["records"]["key"], target=schema.target),
            check_records(table, time=schema.time, target=schema.target, **settings["records"]),
            check_panel(panel, schema, **settings["panel"]),
        ]
    )

    # The output describes the real data. Do not send it outside or to an external AI service.
    print(result.to_string(float_format="{:g}".format))
    print()
    print(result["status"].value_counts().to_string())
    print("Report every fail, review and skipped row to the user. Do not change the data.")


if __name__ == "__main__":
    main()
