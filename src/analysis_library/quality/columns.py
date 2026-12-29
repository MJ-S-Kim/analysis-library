"""Checks on each column of any table."""

import pandas as pd

from analysis_library.exceptions import InvalidInputError
from analysis_library.quality._findings import finding, to_table
from analysis_library.quality._inputs import normalize_nulls, require_table

_CODES = ("Q201", "Q202", "Q203", "Q204", "Q205", "Q206")


def check_columns(records: pd.DataFrame) -> pd.DataFrame:
    """Check every column for missing values and inconsistent notation.

    Works on any table, because it needs no knowledge of what the columns mean.

    Args:
        records: Table to check.

    Returns:
        Result table described in the module README. A check has one row per
        column with a problem, or a single ``ok`` row if there is none.

        - ``Q201``: missing values.
        - ``Q202``: text that is empty or only spaces.
        - ``Q203``: values of a less common type in a column of mixed types.
        - ``Q204``: a column with a single value, ignoring missing ones.
        - ``Q205``: less common spellings of a value, differing in case or spaces.
        - ``Q206``: less common spellings of a value, differing in leading zeros.

    Raises:
        InvalidInputError: If the table is empty, column names repeat, or a
            column holds values pandas cannot count, such as Arrow lists.

    Examples:
        >>> import pandas as pd
        >>> from analysis_library.quality import check_columns
        >>> records = pd.DataFrame({"product": ["A1", "a1 ", "B2"], "code": ["007", "7", None]})
        >>> found = check_columns(records)
        >>> found.loc[found["status"] != "ok", ["column", "n_affected"]].values.tolist()
        [['code', 1], ['product', 1], ['code', 1]]
    """
    require_table(records, [], "records")
    records = normalize_nulls(records)
    counts = {}
    for name in records.columns:
        try:
            counts[name] = _count_problems(records[name])
        except (TypeError, NotImplementedError) as error:
            raise InvalidInputError(f"{name!r} has values that cannot be counted") from error

    rows = []
    for code in _CODES:
        found = [
            finding(code, problems[code], len(records), column=str(name))
            for name, problems in counts.items()
            if problems[code]
        ]
        rows += found or [finding(code, 0, len(records))]
    return to_table(rows)


def _count_problems(column: pd.Series) -> dict[str, int]:
    """Count the affected records of one column for every code."""
    problems = dict.fromkeys(_CODES, 0)
    problems["Q201"] = int(column.isna().sum())
    # Work on distinct values, which are far fewer than the records in most columns.
    counts = column.value_counts(sort=False)
    counts = counts[counts > 0]
    if len(counts) == 1 and len(column) > 1:
        problems["Q204"] = int(counts.iloc[0])
    if pd.api.types.is_numeric_dtype(column.dtype) or pd.api.types.is_datetime64_any_dtype(
        column.dtype
    ):
        return problems

    values = counts.index.astype(object)
    counts = pd.Series(counts.to_numpy())
    if values.inferred_type != "string":
        # Count types before grouping equal values such as 1, 1.0 and True.
        by_type = column.dropna().map(type).value_counts(sort=False)
        problems["Q203"] = int(by_type.sum() - by_type.max()) if len(by_type) else 0
        is_text = values.map(lambda value: isinstance(value, str)).to_numpy(dtype=bool)
        values, counts = values[is_text], counts[is_text]

    folded = values.map(lambda value: "".join(value.split()).casefold())
    blank = folded == ""
    problems["Q202"] = int(counts[blank].sum())
    counts, folded = counts[~blank], folded[~blank]
    total = counts.sum()
    grouped = counts.groupby(folded, sort=False)
    problems["Q205"] = int(total - grouped.max().sum())
    # Compare folded text once per spelling, so that Q205 is not counted here again.
    counts = grouped.sum()
    without_zeros = counts.index.map(lambda value: value.lstrip("0"))
    grouped = counts.groupby(without_zeros, sort=False)
    problems["Q206"] = int(total - grouped.max().sum())
    return problems
