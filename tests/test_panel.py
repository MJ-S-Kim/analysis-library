import importlib.util
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from analysis_library import InvalidInputError, PanelSchema
from analysis_library.backtest import naive, run_backtest
from analysis_library.panel import build_panel

TEMPLATE = Path(__file__).parents[1] / "templates" / "site"


def make_schema(freq="MS", series=("item",)):
    return PanelSchema(time="date", target="y", series=series, freq=freq)


def make_records(n=500):
    rng = np.random.default_rng(0)
    days = pd.date_range("2025-01-01", "2025-12-31", freq="D")
    return pd.DataFrame(
        {
            "item": rng.choice(["a", "b"], n),
            "date": rng.choice(days, n) + pd.Timedelta(hours=13),
            "y": rng.integers(-5, 100, n),
        }
    )


@pytest.mark.parametrize("fill_value", [None, 0])
@pytest.mark.parametrize("freq", ["D", "W-MON", "MS", "QS", "YS"])
def test_total_is_preserved_and_keys_are_unique(freq, fill_value):
    records = make_records()
    panel = build_panel(records, make_schema(freq), fill_value=fill_value)
    assert panel["y"].sum() == records["y"].sum()
    assert not panel.duplicated(["item", "date"]).any()


@pytest.mark.parametrize(("freq", "alias"), [("D", "D"), ("W-MON", "W-SUN"), ("MS", "M")])
def test_periods_match_pandas_periods(freq, alias):
    records = make_records()
    start = records["date"].dt.to_period(alias).dt.start_time
    expected = records.groupby([records["item"], start])["y"].sum()
    panel = build_panel(records, make_schema(freq)).set_index(["item", "date"])["y"]
    assert panel.index.equals(expected.index)
    assert panel.tolist() == expected.tolist()


def test_aggregating_twice_equals_aggregating_once():
    records = make_records()
    daily = build_panel(records, make_schema("D"))
    monthly = make_schema("MS")
    pd.testing.assert_frame_equal(build_panel(daily, monthly), build_panel(records, monthly))


def test_fill_adds_only_existing_series():
    records = pd.DataFrame(
        {
            "item": ["a", "b"],
            "site": ["x", "y"],
            "date": pd.to_datetime(["2025-01-10", "2025-03-10"]),
            "y": [1, 2],
        }
    )
    panel = build_panel(records, make_schema(series=("item", "site")), fill_value=0)
    assert panel["y"].tolist() == [1, 0, 0, 0, 0, 2]
    assert set(zip(panel["item"], panel["site"], strict=True)) == {("a", "x"), ("b", "y")}


def test_filled_positions_match_a_join_on_observed_series_and_periods():
    records = make_records(n=100)
    records["item"] = pd.Categorical(records["item"], categories=["b", "a", "unused"])
    records["site"] = (records["y"] % 3).astype("Int64")
    schema = make_schema("W-MON", series=("item", "site"))
    observed = build_panel(records, schema)
    series = observed[list(schema.series)].drop_duplicates()
    periods = pd.date_range(observed.date.min(), observed.date.max(), freq=schema.freq)
    grid = series.merge(pd.DataFrame({"date": periods}), how="cross")
    expected = grid.merge(observed, how="left", on=list(schema.keys)).fillna({"y": -1})
    pd.testing.assert_frame_equal(
        build_panel(records, schema, fill_value=-1), expected.astype({"y": "int64"})
    )


@pytest.mark.parametrize(
    ("dtype", "fill_value", "expected_dtype"),
    [
        ("int64", 0, "int64"),
        ("int64", 0.0, "int64"),
        ("int64", 0.5, "float64"),
        ("int8", 300, "int32"),
        ("uint64", 0, "uint64"),
        ("Int64", 0, "Int64"),
        ("Int64", 0.5, "Float64"),
        ("float64", 0, "float64"),
        ("Float64", 0, "Float64"),
    ],
)
def test_filling_keeps_values_and_integer_types(dtype, fill_value, expected_dtype):
    dates = pd.to_datetime(["2025-01-10", "2025-03-10"])
    records = pd.DataFrame({"item": "a", "date": dates, "y": pd.array([1, 2], dtype=dtype)})
    filled = build_panel(records, make_schema(), fill_value=fill_value)["y"]
    assert filled.tolist() == [1, fill_value, 2]
    assert filled.dtype == expected_dtype


