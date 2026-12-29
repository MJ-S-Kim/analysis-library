import importlib.util
import tomllib
from dataclasses import replace
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
import pytest

from shipcast import InsufficientHistoryError, InvalidInputError, PanelSchema
from shipcast.eda import (
    EdaSettings,
    autocorrelation,
    classify_demand,
    compare_groups,
    component_strength,
    concentration,
    decompose,
    find_level_shifts,
    lagged_correlation,
    month_end_share,
    monthly_pattern,
    plan_error,
    profile_columns,
    run_eda,
    seasonal_strength_limit,
    total_by_period,
    write_report,
)
from shipcast.panel import build_panel

ROOT = Path(__file__).parents[1]
MONTHLY = PanelSchema(time="date", target="y", series=("item",), freq="MS")
DAILY = PanelSchema(time="date", target="y", series=("item",), freq="D")


def make_panel(values, freq="MS", start="2022-01-01", item="a"):
    dates = pd.date_range(start, periods=len(values), freq=freq)
    return pd.DataFrame({"item": item, "date": dates, "y": np.asarray(values, dtype=float)})


# --- profile


def test_profile_describes_every_kind():
    table = pd.DataFrame(
        {
            "number": pd.array([0, 2, None], dtype="Int64"),
            "text": ["a", "a", "b"],
            "when": pd.to_datetime(["2025-01-01", "2025-01-03", None]),
            "flag": [True, False, True],
            "empty": [None, None, None],
        }
    )
    profile = profile_columns(table).set_index("column")
    assert profile["kind"].tolist() == ["number", "category", "datetime", "boolean", "category"]
    assert profile.loc["number", ["median", "zero_share"]].tolist() == [1, 0.5]
    assert profile.loc["when", "max"].startswith("2025-01-03")
    assert profile.loc["empty", "missing_share"] == 1


# --- trend


def test_total_compares_with_the_season_before():
    result = total_by_period(make_panel([10, 0, 20, 5]), MONTHLY, season_length=2)
    np.testing.assert_allclose(result["change"], [np.nan, -1, np.nan, -0.75])
    np.testing.assert_allclose(result["season_change"], [np.nan, np.nan, 1, np.nan])


def test_period_absent_from_every_series_is_rejected():
    with pytest.raises(InvalidInputError, match="complete"):
        total_by_period(make_panel([1, 2, 3]).drop(index=1), MONTHLY)


def test_decomposition_adds_up_and_finds_real_seasonality():
    rng = np.random.default_rng(0)
    t = np.arange(48)
    panel = make_panel(100 + t + 20 * np.sin(2 * np.pi * t / 12) + rng.normal(0, 3, 48))
    parts = decompose(panel, MONTHLY, season_length=12)
    np.testing.assert_allclose(parts[["trend", "seasonal", "remainder"]].sum(axis=1), panel["y"])
    limit = seasonal_strength_limit(parts, season_length=12, n_shuffles=50)
    assert component_strength(parts)["seasonal"] > limit


def test_noise_rarely_exceeds_the_seasonal_limit():
    rng = np.random.default_rng(0)
    strengths, exceeded = [], 0
    for _ in range(40):
        parts = decompose(make_panel(rng.normal(100, 10, 36)), MONTHLY, season_length=12)
        strength = component_strength(parts)["seasonal"]
        strengths.append(strength)
        exceeded += strength > seasonal_strength_limit(parts, season_length=12, n_shuffles=50)
    # Without the limit, noise would look clearly seasonal.
    assert np.median(strengths) > 0.3
    assert exceeded <= 6


def test_remainder_is_not_zero_with_three_seasons_and_surges():
    rng = np.random.default_rng(0)
    values = rng.normal(100, 10, 156)
    values[::4] *= 3
    parts = decompose(make_panel(values), MONTHLY, season_length=52)
    assert (parts["remainder"].abs() > 1e-6).mean() > 0.9


def test_autocorrelation_matches_the_definition():
    values = np.array([1.0, 3, 2, 5, 4, 6, 5, 8])
    centered = values - values.mean()
    expected = [(centered[lag:] * centered[:-lag]).sum() / (centered**2).sum() for lag in (1, 2)]
    result = autocorrelation(make_panel(values), MONTHLY, max_lag=2)
    np.testing.assert_allclose(result["correlation"], expected)


