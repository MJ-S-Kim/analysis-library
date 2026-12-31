import importlib.util
import tomllib
from dataclasses import replace
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
import pytest

from analysis_library import InsufficientHistoryError, InvalidInputError, PanelSchema
from analysis_library.eda import (
    EdaSettings,
    autocorrelation,
    classify_demand,
    compare_demand_levels,
    compare_groups,
    component_strength,
    concentration,
    decompose,
    find_level_shifts,
    lagged_correlation,
    month_end_share,
    monthly_pattern,
    plan_error,
    plots,
    profile_columns,
    run_eda,
    seasonal_strength_limit,
    segment_demand,
    total_by_period,
    write_report,
)
from analysis_library.panel import build_panel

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


def test_level_shift_needs_a_better_fit_and_allows_a_zero_baseline():
    # Both windows admit 10 as a median, despite different midpoint medians.
    spike = make_panel([10, 10, 10, 100])
    assert find_level_shifts(spike, MONTHLY, window=2, min_change=0.1).empty
    step = make_panel([0, 0, -10, -10])
    shift = find_level_shifts(step, MONTHLY, window=2, min_change=0.1)
    assert shift["change"].tolist() == [-np.inf]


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


def test_demand_on_a_day_off_still_counts():
    # Friday, Saturday with demand, Sunday, Monday as a holiday, Tuesday.
    panel = make_panel([5, 50, 0, 0, 10], freq="D", start="2025-01-03")
    result = classify_demand(panel, DAILY, weekmask="1111100", holidays=["2025-01-06"])
    assert result.loc[0, ["n_periods", "n_active", "volume", "adi"]].tolist() == [3, 3, 65, 1]


def test_classification_needs_zero_rows():
    panel = pd.concat([make_panel([1, 2, 3]), make_panel([1, 2], item="b")])
    with pytest.raises(InvalidInputError, match="fill_value=0"):
        classify_demand(panel, MONTHLY)


def test_segments_combine_frequency_and_volume():
    series = {
        "big": [50, 60] * 6,
        "rare_big": [0, 0, 0, 100] * 3,
        "steady": [2, 3] * 6,
        "rare": [5, 0, 0, 0] * 3,
        "once": [0] * 5 + [10] + [0] * 6,
        "none": [0] * 12,
    }
    panel = pd.concat([make_panel(v, item=name) for name, v in series.items()])
    # Volumes are 660, 300, 30, 15, 10 and 0, so the first two hold 95% of 1015.
    segments = segment_demand(classify_demand(panel, MONTHLY), volume_cut=0.8).set_index("item")
    assert segments["segment"].to_dict() == {
        "big": "frequent_large",
        "rare_big": "infrequent_large",
        "steady": "frequent_small",
        "rare": "infrequent_small",
        "once": "too_few",
        "none": "no_demand",
    }
    assert segments["large"].tolist() == [True, True, False, False, False, False]
    assert segments.loc["rare_big", "active_share"] == pytest.approx(3 / 9)


@pytest.mark.parametrize("name", ["segment", "large", "active_share"])
def test_segments_reject_identifier_collisions(name):
    classes = classify_demand(make_panel([2, 3]), MONTHLY).rename(columns={"item": name})
    with pytest.raises(InvalidInputError, match=name):
        segment_demand(classes)


def test_large_includes_every_tie_at_the_boundary():
    classes = pd.DataFrame({"volume": [1, 2, 5, 2], "adi": 1.0, "type": "smooth"})
    assert segment_demand(classes)["large"].tolist() == [True, True, True, False]


def test_large_segment_matches_the_concentration_ranking_without_ties():
    rng = np.random.default_rng(0)
    panel = pd.concat([make_panel(rng.integers(1, 100, 6) * n, item=n) for n in range(1, 30)])
    ranking = concentration(panel, MONTHLY, by=["item"])
    expected = int((ranking["cumulative_share"] < 0.8).sum()) + 1
    assert segment_demand(classify_demand(panel, MONTHLY))["large"].sum() == expected


def test_large_series_stop_exactly_at_the_cut_and_never_include_returns():
    classes = pd.DataFrame({"volume": [0.1, 0.7, 0.2], "adi": 1.0, "type": "smooth"})
    assert segment_demand(classes, volume_cut=0.9)["large"].tolist() == [True, True, False]
    classes["volume"] = [10, -4, 1]
    assert segment_demand(classes, volume_cut=1)["large"].tolist() == [True, False, False]


