import importlib.util
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from shipcast import InvalidInputError, PanelSchema
from shipcast.backtest import naive, run_backtest
from shipcast.panel import build_panel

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


@pytest.mark.parametrize("fill_value", [np.nan, np.inf])
def test_rejects_fill_value_that_is_not_finite(fill_value):
    with pytest.raises(InvalidInputError):
        build_panel(make_records(), make_schema(), fill_value=fill_value)


@pytest.mark.parametrize("freq", ["D", "W-MON", "MS"])
def test_time_zone_is_kept_across_clock_changes(freq):
    # Berlin changes its clocks on 2025-03-30 and 2025-10-26.
    records = make_records()
    local = records.assign(date=records["date"].dt.tz_localize("Europe/Berlin"))
    panel = build_panel(local, make_schema(freq), fill_value=0)
    assert str(panel["date"].dt.tz) == "Europe/Berlin"
    panel["date"] = panel["date"].dt.tz_localize(None)
    expected = build_panel(records, make_schema(freq), fill_value=0)
    pd.testing.assert_frame_equal(panel, expected)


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


@pytest.mark.parametrize("freq", ["ME", "B", "2MS", "h", "nonsense"])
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
    config = config.replace("# fill_value = 0", "fill_value = 0")
    (site / "config.toml").write_text(config, encoding="utf-8")
    (site / "loader.py").write_text(
        "import pandas as pd\n\n\ndef load(config):\n"
        "    dates = pd.to_datetime(['2026-01-05', '2026-01-07'])\n"
        "    return pd.DataFrame({'item': 'A', 'date': dates, 'y': [1, 2]})\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "check_loader.py"], cwd=site, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "panel rows       : 3" in result.stdout
