import numpy as np
import pandas as pd
import pytest

from shipcast import InvalidInputError
from shipcast.quality import summarize_duplicates, validate_record_key


def make_records(n=100):
    return pd.DataFrame(
        {
            "document": [f"D{i // 2:03}" for i in range(n)],
            "line": [i % 2 for i in range(n)],
            "date": pd.date_range("2025-01-01", periods=n, freq="D"),
            "y": np.arange(1, n + 1),
        }
    )


KEY = ["document", "line"]


def test_clean_records_pass():
    validate_record_key(make_records(), KEY)
    summary = summarize_duplicates(make_records(), KEY, target="y")
    assert summary["status"].tolist() == ["ok"] * 4
    assert summary["n_records"].sum() == 0


def test_every_planted_problem_is_counted_once():
    records = make_records()
    null_key = records.iloc[[0]].assign(document=None, y=1000)
    copies = records.iloc[[1, 1]]
    conflict = records.iloc[[2]].assign(y=2000)
    similar = records.iloc[[3]].assign(document="NEW")
    # Keep the repeated index labels, as they occur when parts are concatenated.
    dirty = pd.concat([records, null_key, copies, conflict, similar])
    before = dirty.copy()

    summary = summarize_duplicates(dirty, KEY, target="y")

    assert summary["n_records"].tolist() == [1, 2, 2, 1]
    assert summary["status"].tolist() == ["fail", "fail", "fail", "review"]
    total = dirty["y"].sum()
    affected = np.array([1000, 2 + 2, 3 + 2000, 4])
    np.testing.assert_allclose(summary["target_share"], affected / total)
    pd.testing.assert_frame_equal(dirty, before)


def test_records_with_several_problems_are_counted_once():
    records = pd.DataFrame(
        [
            (None, "A", 1),
            (None, "A", 1),  # also identical to the row above
            ("D1", "A", 2),
            ("D2", "A", 2),  # also similar to D1
            ("D2", "A", 4),
        ],
        columns=["document", "item", "y"],
    )
    for ordered in (records, records.iloc[::-1]):
        summary = summarize_duplicates(ordered, ["document"], target="y")
        assert summary["n_records"].tolist() == [2, 0, 2, 0]
        np.testing.assert_allclose(summary["target_share"], [0.2, 0, 0.6, 0])


def test_copies_are_counted_before_conflicts_and_similarity():
    records = pd.DataFrame(
        {
            "id": pd.Categorical(["A", "A", "A", "B", "B", "C"]),
            "y": [1, 1, -2, 1, 1, 1],
        }
    )
    summary = summarize_duplicates(records, "id", target="y")
    assert summary["n_records"].tolist() == [0, 2, 2, 1]
    np.testing.assert_allclose(summary["target_share"], np.array([0, 2, 3, 1]) / 7)


@pytest.mark.parametrize("dtype", ["Float64", "double[pyarrow]"])
def test_nan_and_na_match_in_keys_and_targets(dtype):
    if "pyarrow" in dtype:
        pytest.importorskip("pyarrow")
    values = pd.Series([0, None, 1, 1], dtype=dtype)
    records = pd.DataFrame({"id": [1, 1, 2, 3], "y": values / values})
    with pytest.raises(InvalidInputError, match="null in 2 of 4"):
        validate_record_key(records, ["id", "y"])
    summary = summarize_duplicates(records, "id", target="y")
    assert summary["n_records"].tolist() == [0, 1, 0, 1]
    np.testing.assert_allclose(summary["target_share"], [0, 0, 0, 0.5])


def test_single_comparison_column_treats_all_null_markers_as_equal():
    records = pd.DataFrame(
        {"id": [1, 2, 3], "item": pd.Series([None, np.nan, pd.NA], dtype=object), "y": [1, 2, -3]}
    )
    summary = summarize_duplicates(records, "id", target="y", similar_on="item")
    assert summary.loc["Q104", ["n_records", "target_share"]].tolist() == [2, 5 / 6]


