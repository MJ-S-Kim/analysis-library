"""Site-specific loader. Copy this folder outside the repository, then implement it.

Read LOADER_GUIDE.md first. Only this file and config.toml know what the source
looks like; the shipcast package never does.
"""

import pandas as pd


def extract(config: dict) -> None:
    """Read the source, reduce it and save the result to ``config["paths"]["extracted"]``.

    This is the slow step. Run it only when the source changes.

    Must:
        - Read only the needed columns and dates, in parts if the source is large.
        - Keep the finest level of detail that may be needed later.
        - Report row counts and target totals before and after every join and
          aggregation.

    Must not:
        - Drop, fill or correct values without reporting them first.
        - Contain paths, credentials, column names or codes. Put them in the
          configuration, and credentials in environment variables.

    Args:
        config: Parsed content of config.toml.
    """
    raise NotImplementedError("Implement extract() by following LOADER_GUIDE.md")


def load(config: dict) -> pd.DataFrame:
    """Return the table saved by :func:`extract`.

    Args:
        config: Parsed content of config.toml.

    Returns:
        One table containing every column named in ``config["schema"]``. The time
        column is a datetime, the target is numeric and codes are strings.
    """
    raise NotImplementedError("Implement load() by following LOADER_GUIDE.md")
