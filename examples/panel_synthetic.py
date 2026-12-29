"""Aggregate the same synthetic records by day, week and month.

Only ``freq`` changes. The total stays the same at every frequency.
"""

import tomllib
from dataclasses import replace
from pathlib import Path

from quality_synthetic import make_clean_records

from shipcast import PanelSchema
from shipcast.panel import build_panel

CONFIG = Path(__file__).parents[1] / "config" / "example_quality_synthetic.toml"


def main() -> None:
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**cfg["schema"], "series": tuple(cfg["schema"]["series"])})
    records = make_clean_records(cfg["synthetic"], schema, cfg["records"]["key"])

    print(f"[synthetic] records: {len(records):,}, total: {records[schema.target].sum():,}")
    for freq in ("D", "W-MON", "MS"):
        # The schema is immutable, so derive a new one for each frequency.
        at_freq = replace(schema, freq=freq)
        observed = build_panel(records, at_freq)
        # Fill with zeros only if a period without records really means no demand.
        filled = build_panel(records, at_freq, fill_value=0)
        zero_share = 1 - len(observed) / len(filled)
        print(
            f"{freq:<6} rows: {len(observed):>6,}  filled: {len(filled):>6,}  "
            f"without records: {zero_share:>4.0%}  total: {filled[schema.target].sum():,}"
        )


if __name__ == "__main__":
    main()
