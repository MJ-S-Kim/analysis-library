"""Run every quality check on synthetic data with planted problems.

The checks report problems and never change the data. The order below is the one
to follow with real data: records first, then joins and plans, then the panel.
"""

import tomllib
from pathlib import Path

import numpy as np
import pandas as pd

from analysis_library import InvalidInputError, PanelSchema
from analysis_library.panel import build_panel
from analysis_library.quality import (
    check_columns,
    check_join,
    check_panel,
    check_records,
    check_versions,
    summarize_duplicates,
    validate_record_key,
)

CONFIG = Path(__file__).parents[1] / "config" / "example_quality_synthetic.toml"


def make_clean_records(cfg: dict, schema: PanelSchema, key: list[str]) -> pd.DataFrame:
    """Create shipment records in which one series starts late."""
    rng = np.random.default_rng(cfg["seed"])
    document, line = key
    product, customer_group = schema.series
    n_lines = cfg["lines_per_document"]
    n = cfg["n_documents"] * n_lines
    days = pd.date_range(cfg["start"], cfg["end"], freq="D")
    records = pd.DataFrame(
        {
            document: [f"D{i:05}" for i in np.arange(n) // n_lines],
            line: np.arange(n) % n_lines + 1,
            schema.time: np.repeat(rng.choice(days, cfg["n_documents"]), n_lines),
            product: rng.choice(cfg["products"], n),
            customer_group: rng.choice(cfg["customer_groups"], n),
            schema.target: np.ceil(
                rng.lognormal(cfg["mean_log_quantity"], cfg["sd_log_quantity"], n)
            ).astype(int),
        }
    )
    late = cfg["late_series"]
    too_early = (
        (records[product] == late["product"])
        & (records[customer_group] == late["customer_group"])
        & (records[schema.time] < pd.Timestamp(late["first_day"]))
    )
    return records[~too_early].reset_index(drop=True)


def plant_problems(records: pd.DataFrame, cfg: dict, schema: PanelSchema) -> pd.DataFrame:
    """Return a copy with repeated rows, returns, wrong dates, units and spellings."""
    dirty = records.copy()
    sizes = [cfg["n_negative"], cfg["n_wrong_year"], cfg["n_wrong_unit"], cfg["n_misspelled"]]
    # Reserve the rows copied below so they cannot double another planted problem.
    n_repeated = cfg["n_repeated"]
    rows = np.random.default_rng(cfg["seed"]).choice(
        len(dirty) - n_repeated, sum(sizes), replace=False
    )
    negative, wrong_year, wrong_unit, misspelled = np.split(rows, np.cumsum(sizes)[:-1])
    dirty.loc[negative, schema.target] *= -1
    dirty.loc[wrong_year, schema.time] += pd.DateOffset(years=cfg["wrong_years_ahead"])
    dirty.loc[wrong_unit, schema.target] *= cfg["wrong_unit_factor"]
    product = schema.series[0]
    dirty.loc[misspelled, product] = dirty.loc[misspelled, product].str.lower()
    return pd.concat([dirty, dirty.tail(n_repeated)], ignore_index=True)


def make_plans(records: pd.DataFrame, schema: PanelSchema, cfg: dict) -> pd.DataFrame:
    """Create plans of which only the final version was kept, published too late."""
    product = schema.series[0]
    month = pd.offsets.MonthBegin()
    first = month.rollback(records[schema.time].min())
    months = pd.date_range(first, records[schema.time].max(), freq=month)
    plans = pd.MultiIndex.from_product(
        [records[product].unique(), months], names=cfg["keys"]
    ).to_frame(index=False)
    plans[cfg["published_at"]] = plans[cfg["period"]] + pd.Timedelta(days=14)
    return plans


def show(title: str, result: pd.DataFrame) -> None:
    """Print the findings that need attention, including checks that did not run."""
    print(f"[synthetic] {title}")
    found = result[result["status"] != "ok"]
    print("all ok" if found.empty else found.to_string(float_format="{:g}".format), end="\n\n")


def main() -> None:
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**cfg["schema"], "series": tuple(cfg["schema"]["series"])})
    key, checks = cfg["records"]["key"], cfg["quality"]
    clean = make_clean_records(cfg["synthetic"], schema, key)
    dirty = plant_problems(clean, cfg["synthetic"], schema)

    show("1. Columns", check_columns(dirty))
    show("2. Duplicates", summarize_duplicates(dirty, key, target=schema.target))
    try:
        validate_record_key(dirty, key)
    except InvalidInputError as error:
        print(f"The key is rejected until the duplicates are resolved: {error}\n")
    show(
        "3. Records",
        check_records(dirty, time=schema.time, target=schema.target, **checks["records"]),
    )

    # The remaining checks need sound records. Here the clean version stands in for
    # the result of the user's decisions on the problems above.
    validate_record_key(clean, key)
    document = key[0]
    documents = clean[[document]].drop_duplicates()
    documents = documents.iloc[cfg["synthetic"]["n_unmatched_documents"] :]
    show("4. Join", check_join(clean, documents, target=schema.target, **checks["join"]))
    show(
        "5. Plan versions",
        check_versions(make_plans(clean, schema, checks["versions"]), **checks["versions"]),
    )
    # Leave gaps unfilled here. Zeros would hide the difference from missing data.
    show("6. Panel", check_panel(build_panel(clean, schema), schema, **checks["panel"]))


if __name__ == "__main__":
    main()
