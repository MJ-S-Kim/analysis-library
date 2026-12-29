"""Check that the loaded records have a unique key and can be made into a panel.

Run it from the copied folder with the Python interpreter in LOADER_GUIDE.md.

It cannot check meaning. A row number used as the key passes, and so does a date or
quantity column with the right type but the wrong meaning. Confirm the key and the
column choices with the user even if the script prints OK.
"""

import tomllib

import pandas as pd
from loader import CONFIG, load

from analysis_library import PanelSchema
from analysis_library.panel import build_panel
from analysis_library.quality import summarize_duplicates, validate_record_key


def main() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**config["schema"], "series": tuple(config["schema"]["series"])})
    key = config["records"]["key"]

    table = load(config)
    # Everything printed below comes from the real data. Do not send it outside, not even
    # in a bug report or to an external AI service.
    # Print the counts first, so that they are visible when the key is rejected.
    print(summarize_duplicates(table, key, target=schema.target).to_string(), end="\n\n")
    validate_record_key(table, key)
    panel = build_panel(table, schema, **config["panel"])

    print(f"loaded rows      : {len(table):,}")
    print(f"panel rows       : {len(panel):,}")
    print(f"series           : {len(panel[list(schema.series)].drop_duplicates()):,}")
    print(f"loaded dates     : {table[schema.time].min()} to {table[schema.time].max()}")
    print(f"panel dates      : {panel[schema.time].min()} to {panel[schema.time].max()}")
    # Compare the loaded total with the source for the same dates and filters.
    # A missing row and a duplicate of equal quantity can cancel out in the total.
    print(f"loaded total     : {_total(table[schema.target]):,} (compare with the source)")
    print(f"panel total      : {_total(panel[schema.target]):,} (includes filled periods)")
    print("OK: the key is unique and build_panel completed.")
    print("Review Q104 if it is not ok, and verify the dates and totals against the source.")


def _total(values: pd.Series) -> int | float:
    # Sum narrow floats in double precision without rounding integer quantities.
    if pd.api.types.is_float_dtype(values):
        return values.to_numpy().sum(dtype=float)
    return values.sum()


if __name__ == "__main__":
    main()
