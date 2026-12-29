"""Check that build_panel accepts the loaded table.

Run it from the copied folder: python check_loader.py
"""

import tomllib

import pandas as pd
from loader import CONFIG, load

from shipcast import PanelSchema
from shipcast.panel import build_panel


def main() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**config["schema"], "series": tuple(config["schema"]["series"])})

    table = load(config)
    panel = build_panel(table, schema, **config["panel"])

    print(f"loaded rows      : {len(table):,}")
    print(f"panel rows       : {len(panel):,}")
    print(f"series           : {len(panel[list(schema.series)].drop_duplicates()):,}")
    print(f"loaded dates     : {table[schema.time].min()} to {table[schema.time].max()}")
    print(f"panel dates      : {panel[schema.time].min()} to {panel[schema.time].max()}")
    print(f"loaded total     : {_total(table[schema.target]):,} (compare with the source)")
    print(f"panel total      : {_total(panel[schema.target]):,} (includes filled periods)")
    print("OK: build_panel completed. Verify the dates and totals against the source.")


def _total(values: pd.Series) -> int | float:
    # Sum narrow floats in double precision without rounding integer quantities.
    if pd.api.types.is_float_dtype(values):
        return values.to_numpy().sum(dtype=float)
    return values.sum()


if __name__ == "__main__":
    main()
