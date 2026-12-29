"""Site-specific loader. Copy this folder outside the repository, then implement it.

Read LOADER_GUIDE.md first. Only this file and config.toml know what the source
looks like; the analysis_library package never does.

The analysis-library repository is public. Never put real column names, paths or data in
the copy that lives inside it.
"""

import tomllib
from pathlib import Path

import pandas as pd

CONFIG = Path(__file__).with_name("config.toml")


def extract(config: dict) -> None:
    """Save the needed columns of the source to ``config["paths"]["extracted"]``.

    Run this script as shown in LOADER_GUIDE.md after changing the source,
    extraction settings or logic. Changing the panel frequency alone does not require it.

    Args:
        config: Parsed content of config.toml.
    """
    # Keep paths, column names and code values in config.toml, and credentials in
    # environment variables. Written here, they spread with every copy of this file.

    # Keep the steps below as comments and write the code under each one. Agree on the key,
    # the column roles and the treatment of odd values with the user before writing it
    # (stages 1 to 4 of LOADER_GUIDE.md). Start with a short period and widen it once
    # check_loader.py prints OK.

    # Step 1. Read only the needed columns and dates, in parts if the source is large.
    # - Read codes as strings to preserve leading zeros. Even with a string dtype,
    #   read_csv treats codes like "NA" as missing by default. Confirm the null markers.
    # - Count placeholder dates before conversion. Some are outside the datetime range.
    #   Parse date strings with an explicit format to avoid swapping day and month.

    # Step 2. Look for problems before any aggregation, which hides them in the totals.
    # - Report counts of placeholder dates, nulls, duplicates, negatives, cancellations
    #   and mixed units. The user decides what to do with each.
    # - Do not fill nulls or remove outliers on your own. A surge at the end of a month
    #   can be real demand, and it is what the forecast has to learn.
    # - Check for duplicates over all parts together, because a check within each part
    #   misses those that span two. Several legitimate events can share the same series
    #   and date, so only a key from the source can tell them from duplicates.
    # - Required for every source: collect its key columns from all parts and call
    #   analysis_library.quality.validate_record_key(). Let the error stop extraction. For null
    #   or shared keys, follow section 4 of LOADER_GUIDE.md to report Q101-Q103 counts
    #   separately. The user decides which records to remove.
    # - Never number the rows to obtain a key. It always passes and hides duplicates.

    # Step 3. Join other tables, if there are any.
    # - Run analysis_library.quality.check_join() before each join and report the result.
    # - Check plans with analysis_library.quality.check_versions() before using them.
    # - Set validate= to the expected relationship in every merge. "many_to_many"
    #   skips uniqueness checks. Check for null keys first because pandas matches them.
    # - A one-to-many match repeats the quantity on the one side. This inflates
    #   the total for positive quantities and reduces it for negative returns.
    # - Keep versioned plans in their own table with their publication times. Joining
    #   every revision to a shipment repeats its quantity, and without the publication
    #   time a later revision leaks future information into the forecast.
    # - Stop if a join multiplies source rows. Check the result with validate_record_key()
    #   using config["records"]["key"] before saving.
    # - Compare row counts and target totals before and after each join. Preserve
    #   unmatched rows and report their count and share of the volume.

    # Step 4. Keep one row per source record, including the key columns.
    # - Do not aggregate. It removes the key, so duplicates can no longer be found, and
    #   the lost detail can only be recovered by extracting again.
    # - If the result is too large, drop unused columns first. If that is not enough,
    #   stop and ask the user how to split it.

    # Step 5. Save to CONFIG.parent / config["paths"]["extracted"].
    # - Prefer Parquet. CSV loses the types, so codes and dates must be converted again.
    # - Save only after every check above has passed. A file left by a failed run would be
    #   read by load() as if it were complete.
    # - Print the number of saved rows, to compare with the source.
    raise NotImplementedError("Implement extract() by following LOADER_GUIDE.md")


def load(config: dict) -> pd.DataFrame:
    """Return the table saved by :func:`extract`.

    Args:
        config: Parsed content of config.toml.

    Returns:
        One row per source record, with every column named in
        ``config["records"]["key"]`` and ``config["schema"]``. The time column is a
        datetime, the target is numeric and codes are strings.
    """
    # Step 1. Read CONFIG.parent / config["paths"]["extracted"], never the source itself.
    # - For CSV, specify code columns as strings, the saved file's null markers and
    #   its date format. The saved format may differ from the original source.

    # Step 2. Return the table as it was saved.
    # - Combine all parts without aggregating, even by day. check_loader.py needs the
    #   original rows and key to check for duplicates before build_panel sums them.
    # - Report check_loader.py errors to the user. Dropping rows or filling gaps
    #   to pass the check can change the totals or hide missing data.
    raise NotImplementedError("Implement load() by following LOADER_GUIDE.md")


if __name__ == "__main__":
    extract(tomllib.loads(CONFIG.read_text(encoding="utf-8")))
