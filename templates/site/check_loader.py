"""Check that the loader returns a table the shipcast package can use.

Run it from the copied folder: python check_loader.py
"""

import tomllib
from pathlib import Path

from loader import load

from shipcast import PanelSchema
from shipcast.panel import build_panel

CONFIG = Path(__file__).with_name("config.toml")


def main() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**config["schema"], "series": tuple(config["schema"]["series"])})

    table = load(config)
    panel = build_panel(table, schema, **config["panel"])

    print(f"loaded rows      : {len(table):,}")
    print(f"panel rows       : {len(panel):,}")
    print(f"series           : {len(panel[list(schema.series)].drop_duplicates()):,}")
    print(f"date range       : {table[schema.time].min()} to {table[schema.time].max()}")
    print(f"target total     : {table[schema.target].sum():,} (compare with the source)")
    print("OK: the table can be used by shipcast")


if __name__ == "__main__":
    main()