@pytest.mark.parametrize("cut", [0, 1.1, np.nan])
def test_segments_reject_invalid_input(cut):
    classes = pd.DataFrame({"volume": [1], "adi": 1.0, "type": "smooth"})
    with pytest.raises(InvalidInputError, match="volume_cut"):
        segment_demand(classes, volume_cut=cut)
    with pytest.raises(InvalidInputError, match="positive"):
        segment_demand(classes.assign(volume=0))


def test_aggregation_levels_match_a_separate_classification():
    schema = replace(DAILY, series=("site", "item"))
    days = pd.bdate_range("2025-01-06", periods=40)
    # Each item ships every fourth working day, and the four take turns.
    records = pd.DataFrame(
        {"site": "X", "item": list("abcd") * 10, "group": list("ppqq") * 10, "date": days, "y": 5}
    )
    table = compare_demand_levels(
        records,
        schema,
        levels=[["site", "item"], "group", []],
        freqs=["D", "W-MON"],
        weekmask="1111100",
    )
    assert table["level"].unique().tolist() == ["site / item", "group", "(total)"]
    assert table["n_series"].tolist() == [4, 4, 2, 2, 1, 1]
    share = table.set_index(["level", "freq"])["frequent_volume_share"]
    assert share["site / item"].tolist() == [0, 1]
    assert share["group"].tolist() == [0, 1]
    assert share["(total)"].tolist() == [1, 1]


def test_aggregation_levels_reject_empty_choices_and_keep_undefined_shares():
    records = make_panel([1, -1, 0])
    with pytest.raises(InvalidInputError, match="empty"):
        compare_demand_levels(records, MONTHLY, levels=[], freqs=["MS"])
    table = compare_demand_levels(records, MONTHLY, levels=[["item"]], freqs=["MS"])
    assert table["frequent_series_share"].tolist() == [0]
    assert table["frequent_volume_share"].isna().all()
    axes = plots.plot_demand_levels(table).axes[0]
    assert axes.get_xlim() == (0, 1)
    assert axes.texts[0].get_text() == "N/A"


def test_single_positive_period_counts_only_in_denominators_even_for_the_total():
    records = make_panel([10, 10], freq="D")
    levels = compare_demand_levels(records, DAILY, levels=[[]], freqs=["D", "MS"])
    assert levels["frequent_series_share"].tolist() == [1, 0]
    assert levels["frequent_volume_share"].tolist() == [1, 0]
    monthly = build_panel(records, MONTHLY, fill_value=0)
    assert segment_demand(classify_demand(monthly, MONTHLY))["segment"].tolist() == ["too_few"]


def test_frequent_series_can_have_negative_net_volume_and_adi_cut_is_strict():
    records = pd.concat([make_panel([1, 1, 1, 1, -6]), make_panel([4, 0, 0, 0, 0], item="b")])
    levels = compare_demand_levels(records, MONTHLY, levels=[["item"]], freqs=["MS"])
    assert levels.loc[0, "frequent_volume_share"] == -1
    assert plots.plot_demand_levels(levels).axes[0].get_xlim()[0] <= -1
    at_cut = compare_demand_levels(records, MONTHLY, levels=[["item"]], freqs=["MS"], adi_cut=1.25)
    assert at_cut.loc[0, "frequent_volume_share"] == 0


def test_returns_count_in_net_volume_but_not_as_demand():
    records = pd.concat([make_panel([0, 10]), make_panel([-4, 0], item="b")])
    segments = segment_demand(classify_demand(records, MONTHLY))
    assert segments["segment"].tolist() == ["too_few", "no_demand"]
    assert segments["large"].tolist() == [True, False]
    assert segments.loc[0, "active_share"] == 1
    assert pd.isna(segments.loc[1, "active_share"])
    figure = plots.plot_demand_segments(segments)
    assert "1 with nonpositive net volume omitted" in figure.get_suptitle()
    assert figure.axes[0].lines[0].get_ydata()[0] == 10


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


def test_lag_pairs_and_limits_after_differencing():
    panel = make_panel([4, 2, 5, 1, 6, 0]).assign(driver=[2, 5, 1, 6, 0, 10])
    table = lagged_correlation(panel, MONTHLY, driver="driver", max_lag=2)
    assert table["n_pairs"].tolist() == [3, 4, 5, 4, 3]
    np.testing.assert_allclose(table["limit"], 1.96 / np.sqrt(table["n_pairs"]))
    assert table.set_index("lag").loc[1, "correlation"] == pytest.approx(1)
    reverse = lagged_correlation(panel, replace(MONTHLY, target="driver"), driver="y", max_lag=2)
    np.testing.assert_allclose(reverse["correlation"], table["correlation"][::-1])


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