@pytest.mark.parametrize(
    "values",
    [
        # 0/0 in a nullable column is NaN, not NA, in pandas 2.
        pd.array([0, 1], dtype="Float64") / pd.array([0, 1], dtype="Float64"),
        pd.array([None, 1], dtype="Int64"),
        pd.array([None, "a"], dtype="string"),
        pd.Categorical([None, "a"]),
        pd.to_datetime([None, "2025-01-01"]),
        [None, "a"],
    ],
)
def test_null_in_key_is_found_in_every_dtype(values):
    records = pd.DataFrame({"id": values, "y": [1, 3]})
    with pytest.raises(InvalidInputError, match="null in 1 of 2"):
        validate_record_key(records, ["id"])
    summary = summarize_duplicates(records, ["id"], target="y")
    assert summary.loc["Q101", ["n_records", "target_share"]].tolist() == [1, 0.25]


@pytest.mark.parametrize("dtype", ["float64", "Float64", "Int64", "int64[pyarrow]"])
def test_null_target_adds_to_the_count_but_not_to_the_share(dtype):
    if "pyarrow" in dtype:
        pytest.importorskip("pyarrow")
    records = pd.DataFrame({"id": [1, 1, 2], "y": pd.array([5, None, 15], dtype=dtype)})
    summary = summarize_duplicates(records, ["id"], target="y")
    assert summary.loc["Q103", ["n_records", "target_share"]].tolist() == [2, 0.25]


def test_share_of_the_smallest_integer_is_positive():
    records = pd.DataFrame({"id": [1, 1, 2], "y": np.array([-128, 0, 127], dtype="int8")})
    summary = summarize_duplicates(records, ["id"], target="y")
    assert summary.loc["Q103", "target_share"] == 128 / 255


def test_rejects_records_that_cannot_be_compared():
    records = make_records(4)
    tagged = records.assign(tags=[["a"]] * 4)
    with pytest.raises(InvalidInputError, match="cannot be compared"):
        summarize_duplicates(tagged, KEY, target="y")
    for key in (["tags"], ["tags", "line"]):
        with pytest.raises(InvalidInputError, match="cannot be compared"):
            validate_record_key(tagged, key)
    repeated = pd.concat([records, records[["line"]]], axis=1)
    with pytest.raises(InvalidInputError, match="repeated column names"):
        summarize_duplicates(repeated, KEY, target="y")
    with pytest.raises(InvalidInputError, match="repeated column names"):
        validate_record_key(repeated, KEY)


@pytest.mark.parametrize("values", [[True, False], [np.inf, 1]])
def test_rejects_targets_that_cannot_measure_volume(values):
    with pytest.raises(InvalidInputError):
        summarize_duplicates(pd.DataFrame({"id": [1, 2], "y": values}), "id", target="y")


def test_row_number_as_key_passes_but_duplicates_stay_visible():
    records = pd.concat([make_records(), make_records().iloc[:5]], ignore_index=True)
    records["row_number"] = range(len(records))
    validate_record_key(records, ["row_number"])
    summary = summarize_duplicates(records, ["row_number"], target="y")
    assert summary.loc["Q104", ["status", "n_records"]].tolist() == ["review", 5]


def test_similar_on_ignores_other_columns():
    records = make_records().assign(entered=range(100), date=pd.Timestamp("2025-01-01"), y=5)
    assert summarize_duplicates(records, KEY, target="y").loc["Q104", "n_records"] == 0
    summary = summarize_duplicates(records, KEY, target="y", similar_on=["date", "y"])
    assert summary.loc["Q104", "n_records"] == 99


def test_nothing_to_compare_is_reported_as_skipped():
    records = pd.DataFrame({"y": [1, 2]})
    assert summarize_duplicates(records, ["y"], target="y").loc["Q104", "status"] == "skipped"


def test_returns_do_not_cancel_out_and_zero_total_has_no_share():
    records = pd.DataFrame({"id": [1, 1, 2], "y": [10, -10, 20]})
    summary = summarize_duplicates(records, ["id"], target="y")
    assert summary.loc["Q103", "target_share"] == 0.5
    zero = summarize_duplicates(records.assign(y=0), ["id"], target="y")
    assert zero["target_share"].isna().all()


@pytest.mark.parametrize(
    ("records", "key", "message"),
    [
        (make_records(), [], "at least one column"),
        (make_records(), ["TODO"], "missing key columns"),
        (make_records().iloc[:0], KEY, "empty"),
        (make_records(), ["document"], "shared by 100 of 100"),
        (make_records().assign(line=np.nan), KEY, "null in 100 of 100"),
    ],
)
def test_rejects_unusable_keys(records, key, message):
    with pytest.raises(InvalidInputError, match=message):
        validate_record_key(records, key)
