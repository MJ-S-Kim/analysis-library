"""Site-specific loader. Copy this folder outside the repository, then implement it.

Read LOADER_GUIDE.md first. Only this file and config.toml know what the source
looks like; the shipcast package never does.

The shipcast repository is public. Never put real column names, paths or data in
the copy that lives inside it.
"""

import tomllib
from pathlib import Path

import pandas as pd

CONFIG = Path(__file__).with_name("config.toml")


def extract(config: dict) -> None:
    """Read the source, reduce it and save the result to ``config["paths"]["extracted"]``.

    Run ``python loader.py`` after changing the source, extraction settings or
    extraction logic. Changing the panel frequency alone does not require it.

    Args:
        config: Parsed content of config.toml.
    """
    # Keep paths, column names and code values in config.toml, and credentials in
    # environment variables. Written here, they spread with every copy of this file.

    # Step 1. Read only the needed columns and dates, in parts if the source is large.
    # - Read codes as strings. Read as numbers, "00123" becomes 123 and no longer
    #   matches the same code in another table.
    # - Give the date format explicitly. A guessed format can swap day and month
    #   without an error, which moves volume to another period.

    # Step 2. Look for problems before any aggregation, which hides them in the totals.
    # - Count nulls, placeholder dates, duplicates, negatives, cancellations and mixed
    #   units, and report them. The user decides what to do with each.
    # - Do not fill nulls or remove outliers on your own. A surge at the end of a month
    #   can be real demand, and it is what the forecast has to learn.
    # - Duplicates that fall into different parts are invisible within each part. Read
    #   the key columns alone over the whole range to find them.

    # Step 3. Join other tables, if there are any.
    # - Pass validate= to every merge. An unexpected one-to-many match repeats the
    #   target, and the total grows without an error. "many_to_many" checks nothing.
    # - Compare row counts and target totals before and after. Report the count and the
    #   volume of unmatched rows, because an inner join drops them silently.

    # Step 4. Reduce only if the result is still too large, and ask the user first.
    # - Keep the finest detail that may be needed later. Detail lost here can only be
    #   recovered by extracting again. Never group into periods longer than a day.
    # - When each part is aggregated separately, the same key remains in several parts.
    #   Aggregate once more after combining them, and compare the target totals.
    # - Keep the publication time of plans that have versions. Without it, a later
    #   revision looks as if it had been known earlier, and leaks into the forecast.

    # Step 5. Save to CONFIG.parent / config["paths"]["extracted"].
    # - Prefer Parquet. CSV loses the types, so codes and dates must be converted again.
    raise NotImplementedError("Implement extract() by following LOADER_GUIDE.md")


def load(config: dict) -> pd.DataFrame:
    """Return the table saved by :func:`extract`.

    Args:
        config: Parsed content of config.toml.

    Returns:
        One table containing every column named in ``config["schema"]``. The time
        column is a datetime, the target is numeric and codes are strings.
    """
    # Step 1. Read CONFIG.parent / config["paths"]["extracted"], never the source itself.
    # - If the file is CSV, read codes as strings and convert dates with an explicit
    #   format again. The file does not remember the types.

    # Step 2. Return the table as it was saved.
    # - Do not aggregate by week or month. build_panel does it from schema.freq, and a
    #   table already summed by month cannot be turned back into weeks.
    # - Do not drop or fill rows to make check_loader.py pass. Its errors point at
    #   volume that would otherwise be lost, so report them to the user.
    raise NotImplementedError("Implement load() by following LOADER_GUIDE.md")


if __name__ == "__main__":
    extract(tomllib.loads(CONFIG.read_text(encoding="utf-8")))