def test_filling_keeps_integers_too_large_for_floats():
    dates = pd.to_datetime(["2025-01-10", "2025-03-10"])
    records = pd.DataFrame({"item": "a", "date": dates, "y": [2**53 + 1, 1]})
    assert build_panel(records, make_schema(), fill_value=0)["y"].tolist() == [2**53 + 1, 0, 1]


def test_float16_sum_can_exceed_the_range_of_the_input():
    records = pd.DataFrame(
        {"item": "a", "date": pd.Timestamp("2025-01-01"), "y": np.full(2, 40000, dtype="float16")}
    )
    assert build_panel(records, make_schema())["y"].tolist() == [80000]


@pytest.mark.parametrize("fill_value", [np.nan, np.inf])
def test_rejects_fill_value_that_is_not_finite(fill_value):
    with pytest.raises(InvalidInputError):
        build_panel(make_records(), make_schema(), fill_value=fill_value)


@pytest.mark.parametrize("freq", ["D", "W-MON", "MS"])
@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
def test_time_zone_is_kept_across_clock_changes(freq, unit):
    # Berlin changes its clocks on 2025-03-30 and 2025-10-26.
    records = make_records()
    records["date"] = records["date"].dt.as_unit(unit)
    local = records.assign(date=records["date"].dt.tz_localize("Europe/Berlin"))
    panel = build_panel(local, make_schema(freq), fill_value=0)
    assert str(panel["date"].dt.tz) == "Europe/Berlin"
    assert panel["date"].dt.unit == unit
    panel["date"] = panel["date"].dt.tz_localize(None)
    expected = build_panel(records, make_schema(freq), fill_value=0)
    pd.testing.assert_frame_equal(panel, expected)


def test_filling_dates_outside_nanosecond_range():
    dates = np.array(["2500-01-10", "2500-03-10"], dtype="datetime64[us]")
    records = pd.DataFrame({"item": "a", "date": dates, "y": [1, 2]})
    panel = build_panel(records, make_schema(), fill_value=0)
    assert panel["date"].dt.unit == "us"
    assert panel["y"].tolist() == [1, 0, 2]


def test_arrow_timestamps_and_nullable_integers():
    pytest.importorskip("pyarrow")
    records = pd.DataFrame(
        {"item": "a", "date": pd.to_datetime(["2025-01-10", "2025-03-10"]), "y": [2**53 + 1, 2]}
    ).convert_dtypes(dtype_backend="pyarrow")
    panel = build_panel(records, make_schema(), fill_value=0)
    assert panel["y"].tolist() == [2**53 + 1, 0, 2]
    assert panel["date"].dt.month.tolist() == [1, 2, 3]


def test_categorical_series_and_input_are_preserved():
    records = make_records().astype({"item": pd.CategoricalDtype(["a", "b", "unused"])})
    before = records.copy()
    panel = build_panel(records, make_schema(), fill_value=0)
    assert set(panel["item"]) == {"a", "b"}
    pd.testing.assert_frame_equal(records, before)


def test_filled_panel_runs_in_backtest():
    schema = make_schema()
    panel = build_panel(make_records(), schema, fill_value=0)
    result = run_backtest(panel, {"naive": naive(schema)}, schema, horizon=1, min_train=6)
    assert len(result) == 2 * 6


@pytest.mark.parametrize("freq", ["ME", "B", "2MS", "h", "NONSENSE"])
def test_rejects_frequencies_not_stamped_on_the_first_day(freq):
    with pytest.raises(InvalidInputError):
        build_panel(make_records(), make_schema(freq))


@pytest.mark.parametrize(
    "break_records",
    [
        lambda r: r.drop(columns="y"),
        lambda r: r.iloc[:0],
        lambda r: r.assign(date=r["date"].astype(str)),
        lambda r: r.assign(y=r["y"].astype(str)),
        lambda r: r.assign(y=r["y"].where(r.index > 0)),
        lambda r: r.assign(item=r["item"].where(r.index > 0)),
        lambda r: r.assign(y=np.inf),
        # 0/0 in a nullable column is NaN, not NA, in pandas 2.
        lambda r: r.assign(y=(r["y"] * 0).astype("Float64") / (r["y"] * 0).astype("Float64")),
        lambda r: r.assign(item=(r["y"] * 0).astype("Float64") / (r["y"] * 0).astype("Float64")),
    ],
)
def test_rejects_records_that_would_lose_volume(break_records):
    with pytest.raises(InvalidInputError):
        build_panel(break_records(make_records()), make_schema())


