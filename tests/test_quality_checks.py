import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from analysis_library import InvalidInputError, PanelSchema
from analysis_library.backtest import select_snapshot
from analysis_library.quality import (
    check_columns,
    check_join,
    check_panel,
    check_records,
    check_versions,
    summarize_duplicates,
)

EXAMPLES = Path(__file__).parents[1] / "examples"
SCHEMA = PanelSchema(time="month", target="y", series=("item",), freq="MS")


def counts(result):
    return result["n_affected"].to_dict()


def make_records(n=200):
    # Two records on each of consecutive days, with moderately varying quantities.
    days = pd.date_range("2025-01-01", periods=n // 2, freq="D")
    return pd.DataFrame({"date": days.repeat(2), "y": 100 + np.arange(n) % 7})


def make_panel(series):
    """Build a panel from {item: {month number: value}} starting in January 2025."""
    return pd.DataFrame(
        [
            {"item": item, "month": pd.Timestamp("2025-01-01") + pd.DateOffset(months=m), "y": y}
            for item, values in series.items()
            for m, y in values.items()
        ]
    )


def test_every_check_returns_the_same_columns():
    records = make_records()
    plans = pd.DataFrame(
        {"month": pd.to_datetime(["2025-01-01"]), "at": pd.Timestamp("2024-12-01")}
    )
    results = [
        check_columns(records),
        check_records(records, time="date", target="y"),
        check_panel(make_panel({"a": {0: 1}}), SCHEMA, min_periods=1, inactive_periods=1),
        check_versions(plans, keys=["month"], period="month", published_at="at"),
        check_join(records, records, on=["date"], relationship="one_to_one", target="y"),
        summarize_duplicates(records.assign(id=range(200)), ["id"], target="y"),
    ]
    assert len({tuple(result.columns) for result in results}) == 1
    codes = [code for result in results for code in result.index.unique()]
    assert len(codes) == len(set(codes))
    for result in results:
        assert (result.loc[result["status"] == "skipped", "note"] != "").all()


# --- columns


def test_columns_find_each_notation_problem():
    records = pd.DataFrame(
        {
            "missing": ["a", None, "b", "c", "d", "e"],
            "blank": ["a", " ", "", "b", "c", "d"],
            "mixed": ["a", "b", "c", "d", 1, 2.5],
            "constant": [1] * 6,
            "spelling": ["A1", "a1", " A1", "B 2", "B2", "C"],
            "zeros": ["007", "7", "07", "8", "012A", "12A"],
        }
    )
    found = check_columns(records)
    found = found[found["status"] != "ok"]
    assert list(zip(found.index, found["column"], found["n_affected"], strict=True)) == [
        ("Q201", "missing", 1),
        ("Q202", "blank", 2),
        ("Q203", "mixed", 2),
        ("Q204", "constant", 6),
        ("Q205", "spelling", 3),
        ("Q206", "zeros", 3),
    ]


def test_clean_columns_report_every_check_as_ok():
    result = check_columns(make_records())
    assert result.index.tolist() == ["Q201", "Q202", "Q203", "Q204", "Q205", "Q206"]
    assert set(result["status"]) == {"ok"}


def test_equal_values_can_have_different_types():
    records = pd.DataFrame({"code": pd.Series([1, 1.0, 2.0, None], dtype=object)})
    result = check_columns(records)
    assert result.loc["Q203", ["n_affected", "share"]].tolist() == [1, 0.25]


def test_leading_zeros_are_compared_after_combining_spelling_counts():
    records = pd.DataFrame({"code": ["A", "A", "a", "0A", "0A", "00a", " "]})
    result = check_columns(records)
    assert result.loc[["Q202", "Q205", "Q206"], "n_affected"].tolist() == [1, 1, 3]


@pytest.mark.parametrize("dtype", ["object", "string", "category"])
def test_text_checks_work_for_every_text_dtype(dtype):
    records = pd.DataFrame({"code": pd.Series(["01", "1", "x", None], dtype=dtype)})
    found = check_columns(records)
    assert found.loc["Q206", "n_affected"] == 1
    assert found.loc["Q201", "n_affected"] == 1
    assert found.loc["Q203", "status"] == "ok"


def test_all_missing_column():
    assert check_columns(pd.DataFrame({"a": [None, None]})).loc["Q201", "share"] == 1


def test_python_lists_are_counted_but_arrow_lists_are_rejected():
    records = pd.DataFrame({"a": [["x"], ["y"]]})
    assert set(check_columns(records)["status"]) == {"ok"}
    pa = pytest.importorskip("pyarrow")
    with pytest.raises(InvalidInputError, match="cannot be counted"):
        check_columns(records.astype({"a": pd.ArrowDtype(pa.list_(pa.string()))}))


# --- records


def test_records_find_each_planted_problem():
    records = make_records().astype({"y": float})
    records.loc[0, "date"] = pd.NaT
    records.loc[1, "date"] = pd.Timestamp("2099-01-01")
    records.loc[2, "y"] = np.nan
    records.loc[3, "y"] = -100
    records.loc[4, "y"] = 0
    records.loc[5, "y"] = 100_000
    busy = pd.DataFrame({"date": pd.Timestamp("2025-02-10"), "y": [100.0] * 20})
    result = check_records(
        pd.concat([records, busy]), time="date", target="y", expected_end="2025-12-31"
    )
    expected = {"Q301": 1, "Q302": 1, "Q303": 1, "Q304": 1, "Q305": 1, "Q306": 1, "Q307": 1}
    assert {code: counts(result)[code] for code in expected} == expected


def test_clean_records_pass_and_unchecked_range_is_skipped():
    result = check_records(make_records(), time="date", target="y")
    assert result.loc["Q302", "status"] == "skipped"
    assert set(result.drop("Q302")["status"]) == {"ok"}


def test_missing_dates_and_quantities_cannot_pass_dependent_checks():
    records = make_records().assign(date=pd.NaT, y=np.nan)
    result = check_records(records, time="date", target="y", expected_end="2025-12-31")
    assert result.loc[["Q301", "Q303"], "status"].tolist() == ["fail", "fail"]
    skipped = result.drop(["Q301", "Q303"])
    assert (skipped["status"] == "skipped").all()
    assert (skipped["note"] != "").all()


def test_no_nonzero_quantities_or_comparable_days_and_months():
    records = pd.DataFrame({"date": pd.to_datetime(["2025-01-01", "2025-04-01"]), "y": 0})
    result = check_records(records, time="date", target="y")
    assert result.loc[["Q306", "Q308"], "status"].tolist() == ["skipped", "skipped"]
    one_day = check_records(records.iloc[:1], time="date", target="y")
    assert one_day.loc["Q307", "status"] == "skipped"


def test_expected_end_includes_the_whole_day():
    records = pd.DataFrame(
        {"date": pd.to_datetime(["2025-01-31 18:00", "2025-02-01 00:00"]), "y": 1}
    )
    for frame in (records, records.assign(date=records["date"].dt.tz_localize("Asia/Seoul"))):
        result = check_records(frame, time="date", target="y", expected_end="2025-01-31")
        assert result.loc["Q302", "n_affected"] == 1


def test_extreme_values_are_judged_within_groups():
    small, large = make_records(), make_records()
    large["y"] *= 1000
    records = pd.concat([small.assign(item="s"), large.assign(item="l")], ignore_index=True)
    records.loc[0, "y"] = 100_000  # normal for "l", extreme for "s"
    overall = check_records(records, time="date", target="y")
    grouped = check_records(records, time="date", target="y", by=["item"])
    assert overall.loc["Q306", "n_affected"] == 0
    assert grouped.loc["Q306", "n_affected"] == 1


def test_values_that_cannot_be_judged_are_not_reported_as_ok():
    records = make_records().assign(y=10)
    records.loc[0, "y"] = 1_000_000
    result = check_records(records, time="date", target="y")
    assert result.loc["Q306", "status"] == "skipped"
    assert result.loc["Q306", "note"].startswith("1 records not judged")
    varied = pd.concat([records.assign(item="a"), make_records().assign(item="b")])
    varied.iloc[-1, varied.columns.get_loc("y")] = 1_000_000
    result = check_records(varied, time="date", target="y", by="item")
    assert result.loc["Q306", ["status", "n_affected"]].tolist() == ["review", 1]
    assert result.loc["Q306", "note"].startswith("1 records not judged")


def test_infinite_target_is_extreme_and_has_no_share():
    records = make_records().astype({"y": float})
    records.loc[0, "y"] = np.inf
    result = check_records(records, time="date", target="y")
    assert result.loc["Q306", "n_affected"] == 1
    assert result["target_share"].isna().all()


def test_month_without_records_is_an_abrupt_change():
    days = pd.date_range("2025-01-01", "2025-08-31", freq="D")
    records = pd.DataFrame({"date": days[days.month != 4], "y": 1})
    # The drop to April and the recovery in May are both changes.
    assert check_records(records, time="date", target="y").loc["Q308", "n_affected"] == 2


def test_records_do_not_depend_on_index_or_change_the_input():
    records = make_records()
    records.loc[3, "y"] = -5
    shuffled = records.set_index(np.zeros(len(records), dtype=int))
    before = shuffled.copy()
    pd.testing.assert_frame_equal(
        check_records(shuffled, time="date", target="y"),
        check_records(records, time="date", target="y"),
    )
    pd.testing.assert_frame_equal(shuffled, before)


# --- panel


def test_panel_finds_each_kind_of_series():
    full = dict.fromkeys([0, 1, 2, 4, 5, 6, 7], 1)  # month 3 is absent everywhere
    panel = make_panel(
        {
            "full": full,
            "gap": {m: 1 for m in full if m != 2},
            "late": {6: 1, 7: 1},
            "stopped": {0: 1, 1: 1, 2: 0, 4: 0, 5: 0, 6: 0, 7: 0},
            "zero": dict.fromkeys(full, 0),
        }
    )
    result = check_panel(panel, SCHEMA, min_periods=4, inactive_periods=3)
    assert counts(result) == {"Q401": 1, "Q402": 1, "Q403": 1, "Q404": 1, "Q405": 1, "Q406": 1}
    assert result.loc["Q402", "share"] == 1 / (7 + 7 + 2 + 7 + 7)


def test_panel_shorter_than_inactive_periods_is_not_reported_as_ok():
    panel = make_panel({"a": {0: 1, 1: 1}, "b": {1: 1}})
    result = check_panel(panel, SCHEMA, min_periods=1, inactive_periods=2)
    assert result.loc[["Q403", "Q404"], "status"].tolist() == ["skipped", "skipped"]


def test_all_zero_series_can_have_gaps_but_no_first_or_last_activity():
    panel = make_panel({"a": {0: 0, 2: 0}, "b": {1: 0}})
    result = check_panel(panel, SCHEMA, min_periods=2, inactive_periods=1)
    assert result.loc[["Q402", "Q406"], "n_affected"].tolist() == [1, 2]
    assert (result.loc["Q403":"Q405", "status"] == "skipped").all()


def test_panel_rejects_data_it_cannot_judge():
    panel = make_panel({"a": {0: 1, 1: 2}})
    wrong_day = panel.assign(month=panel["month"] + pd.Timedelta(days=1))
    for broken in (pd.concat([panel, panel]), panel.assign(y=np.nan), wrong_day):
        with pytest.raises(InvalidInputError):
            check_panel(broken, SCHEMA, min_periods=1, inactive_periods=1)
    with pytest.raises(InvalidInputError):
        check_panel(panel, SCHEMA, min_periods=0, inactive_periods=1)


# --- versions


def test_versions_find_each_problem():
    may, june = pd.Timestamp("2025-05-01"), pd.Timestamp("2025-06-01")
    plans = pd.DataFrame(
        [
            (may, pd.Timestamp("2025-04-01")),
            (may, pd.Timestamp("2025-05-10")),  # after the period started
            (june, pd.Timestamp("2025-05-10")),  # single version
            (june, pd.Timestamp("2025-05-10")),  # recorded twice
            (june, pd.NaT),
        ],
        columns=["month", "at"],
    )
    result = check_versions(plans, keys=["month"], period="month", published_at="at")
    assert counts(result) == {"Q501": 1, "Q502": 1, "Q503": 1, "Q504": 1}
    # Both fail codes are exactly what select_snapshot rejects.
    sound = plans.dropna().drop_duplicates()
    select_snapshot(sound, as_of=june, published_at="at", keys=["month"])


def test_versions_without_any_publication_time_are_not_reported_as_ok():
    plans = pd.DataFrame({"month": pd.to_datetime(["2025-05-01"]), "at": pd.to_datetime([None])})
    result = check_versions(plans, keys="month", period="month", published_at="at")
    assert result["status"].tolist() == ["fail", "skipped", "skipped", "skipped"]


def test_versions_compare_arrow_and_pandas_timestamps_at_the_same_instant():
    pa = pytest.importorskip("pyarrow")
    month = pd.Timestamp("2025-05-01", tz="Asia/Seoul")
    at = pd.array(
        [month, month + pd.Timedelta(hours=1)], dtype=pd.ArrowDtype(pa.timestamp("us", "UTC"))
    )
    plans = pd.DataFrame({"month": month, "at": at})
    result = check_versions(plans, keys="month", period="month", published_at="at")
    assert result["n_affected"].tolist() == [0, 0, 1, 0]
    with pytest.raises(InvalidInputError, match="time zone"):
        check_versions(
            plans.assign(month=month.tz_localize(None)),
            keys="month",
            period="month",
            published_at="at",
        )


def test_plan_key_cannot_identify_the_version():
    plans = pd.DataFrame({"month": [pd.Timestamp("2025-05-01")], "at": pd.NaT})
    with pytest.raises(InvalidInputError, match="exclude"):
        check_versions(plans, keys=["month", "at"], period="month", published_at="at")


# --- join


@pytest.mark.parametrize(
    ("left_type", "right_type"),
    [("object", "category"), ("category", "category"), ("string", "object")],
)
def test_join_matches_keys_across_text_types(left_type, right_type):
    left = pd.DataFrame({"id": pd.Series(["a", "b", None], dtype=left_type), "y": [1, 2, 3]})
    right = pd.DataFrame({"id": pd.Series(["b", "c", "c", None], dtype=right_type)})
    result = check_join(left, right, on="id", relationship="one_to_one", target="y")
    assert counts(result) == {
        "Q601": 1, "Q602": 1, "Q603": 1, "Q604": 2, "Q605": 0, "Q606": 2, "Q607": 0,
    }  # fmt: skip


def test_checks_accept_an_index_named_like_a_key():
    left = pd.DataFrame({"id": ["a", "a"], "y": [1, 1]}).set_index("id", drop=False)
    result = check_join(left, left, on="id", relationship="one_to_one", target="y")
    assert result.loc["Q607", "target_share"] == 1
    panel = make_panel({"a": {0: 1}}).set_index("item", drop=False)
    assert check_panel(panel, SCHEMA, min_periods=1, inactive_periods=1).loc["Q401", "status"]


def test_join_counts_match_the_actual_merge():
    rng = np.random.default_rng(0)
    left = pd.DataFrame({"id": rng.integers(0, 30, 200), "y": rng.integers(1, 9, 200)})
    right = pd.DataFrame({"id": rng.integers(10, 40, 60)})
    result = check_join(left, right, on="id", relationship="one_to_many", target="y")
    merged = left.reset_index().merge(right, on="id", how="left", indicator=True)
    assert result.loc["Q603", "n_affected"] == (merged["_merge"] == "left_only").sum()
    assert result.loc["Q604", "n_affected"] == (~right["id"].isin(left["id"])).sum()
    assert result.loc["Q607", "n_affected"] == (merged.groupby("index").size() > 1).sum()
    added = merged["y"].sum() / left["y"].sum() - 1
    assert result.loc["Q607", "target_share"] == pytest.approx(added)


@pytest.mark.parametrize("dtype", ["Float64", "double[pyarrow]"])
def test_join_preserves_key_positions_across_parts(dtype):
    if "pyarrow" in dtype:
        pytest.importorskip("pyarrow")
    left = pd.DataFrame(
        {"id": pd.array([1, 2, None], dtype=dtype), "y": [-2, 3, 5]}, index=[0, 1, 0]
    )
    right = pd.DataFrame({"id": [1, 1, 1]})
    before = left.copy()
    result = check_join(left, right, on="id", relationship="many_to_one", target="y")
    assert result.loc[["Q601", "Q603", "Q607"], "n_affected"].tolist() == [1, 1, 1]
    assert result.loc[["Q601", "Q603", "Q607"], "target_share"].tolist() == [0.5, 0.3, 0.4]
    pd.testing.assert_frame_equal(left, before)


def test_numeric_categories_match_numeric_keys():
    left = pd.DataFrame({"id": pd.Categorical([1, 2]), "y": [1, 2]})
    right = pd.DataFrame({"id": [1, 2]})
    result = check_join(left, right, on="id", relationship="one_to_one", target="y")
    assert (result["status"] == "ok").all()


def test_null_keys_are_reported_but_never_matched():
    left = pd.DataFrame({"id": ["a", None], "y": [1, 3]})
    right = pd.DataFrame({"id": [None, None, "a"]})
    result = check_join(left, right, on="id", relationship="one_to_one", target="y")
    assert counts(result) == {
        "Q601": 1, "Q602": 2, "Q603": 0, "Q604": 0, "Q605": 0, "Q606": 0, "Q607": 0,
    }  # fmt: skip


def test_relationship_decides_which_repeats_are_errors():
    left, right = pd.DataFrame({"id": [1, 1], "y": 1}), pd.DataFrame({"id": [1]})
    status = {
        relationship: check_join(left, right, on="id", relationship=relationship, target="y")[
            "status"
        ]
        for relationship in ("many_to_one", "one_to_one")
    }
    assert status["many_to_one"]["Q605"] == "skipped"
    assert status["one_to_one"]["Q605"] == "fail"


def test_join_rejects_unknown_relationship_and_mixed_key_types():
    left = pd.DataFrame({"id": [1], "y": [1]})
    with pytest.raises(InvalidInputError, match="relationship"):
        check_join(left, left, on="id", relationship="many_to_many", target="y")
    with pytest.raises(InvalidInputError, match="has type"):
        check_join(left, left.astype({"id": str}), on="id", relationship="one_to_one", target="y")


# --- examples and guide


def test_guide_reports_problems_that_span_parts(capsys):
    guide = Path(__file__).parents[1] / "templates" / "site" / "LOADER_GUIDE.md"
    find_keys, summarize = re.findall(
        r"```python\n(.*?)```", guide.read_text(encoding="utf-8"), re.DOTALL
    )
    parts = [
        pd.DataFrame({"id": ["a", "b", None, "c"], "y": [1, 2, 3, 4]}),
        pd.DataFrame({"id": ["a", "b", "e", None], "y": [1, 9, 3, 4]}),
    ]
    scope = {
        "pd": pd,
        "read_parts": lambda: iter(parts),
        "config": {"records": {"key": ["id"]}, "schema": {"target": "y"}},
    }
    with pytest.raises(InvalidInputError, match="null in 2 of 8"):
        exec(find_keys, scope)
    exec(summarize, scope)
    whole = summarize_duplicates(pd.concat(parts), "id", target="y")
    reported = scope["summary"].loc["Q101":"Q103", "n_affected"]
    assert reported.tolist() == whole.loc["Q101":"Q103", "n_affected"].tolist() == [2, 1, 2]


def load_example(name, monkeypatch):
    monkeypatch.syspath_prepend(EXAMPLES)
    monkeypatch.delitem(sys.modules, name, raising=False)
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_example_checks_find_what_the_config_plants(monkeypatch):
    example = load_example("quality_synthetic", monkeypatch)
    cfg = tomllib.loads(example.CONFIG.read_text(encoding="utf-8"))
    schema = PanelSchema(**{**cfg["schema"], "series": tuple(cfg["schema"]["series"])})
    planted, key = cfg["synthetic"], cfg["records"]["key"]
    clean = example.make_clean_records(planted, schema, key)
    dirty = example.plant_problems(clean, planted, schema)
    found = check_records(
        dirty, time=schema.time, target=schema.target, **cfg["quality"]["records"]
    )
    assert found.loc["Q302", "n_affected"] == planted["n_wrong_year"]
    assert found.loc["Q304", "n_affected"] == planted["n_negative"]
    assert found.loc["Q306", "n_affected"] == planted["n_wrong_unit"]
    assert check_columns(dirty).loc["Q205", "n_affected"] == planted["n_misspelled"]
    duplicates = summarize_duplicates(dirty, key, target=schema.target)
    assert duplicates.loc["Q102", "n_affected"] == planted["n_repeated"]

    versions = cfg["quality"]["versions"]
    plans = example.make_plans(clean, schema, versions)
    assert plans[versions["period"]].min() == clean[schema.time].min().replace(day=1)

    # With this many misspellings the original sample included a row copied at the end.
    more = dict(planted, n_misspelled=88)
    dirty = example.plant_problems(clean, more, schema)
    assert check_columns(dirty).loc["Q205", "n_affected"] == more["n_misspelled"]


@pytest.mark.parametrize("name", ["quality_synthetic", "panel_synthetic"])
def test_examples_run(name, monkeypatch, capsys):
    load_example(name, monkeypatch).main()
    assert "[synthetic]" in capsys.readouterr().out