def test_level_shifts_are_located_and_single_surges_ignored():
    rng = np.random.default_rng(1)
    values = np.r_[rng.normal(100, 5, 20), rng.normal(150, 5, 20), rng.normal(90, 5, 20)]
    values[10] *= 5
    panel = make_panel(values)
    shifts = find_level_shifts(panel, MONTHLY, window=8, min_change=0.2)
    assert shifts["date"].tolist() == panel.loc[[20, 40], "date"].tolist()
    assert np.sign(shifts["change"]).tolist() == [1, -1]


def test_too_little_history_is_reported():
    panel = make_panel([1, 2, 3])
    with pytest.raises(InsufficientHistoryError):
        decompose(panel, MONTHLY, season_length=2)
    with pytest.raises(InsufficientHistoryError):
        find_level_shifts(panel, MONTHLY, window=2, min_change=0.1)
    with pytest.raises(InsufficientHistoryError):
        autocorrelation(panel, MONTHLY, max_lag=3)


# --- month end


def test_even_shipping_gives_the_even_share():
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    records = pd.DataFrame({"item": "a", "date": days, "y": 1})
    pattern = monthly_pattern(records, DAILY)
    shares = month_end_share(pattern, last_days=5)
    np.testing.assert_allclose(shares["share"], shares["even_share"])
    assert shares.loc[shares["is_quarter_end"], "month"].dt.month.tolist() == [3, 6]
    np.testing.assert_allclose(pattern.groupby("month")["share"].sum(), 1)


def test_days_off_move_to_a_business_day():
    # 2025-02-01 is a Saturday before the first business day; 2025-02-28 is made a holiday.
    records = pd.DataFrame(
        {"item": "a", "date": pd.to_datetime(["2025-02-01 00:00", "2025-02-28 09:00"]), "y": [1, 3]}
    )
    pattern = monthly_pattern(records, DAILY, holidays=["2025-02-28"])
    assert len(pattern) == 19
    assert pattern.set_index("days_left").loc[[18, 0], "share"].tolist() == [0.25, 0.75]


def test_month_end_works_with_time_zones_and_groups():
    records = pd.DataFrame(
        {
            "item": ["a", "b"],
            "date": pd.to_datetime(["2025-01-31 23:00"] * 2).tz_localize("Asia/Seoul"),
            "y": 1,
        }
    )
    pattern = monthly_pattern(records, DAILY, by=["item"])
    assert month_end_share(pattern, last_days=1)["share"].tolist() == [1, 1]


# --- series


def test_demand_types_cover_all_cases():
    months = 12
    series = {
        "smooth": [10, 11] * 6,
        "erratic": [1, 50] * 6,
        "intermittent": [10, 0, 0] * 4,
        "lumpy": [1, 0, 0, 90, 0, 0] * 2,
        "new": [0] * 8 + [10, 11, 10, 11],
        "single": [0] * 11 + [5],
        "none": [0] * months,
    }
    panel = pd.concat([make_panel(v, item=name) for name, v in series.items()])
    types = classify_demand(panel, MONTHLY).set_index("item")["type"]
    assert types.to_dict() == {
        "smooth": "smooth",
        "erratic": "erratic",
        "intermittent": "intermittent",
        "lumpy": "lumpy",
        "new": "smooth",
        "single": "too_few",
        "none": "no_demand",
    }


def test_demand_on_every_working_day_is_frequent():
    days = pd.bdate_range("2025-01-06", "2025-03-28")
    records = pd.DataFrame({"item": "a", "date": days, "y": 10})
    panel = build_panel(records, DAILY, fill_value=0)
    assert classify_demand(panel, DAILY)["type"].tolist() == ["intermittent"]
    by_working_day = classify_demand(panel, DAILY, weekmask="1111100")
    assert by_working_day[["type", "adi"]].values.tolist() == [["smooth", 1.0]]
    with pytest.raises(InvalidInputError, match="daily"):
        classify_demand(make_panel([1, 2]), MONTHLY, weekmask="1111100")


def test_classification_needs_zero_rows():
    panel = pd.concat([make_panel([1, 2, 3]), make_panel([1, 2], item="b")])
    with pytest.raises(InvalidInputError, match="fill_value=0"):
        classify_demand(panel, MONTHLY)


