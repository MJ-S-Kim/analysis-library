"""Description of each column according to its kind."""

import numpy as np
import pandas as pd

from analysis_library.quality._inputs import normalize_nulls, require_table

_COLUMNS = [
    "column", "kind", "n_records", "missing_share", "n_unique", "most_common",
    "most_common_share", "min", "q25", "median", "q75", "max", "mean", "std", "zero_share",
]  # fmt: skip


def profile_columns(table: pd.DataFrame) -> pd.DataFrame:
    """Summarize every column of any table.

    Args:
        table: Table to describe. No knowledge of its columns is needed.

    Returns:
        One row per column. ``kind`` is ``number``, ``datetime``, ``boolean`` or
        ``category``. Statistics that make no sense for a kind are left empty: the
        range is given for numbers and datetimes, and the quartiles, mean,
        standard deviation and share of zeros for numbers only.

    Raises:
        InvalidInputError: If the table is empty or column names repeat.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.eda import profile_columns
        >>> table = pd.DataFrame({"product": ["A", "A", "B", None], "shipped": [0, 10, 20, 30]})
        >>> profile = profile_columns(table).set_index("column")
        >>> profile["kind"].to_dict()
        {'product': 'category', 'shipped': 'number'}
        >>> float(profile.loc["product", "missing_share"]), profile.loc["product", "most_common"]
        (0.25, 'A')
    """
    require_table(table, [], "table")
    table = normalize_nulls(table)
    rows = [_describe(str(name), table[name]) for name in table.columns]
    return pd.DataFrame(rows, columns=_COLUMNS)


def _describe(name: str, column: pd.Series) -> dict:
    """Describe one column."""
    kind = _kind(column)
    counts = column.value_counts()
    present = column.dropna()
    row = {
        "column": name,
        "kind": kind,
        "n_records": len(column),
        "missing_share": column.isna().mean(),
        "n_unique": int((counts > 0).sum()),
    }
    if len(present):
        row["most_common"] = str(counts.index[0])
        row["most_common_share"] = counts.iloc[0] / len(column)
    if kind == "datetime" and len(present):
        # Text keeps dates and numbers readable in the same output column.
        row["min"], row["max"] = str(present.min()), str(present.max())
    if kind == "number" and len(present):
        value = pd.Series(present.to_numpy(dtype=float))
        q25, median, q75 = value.quantile([0.25, 0.5, 0.75])
        row |= {
            "min": value.min(), "q25": q25, "median": median, "q75": q75, "max": value.max(),
            "mean": value.mean(), "std": value.std(ddof=1) if len(value) > 1 else np.nan,
            "zero_share": (value == 0).mean(),
        }  # fmt: skip
    return row


def _kind(column: pd.Series) -> str:
    """Return the kind of a column from its type."""
    if pd.api.types.is_bool_dtype(column.dtype):
        return "boolean"
    if pd.api.types.is_numeric_dtype(column.dtype):
        return "number"
    if pd.api.types.is_datetime64_any_dtype(column.dtype):
        return "datetime"
    return "category"