# --- site template


def test_template_is_an_empty_loader_with_a_valid_config():
    config = tomllib.loads((TEMPLATE / "config.toml").read_text(encoding="utf-8"))
    PanelSchema(**config["schema"])
    spec = importlib.util.spec_from_file_location("site_loader", TEMPLATE / "loader.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    for function in (loader.extract, loader.load):
        with pytest.raises(NotImplementedError):
            function(config)


def test_copied_template_runs_once_it_is_filled_in(tmp_path):
    site = tmp_path / "site"
    shutil.copytree(TEMPLATE, site)
    config = (site / "config.toml").read_text(encoding="utf-8")
    for role, column in {"time": '"date"', "target": '"y"', "series": '["item"]'}.items():
        todo = '["TODO"]' if role == "series" else '"TODO"'
        config = config.replace(f"{role} = {todo}", f"{role} = {column}")
    config = config.replace('key = ["TODO"]', 'key = ["document"]')
    config = config.replace('extracted = "TODO"', 'extracted = "records.csv"')
    config = config.replace("# fill_value = 0", "fill_value = 1")
    config = config.replace("# min_periods = 0", "min_periods = 1")
    config = config.replace("# inactive_periods = 0", "inactive_periods = 1")
    (site / "config.toml").write_text(config, encoding="utf-8")
    loader = (site / "loader.py").read_text(encoding="utf-8")
    loader = loader.replace(
        'raise NotImplementedError("Implement extract() by following LOADER_GUIDE.md")',
        "dates = ['2026-01-05', '2026-01-07']\n"
        "    records = pd.DataFrame({'document': [1, 2], 'date': dates, 'y': [1, 2]})\n"
        "    records['item'] = 'A'\n"
        "    records.to_csv(CONFIG.parent / config['paths']['extracted'], index=False)",
    )
    loader = loader.replace(
        'raise NotImplementedError("Implement load() by following LOADER_GUIDE.md")',
        "return pd.read_csv(CONFIG.parent / config['paths']['extracted'], parse_dates=['date'])",
    )
    (site / "loader.py").write_text(loader, encoding="utf-8")
    for script in ("loader.py", "check_loader.py"):
        result = subprocess.run([sys.executable, script], cwd=site, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    assert "panel rows       : 3" in result.stdout
    assert "loaded total     : 3" in result.stdout
    assert "panel total      : 4" in result.stdout
    quality = subprocess.run(
        [sys.executable, "check_quality.py"], cwd=site, capture_output=True, text=True
    )
    assert quality.returncode == 0, quality.stderr
    # The panel is checked before filling, so the day without records is reported.
    absent = next(line for line in quality.stdout.splitlines() if line.startswith("Q401"))
    assert "fail" in absent

    # Fill in the settings of the exploratory analysis, which are commented out.
    config = (site / "config.toml").read_text(encoding="utf-8")
    for name, value in {
        "season_length": "7", "max_lag": "2", "shift_window": "2", "month_end_days": "5",
    }.items():  # fmt: skip
        config = config.replace(f"# {name} = 0\n", f"{name} = {value}\n")
    config = config.replace("# shift_min_change = 0.0", "shift_min_change = 0.2")
    (site / "config.toml").write_text(config, encoding="utf-8")
    eda = subprocess.run([sys.executable, "run_eda.py"], cwd=site, capture_output=True, text=True)
    assert eda.returncode == 0, eda.stderr
    assert (site / "eda_output" / "eda_tables.xlsx").exists()
    assert "skipped       : decomposition" in eda.stdout

    # The checker must catch a duplicate introduced after extraction.
    settings = tomllib.loads(config)
    saved = site / settings["paths"]["extracted"]
    records = pd.read_csv(saved)
    key = settings["records"]["key"][0]
    records.loc[1, key] = records.loc[0, key]
    records.to_csv(saved, index=False)
    rejected = subprocess.run(
        [sys.executable, "check_loader.py"], cwd=site, capture_output=True, text=True
    )
    assert rejected.returncode != 0
    assert "is shared by 2 of 2 records" in rejected.stderr
    assert "Q103" in rejected.stdout