def test_groups_and_concentration():
    schema = PanelSchema(time="date", target="y", series=("site", "item"), freq="MS")
    panel = pd.concat(
        [
            make_panel([10, 10], item="a").assign(site="X"),
            make_panel([0, 20], item="b").assign(site="X"),
            make_panel([10], item="a").assign(site="Y"),
        ]
    )
    groups = compare_groups(panel, schema, by=["site"]).set_index("site")
    assert groups["volume"].to_dict() == {"X": 40, "Y": 10}
    assert groups["zero_share"].to_dict() == {"X": 0, "Y": 0.5}
    assert concentration(panel, schema, by="item")["share"].tolist() == [0.6, 0.4]
    with pytest.raises(InvalidInputError):
        concentration(panel, schema, by=["date"])


# --- relation


def test_leading_driver_is_found_at_its_lag():
    rng = np.random.default_rng(0)
    driver = rng.normal(100, 10, 40)
    panel = make_panel(np.r_[driver[:3], driver[:-3]]).assign(driver=driver)
    result = lagged_correlation(panel, MONTHLY, driver="driver", max_lag=5)
    assert result.loc[result["correlation"].idxmax(), "lag"] == 3


def test_common_trend_does_not_imply_correlation():
    rng = np.random.default_rng(0)
    trend = np.arange(60.0) * 5
    panel = make_panel(trend + rng.normal(0, 5, 60)).assign(driver=trend + rng.normal(0, 5, 60))
    levels = lagged_correlation(panel, MONTHLY, driver="driver", max_lag=3, difference=False)
    changes = lagged_correlation(panel, MONTHLY, driver="driver", max_lag=3)
    assert levels["correlation"].min() > 0.9
    assert changes["correlation"].abs().max() < 0.5


def test_plan_error_separates_volume_from_timing():
    panel = make_panel([10, 0, 0, 30], freq="D")
    shifted = plan_error(panel.assign(plan=[0, 10, 30, 0]), DAILY, plan="plan").iloc[0]
    assert shifted[["volume_error", "timing_error"]].tolist() == [0, 2]
    scaled = plan_error(panel.assign(plan=panel["y"] * 1.5), DAILY, plan="plan").iloc[0]
    assert scaled[["volume_error", "timing_error", "bias"]].tolist() == [0.5, 0, 0.5]


def test_plan_error_by_month_counts_rows_without_a_plan():
    panel = make_panel([10] * 4, freq="D", start="2025-01-30")
    result = plan_error(panel.assign(plan=[10, None, 5, 5]), DAILY, plan="plan", by="month")
    assert result["month"].dt.month.tolist() == [1, 2]
    assert result["wape"].tolist() == [0, 0.5]
    assert result["n_without_plan"].tolist() == [1, 0]


# --- runner and report

SETTINGS = EdaSettings(
    season_length=12, max_lag=3, shift_window=6, shift_min_change=0.3, month_end_days=5
)


def test_analyses_that_cannot_run_are_explained():
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    result = run_eda(pd.DataFrame({"item": "a", "date": days, "y": 1}), MONTHLY, SETTINGS)
    assert {"profile", "trend", "monthly_pattern", "month_end"} <= set(result.tables)
    assert "24 periods" in result.skipped["decomposition"]
    assert "fill_value" in result.skipped["demand_types"]
    assert result.skipped["plan_error"] == "no plan given"
    labels = tomllib.loads((ROOT / "src/shipcast/eda/labels.toml").read_text(encoding="utf-8"))
    assert set(result.tables) | set(result.skipped) == set(labels["analysis"])


def test_months_that_are_cut_off_are_left_out():
    days = pd.bdate_range("2025-01-15", "2025-04-10")
    result = run_eda(pd.DataFrame({"item": "a", "date": days, "y": 1}), MONTHLY, SETTINGS)
    assert result.tables["month_end"]["month"].dt.month.tolist() == [2, 3]


def test_report_marks_long_tables_and_keeps_zoned_times(tmp_path):
    days = pd.bdate_range("2025-01-01", "2025-06-30", tz="Asia/Seoul")
    records = pd.DataFrame({"item": "a", "date": days, "y": 1})
    result = run_eda(records, MONTHLY, SETTINGS)
    paths = write_report(result, tmp_path, max_rows=4)
    assert all(path.exists() for path in paths)
    sheets = pd.read_excel(paths[0], sheet_name=None)
    assert sheets["trend"]["date"].iloc[0] == pd.Timestamp("2025-01-01")
    assert len(sheets["trend"]) == 4
    assert "전체 6행" in paths[1].read_text(encoding="utf-8")
    assert "synthetic" not in paths[0].name