def test_plan_error_never_offsets_different_series_or_months():
    a = make_panel([10, -10], freq="D", start="2025-01-31").assign(plan=0)
    b = a.assign(item="b", y=-a["y"])
    row = plan_error(pd.concat([a, b]), DAILY, plan="plan").iloc[0]
    assert row[["wape", "volume_error", "timing_error", "bias"]].tolist() == [1, 1, 0, 0]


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


def test_legacy_positional_settings_keep_the_calendar_and_fill_value():
    settings = EdaSettings(12, 3, 6, 0.3, 5, (), (), ("D",), ("2025-01-01",), "1111110", 0)
    assert settings == replace(
        SETTINGS, demand_freqs=("D",), holidays=("2025-01-01",), weekmask="1111110", fill_value=0
    )


@pytest.mark.parametrize("choices", [{"demand_levels": [["date"]]}, {"rank_by": ["date"]}])
def test_time_column_in_demand_levels_skips_only_affected_analyses(choices):
    settings = replace(SETTINGS, demand_freqs=("MS",), fill_value=0, **choices)
    result = run_eda(make_panel([2, 3]), MONTHLY, settings)
    assert "time column" in result.skipped["demand_levels"]
    if "rank_by" in choices:
        assert "time column" in result.skipped["demand_segments"]
    assert "demand_types" in result.tables


def test_analyses_that_cannot_run_are_explained():
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    result = run_eda(pd.DataFrame({"item": "a", "date": days, "y": 1}), MONTHLY, SETTINGS)
    assert {"profile", "trend", "monthly_pattern", "month_end"} <= set(result.tables)
    assert "24 periods" in result.skipped["decomposition"]
    assert "fill_value" in result.skipped["demand_types"]
    assert result.skipped["plan_error"] == "no plan given"
    labels = tomllib.loads(
        (ROOT / "src/analysis_library/eda/labels.toml").read_text(encoding="utf-8")
    )
    assert set(result.tables) | set(result.skipped) == set(labels["analysis"])


def test_months_that_are_cut_off_are_left_out():
    days = pd.bdate_range("2025-01-15", "2025-04-10")
    result = run_eda(pd.DataFrame({"item": "a", "date": days, "y": 1}), MONTHLY, SETTINGS)
    assert result.tables["month_end"]["month"].dt.month.tolist() == [2, 3]


def test_coverage_uses_local_record_dates_before_netting_or_filtering():
    dates = pd.to_datetime(["2025-01-15", "2025-02-10", "2025-03-17"]).tz_localize("Asia/Seoul")
    records = pd.DataFrame({"item": "a", "date": dates, "y": [-1, 1, 0]})
    result = run_eda(records, MONTHLY, SETTINGS)
    assert result.tables["month_end"]["month"].dt.month.tolist() == [2]
    # An early Saturday belongs to February, even though it is January in UTC.
    records["date"] = pd.to_datetime(["2025-02-01", "2025-02-03", "2025-02-27"]).tz_localize(
        "Asia/Seoul"
    )
    records["y"] = [3, 0, 1]
    settings = replace(SETTINGS, holidays=("2025-02-28",), month_end_days=1)
    result = run_eda(records, MONTHLY, settings)
    assert result.tables["month_end"]["share"].tolist() == [0.25]
    assert result.tables["monthly_pattern"]["median_share"].iloc[0] == 0.75


def test_daily_alias_uses_the_calendar_and_missing_days_need_zero_fill():
    dates = pd.bdate_range("2025-01-06", periods=30)
    records = pd.DataFrame({"date": dates, "item": "a", "y": 1})
    settings = replace(SETTINGS, fill_value=0, demand_freqs=("1D", "1D"))
    schema = replace(DAILY, freq="1D")
    result = run_eda(records, schema, settings)
    assert result.tables["demand_classes"]["adi"].tolist() == [1]
    assert result.tables["demand_types"]["type"].tolist() == ["smooth"]
    imputed = run_eda(records, schema, replace(settings, fill_value=1))
    assert {"demand_classes", "demand_types"} <= imputed.skipped.keys()


