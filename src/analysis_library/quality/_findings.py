"""The common result table and the single list of check codes."""

from typing import Any

import numpy as np
import pandas as pd

# code: (what is counted, unit of the count, status if anything is found)
_CHECKS = {
    "Q101": ("null in key", "record", "fail"),
    "Q102": ("identical records", "record", "fail"),
    "Q103": ("same key, different values", "record", "fail"),
    "Q104": ("different key, same values", "record", "review"),
    "Q201": ("missing values", "record", "review"),
    "Q202": ("blank text", "record", "review"),
    "Q203": ("mixed value types", "record", "fail"),
    "Q204": ("single value in the whole column", "record", "review"),
    "Q205": ("text differing only in case or spaces", "record", "review"),
    "Q206": ("codes differing only in leading zeros", "record", "review"),
    "Q301": ("missing time", "record", "fail"),
    "Q302": ("time outside the expected range", "record", "fail"),
    "Q303": ("missing target", "record", "fail"),
    "Q304": ("negative target", "record", "review"),
    "Q305": ("zero target", "record", "review"),
    "Q306": ("extreme target", "record", "review"),
    "Q307": ("days with unusually many records", "day", "review"),
    "Q308": ("months with an abrupt change in records", "month", "review"),
    "Q401": ("periods absent from every series", "period", "fail"),
    "Q402": ("gaps inside a series", "row", "review"),
    "Q403": ("series that start late", "series", "review"),
    "Q404": ("series that stopped", "series", "review"),
    "Q405": ("series with a short history", "series", "review"),
    "Q406": ("series that are always zero", "series", "review"),
    "Q501": ("missing publication time", "record", "fail"),
    "Q502": ("version recorded more than once", "record", "fail"),
    "Q503": ("published after the period started", "record", "review"),
    "Q504": ("plans with a single version", "plan", "review"),
    "Q601": ("null join key on the left", "record", "fail"),
    "Q602": ("null join key on the right", "record", "fail"),
    "Q603": ("left records without a match", "record", "review"),
    "Q604": ("right records without a match", "record", "review"),
    "Q605": ("unexpected repeated key on the left", "record", "fail"),
    "Q606": ("unexpected repeated key on the right", "record", "fail"),
    "Q607": ("left records repeated by the join", "record", "review"),
}
_COLUMNS = ["code", "column", "check", "status", "unit", "n_affected", "share", "target_share"]


def finding(
    code: str,
    n_affected: int,
    total: int,
    *,
    column: str = "",
    target_share: float = np.nan,
    note: str = "",
) -> dict[str, Any]:
    """Describe the outcome of one check as a row of the result table."""
    check, unit, status_if_found = _CHECKS[code]
    return {
        "code": code,
        "column": column,
        "check": check,
        "status": status_if_found if n_affected else "ok",
        "unit": unit,
        "n_affected": int(n_affected),
        "share": n_affected / total if total else np.nan,
        "target_share": target_share,
        "note": note,
    }


def skipped(code: str, reason: str) -> dict[str, Any]:
    """Describe a check that could not run, so that it is never mistaken for a pass."""
    return {**finding(code, 0, 0, note=reason), "status": "skipped"}


def to_table(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Collect rows into the table returned by every check."""
    return pd.DataFrame(rows, columns=[*_COLUMNS, "note"]).set_index("code")
