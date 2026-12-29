"""Explore synthetic shipments and write a workbook, charts and a summary.

The data contains known patterns: a month-end surge that differs by site, a level
shift, a few dominant customers, and production that moves two weeks ahead.
The results only show that the analyses find them.
"""

import tomllib
from pathlib import Path

import numpy as np
import pandas as pd

from shipcast import PanelSchema
from shipcast.eda import EdaSettings, classify_demand, run_eda, write_report
from shipcast.panel import build_panel

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "config" / "example_eda_synthetic.toml"


def make_records(cfg: dict, schema: PanelSchema, settings: EdaSettings) -> pd.DataFrame:
    """Create shipments on business days with the patterns described above."""
    rng = np.random.default_rng(cfg["seed"])
    site, customer = schema.series
    workday = pd.offsets.CustomBusinessDay(weekmask=settings.weekmask, holidays=settings.holidays)
    days = pd.date_range(cfg["start"], cfg["end"], freq=workday)
    # busday_count includes the shipping day and excludes the start of next month.
    left = (
        np.busday_count(
            days.to_numpy().astype("datetime64[D]"),
            (days + pd.offsets.MonthBegin()).to_numpy().astype("datetime64[D]"),
            busdaycal=workday.calendar,
        )
        - 1
    )
    phase = days.day_of_year / cfg["season_days"]
    season = 1 + cfg["season_amplitude"] * np.sin(2 * np.pi * phase)
    level = np.where(days >= pd.Timestamp(cfg["level_shift_on"]), 1 + cfg["level_shift"], 1)

    parts = []
    for number in range(cfg["n_customers"]):
        size = cfg["size_decay"] ** number
        name, surge = list(cfg["sites"].items())[number % len(cfg["sites"])]
        multiplier = 1 + surge * (left < settings.month_end_days)
        chance = np.clip(cfg["base_chance"] * np.sqrt(size) * multiplier, cfg["min_chance"], 1)
        ships = rng.random(len(days)) < chance
        mean = cfg["mean_quantity"] * size * season * level * multiplier
        parts.append(
            pd.DataFrame(
                {
                    schema.time: days[ships],
                    site: name,
                    customer: cfg["customer_format"].format(number + 1),
                    schema.target: rng.poisson(mean[ships]) + 1,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def make_companions(records: pd.DataFrame, schema: PanelSchema, config: dict) -> pd.DataFrame:
    """Create plans spread evenly within a month and production that leads shipments."""
    cfg = config["synthetic"]
    plan = config["companions"]["plan"]
    (production,) = config["companions"]["drivers"]
    rng = np.random.default_rng(cfg["seed"])
    series = list(schema.series)
    panel = build_panel(records, schema, fill_value=config["eda"]["fill_value"])
    by_month = panel.groupby([*series, panel[schema.time].dt.to_period("M")])[schema.target]
    volume_error = rng.normal(1, cfg["plan_volume_error"], len(panel))
    panel[plan] = by_month.transform("mean") * volume_error
    # Production of one week is shipped some weeks later.
    lead = cfg["production_lead_weeks"]
    ahead = panel.groupby(series)[schema.target].shift(-lead).fillna(panel[schema.target])
    panel[production] = ahead * rng.normal(1, cfg["production_noise"], len(panel))
    return panel.drop(columns=schema.target)


def main() -> None:
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**cfg["schema"], "series": tuple(cfg["schema"]["series"])})
    settings = EdaSettings(**cfg["eda"])
    records = make_records(cfg["synthetic"], schema, settings)

    # Each analysis can be used on its own ...
    panel = build_panel(records, schema, fill_value=settings.fill_value)
    print("[synthetic] Demand types of single series")
    print(classify_demand(panel, schema).head().round(2).to_string(), end="\n\n")

    # ... or all of them at once.
    result = run_eda(
        records,
        schema,
        settings,
        companions=make_companions(records, schema, cfg),
        **cfg["companions"],
    )
    folder = ROOT / cfg["output"]["folder"]
    paths = write_report(result, folder, synthetic=True)
    print(f"[synthetic] Analyses done: {len(result.tables)}, skipped: {result.skipped}")
    print(f"[synthetic] Files written to {folder}: {len(paths)}")


if __name__ == "__main__":
    main()