def test_segments_are_made_per_ranked_group_and_levels_can_be_chosen():
    # Two sites take turns, so the customer ships every month but no single series does.
    schema = replace(MONTHLY, series=("site", "item"))
    records = make_panel([10] * 12).assign(site=["X", "Y"] * 6)
    settings = replace(SETTINGS, rank_by=("item",), fill_value=0, demand_freqs=("MS",))
    result = run_eda(records, schema, settings)
    assert result.tables["demand_segments"]["segment"].tolist() == ["frequent_large"]
    assert result.facts["demand_segments"]["n_frequent_large"] == 1
    levels = result.tables["demand_levels"]
    assert levels["level"].tolist() == ["site / item", "item", "(total)"]
    assert levels["frequent_volume_share"].tolist() == [0, 1, 1]
    # The total stays last when a setting is left out.
    unranked = run_eda(records, schema, replace(settings, rank_by=(), group_by=("site",)))
    assert unranked.tables["demand_levels"]["level"].tolist() == ["site / item", "site", "(total)"]
    chosen = run_eda(records, schema, replace(settings, demand_levels=[["site"]]))
    assert chosen.tables["demand_levels"]["level"].tolist() == ["site"]
    unfilled = run_eda(records, schema, replace(settings, fill_value=None))
    assert {"demand_segments", "demand_levels"} <= unfilled.skipped.keys()


def test_negative_shares_are_visible_and_group_codes_stay_exact():
    code = 12345678901234567
    records = pd.concat([make_panel([2, 2], item=code), make_panel([-1, -1], item=2)])
    settings = replace(
        SETTINGS, group_by=("item",), rank_by=("item",), fill_value=0, demand_freqs=("MS",)
    )
    result = run_eda(records, MONTHLY, settings)
    assert result.facts["groups"]["largest_group"] == str(code)
    ranking = result.tables["concentration"]
    assert ranking["share"].tolist() == [2, -1]
    assert plots.plot_concentration(ranking).axes[0].get_ylim()[1] >= 2
    levels = result.tables["demand_levels"]
    assert levels["frequent_volume_share"].tolist() == [2, 1]
    assert plots.plot_demand_levels(levels).axes[0].get_xlim()[1] >= 2
    left, right = plots.plot_demand_types(result.tables["demand_types"]).axes[0].get_xlim()
    assert left <= -1 and right >= 2


def test_month_coverage_uses_custom_workdays_at_both_ends():
    # January 2025 starts on Wednesday. Only Wednesdays work, except the first and last.
    settings = replace(SETTINGS, weekmask="0010000", holidays=("2025-01-01", "2025-01-29"))
    records = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-08", "2025-01-22"]).tz_localize("Asia/Seoul"),
            "item": "a",
            "y": [1, 3],
        }
    )
    result = run_eda(records, MONTHLY, settings)
    assert result.tables["monthly_pattern"]["median_share"].tolist() == [0.25, 0, 0.75]
    for index in records.index:
        partial = run_eda(records.drop(index), MONTHLY, settings)
        assert "no complete month" in partial.skipped["month_end"]


def test_constant_totals_do_not_imply_seasonality():
    result = run_eda(make_panel([2] * 24), MONTHLY, SETTINGS)
    assert "does not vary" in result.skipped["decomposition"]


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


@pytest.mark.parametrize("backend", ["numpy_nullable", "pyarrow"])
def test_plan_coverage_counts_both_directions_and_excludes_future_plans(backend):
    if backend == "pyarrow":
        pytest.importorskip("pyarrow")
    records = make_panel([0, 10, 20])
    records["date"] = records["date"].dt.tz_localize("Asia/Seoul")
    records.index.name = "date"
    plans = records[["date", "item"]].assign(plan=[2, 5, None])
    other = plans.assign(item="b", plan=[-5, None, 0])
    future = plans.iloc[:1].assign(date=plans["date"].max() + pd.offsets.MonthBegin(), plan=100)
    result = run_eda(
        records.convert_dtypes(dtype_backend=backend),
        MONTHLY,
        SETTINGS,
        companions=pd.concat([plans, other, future]).convert_dtypes(dtype_backend=backend),
        plan="plan",
    )
    facts = result.facts["plan_error"]
    assert (facts["n_compared"], facts["n_without_plan"], facts["n_plans_left_out"]) == (2, 1, 2)
    assert facts["share_left_out"] == pytest.approx(5 / 12)
    assert facts["wape"] == pytest.approx(0.7)
    monthly = result.facts["plan_error_by_month"]
    assert monthly["n_defined"] == 1
    assert monthly["worst_month"].month == 2


def test_zero_denominators_and_no_plan_overlap():
    records = make_panel([0, 0])
    plans = records[["date", "item"]].assign(plan=0)
    other = plans.assign(item="b")
    result = run_eda(records, MONTHLY, SETTINGS, companions=pd.concat([plans, other]), plan="plan")
    assert np.isnan(result.facts["plan_error"]["share_left_out"])
    assert pd.isna(result.facts["plan_error_by_month"]["worst_month"])
    skipped = run_eda(records, MONTHLY, SETTINGS, companions=other, plan="plan").skipped
    assert "2 plans without a panel row" in skipped["plan_error"]