def test_plans_without_an_actual_are_reported():
    # Item b stops shipping in July, but its plan goes on.
    days = pd.bdate_range("2025-01-01", "2025-12-31")
    records = pd.concat(
        [
            pd.DataFrame({"item": "a", "date": days, "y": 1}),
            pd.DataFrame({"item": "b", "date": days[days < "2025-07-01"], "y": 1}),
        ]
    )
    months = pd.date_range("2025-01-01", "2026-03-01", freq="MS")  # Partly in the future.
    plans = pd.concat([pd.DataFrame({"item": i, "date": months, "plan": 20}) for i in "ab"])
    gaps = run_eda(records, MONTHLY, SETTINGS, companions=plans, plan="plan").facts["plan_error"]
    assert (gaps["n_plans_left_out"], gaps["share_left_out"]) == (6, 0.25)
    filled = replace(SETTINGS, fill_value=0)
    full = run_eda(records, MONTHLY, filled, companions=plans, plan="plan").facts["plan_error"]
    assert (full["n_plans_left_out"], full["share_left_out"]) == (0, 0)
    assert full["bias"] > gaps["bias"] + 0.2


def test_problems_in_one_analysis_do_not_stop_the_run():
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    records = pd.DataFrame({"type": 1, "date": days, "y": 0})
    schema = replace(MONTHLY, series=("type",))
    plans = pd.DataFrame({"type": ["1"], "date": [pd.Timestamp("2025-01-01")], "plan": [1]})
    settings = replace(SETTINGS, fill_value=0)
    result = run_eda(records, schema, settings, companions=plans, plan="plan")
    assert monthly_pattern(records, schema).empty
    assert "positive total" in result.skipped["month_end"]
    assert "clash" in result.skipped["demand_types"]
    assert "cannot be joined" in result.skipped["plan_error"]
    assert "trend" in result.tables


@pytest.mark.parametrize("name", ["month", "value"])
def test_group_names_that_clash_with_results_are_rejected(name):
    records = pd.DataFrame({name: "a", "date": [pd.Timestamp("2025-01-31")], "y": [1]})
    with pytest.raises(InvalidInputError, match="clash"):
        monthly_pattern(records, replace(DAILY, series=(name,)), by=[name])


def test_workbook_keeps_codes_as_text(tmp_path):
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    codes = ["=1+1", "a\x02b"]
    records = pd.concat([pd.DataFrame({"item": c, "date": days, "y": 1}) for c in codes])
    settings = replace(SETTINGS, rank_by=("item",))
    paths = write_report(run_eda(records, MONTHLY, settings), tmp_path)
    cells = openpyxl.load_workbook(paths[0])["concentration"]["B"]
    assert [(cell.value, cell.data_type) for cell in cells[1:]] == [
        ("=1+1", "s"),
        ("a\ufffdb", "s"),
    ]


def load_example():
    path = ROOT / "examples" / "eda_synthetic.py"
    spec = importlib.util.spec_from_file_location("eda_synthetic", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_example_finds_the_planted_patterns(tmp_path):
    example = load_example()
    cfg = tomllib.loads(example.CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**cfg["schema"], "series": tuple(cfg["schema"]["series"])})
    planted, settings = cfg["synthetic"], EdaSettings(**cfg["eda"])
    records = example.make_records(planted, schema)
    companions = example.make_companions(records, schema, planted)
    result = run_eda(records, schema, settings, companions=companions, **cfg["companions"])

    assert not result.skipped
    (shift,) = result.tables["level_shifts"][schema.time]
    checked = result.facts["level_shifts"]
    assert checked["first_checked"] <= shift <= checked["last_checked"]
    assert abs(shift - pd.Timestamp(planted["level_shift_on"])) <= pd.Timedelta(weeks=4)
    assert result.facts["group_month_end"]["highest_group"] == "X"
    assert result.facts["group_month_end"]["lowest_group"] == "Z"
    lead = planted["production_lead_weeks"]
    assert result.facts["drivers"]["strongest"].startswith(f"produced {lead} ")

    paths = write_report(result, tmp_path, synthetic=True)
    assert all("synthetic" in path.name for path in paths)
    summary = paths[1].read_text(encoding="utf-8")
    for image in paths[2:]:
        assert f"charts/{image.name}" in summary
    assert "{" not in summary
