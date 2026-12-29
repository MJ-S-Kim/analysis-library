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