@pytest.mark.parametrize(
    "name, analysis",
    [
        ("month", "plan_error_by_month"),
        ("is_quarter_end", "group_month_end"),
    ],
)
def test_grouping_clashes_skip_only_affected_tables(name, analysis):
    records = make_panel([1] * 31, freq="D", start="2025-01-01").rename(columns={"item": name})
    schema = replace(DAILY, series=(name,))
    settings = replace(SETTINGS, group_by=(name,))
    result = run_eda(records, schema, settings, companions=records.assign(plan=0), plan="plan")
    assert "clash" in result.skipped[analysis]
    assert {"plan_error", "month_end"} <= result.tables.keys()


def test_infinite_driver_and_invalid_calendar_do_not_stop_the_run():
    records = make_panel([1, 3, 2, 6, 4, 1, 2])
    settings = replace(SETTINGS, weekmask="0000000")
    result = run_eda(records, MONTHLY, settings, companions=records.assign(x=np.inf), drivers=["x"])
    assert "infinite" in result.skipped["drivers"]
    assert "weekmask" in result.skipped["month_end"]
    assert "trend" in result.tables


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
    assert "clash" in result.skipped["demand_levels"]
    assert "cannot be joined" in result.skipped["plan_error"]
    assert "trend" in result.tables


@pytest.mark.parametrize("name", ["month", "value"])
def test_group_names_that_clash_with_results_are_rejected(name):
    records = pd.DataFrame({name: "a", "date": [pd.Timestamp("2025-01-31")], "y": [1]})
    with pytest.raises(InvalidInputError, match="clash"):
        monthly_pattern(records, replace(DAILY, series=(name,)), by=[name])


def test_workbook_keeps_codes_as_text(tmp_path):
    days = pd.bdate_range("2025-01-01", "2025-06-30")
    codes = ["=1+1", "a\x02b", "#N/A"]
    records = pd.concat([pd.DataFrame({"item": c, "date": days, "y": 1}) for c in codes])
    settings = replace(SETTINGS, rank_by=("item",))
    paths = write_report(run_eda(records, MONTHLY, settings), tmp_path)
    cells = openpyxl.load_workbook(paths[0])["concentration"]["B"]
    assert [(cell.value, cell.data_type) for cell in cells[1:]] == [
        ("#N/A", "s"),
        ("=1+1", "s"),
        ("a\ufffdb", "s"),
    ]


def test_workbook_preserves_key_types_and_cleans_headers(tmp_path):
    key = "=key\x03"
    schema = replace(MONTHLY, series=(key, "local", "flag"))
    records = make_panel([1, 2]).rename(columns={"item": key})
    records[key] = 12345678901234567
    records["local"] = records["date"].dt.tz_localize("Asia/Seoul").astype("category")
    records["flag"] = True
    settings = replace(SETTINGS, rank_by=schema.series)
    paths = write_report(run_eda(records, schema, settings), tmp_path)
    book = openpyxl.load_workbook(paths[0])
    sheet = book["concentration"]
    assert (sheet["B1"].value, sheet["B1"].data_type) == ("=key\ufffd", "s")
    assert sheet["B2"].value == "12345678901234567"
    assert sheet["C2"].value == records["date"].iloc[1]
    assert sheet["D2"].data_type == "b"
    assert sheet["E2"].data_type == "n"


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
    records = example.make_records(planted, schema, settings)
    assert not records[schema.time].isin(pd.to_datetime(settings.holidays)).any()
    companions = example.make_companions(records, schema, cfg)
    result = run_eda(records, schema, settings, companions=companions, **cfg["companions"])

    assert not result.skipped
    (shift,) = result.tables["level_shifts"][schema.time]
    checked = result.facts["level_shifts"]
    assert checked["first_checked"] <= shift <= checked["last_checked"]
    assert abs(shift - pd.Timestamp(planted["level_shift_on"])) <= pd.Timedelta(weeks=4)
    assert result.facts["group_month_end"]["highest_group"] == "X"
    assert result.facts["group_month_end"]["lowest_group"] == "Z"
    lead = planted["production_lead_weeks"]
    (driver,) = cfg["companions"]["drivers"]
    assert result.facts["drivers"]["strongest"].startswith(f"{driver} {lead} ")

    paths = write_report(result, tmp_path, synthetic=True)
    assert all("synthetic" in path.name for path in paths)
    summary = paths[1].read_text(encoding="utf-8")
    for image in paths[2:]:
        assert f"charts/{image.name}" in summary
    assert "{" not in summary
