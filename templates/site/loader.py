"""Site-specific loader. Copy this folder outside the repository, then implement it.

Read LOADER_GUIDE.md first. Only this file and config.toml know what the source
looks like; the shipcast package never does.
"""

import tomllib
from pathlib import Path

import pandas as pd

CONFIG = Path(__file__).with_name("config.toml")


def extract(config: dict) -> None:
    """Read the source, reduce it and save the result to ``config["paths"]["extracted"]``.

    Run ``python loader.py`` after changing the source, extraction settings or
    extraction logic. Changing the panel frequency alone does not require it.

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


if __name__ == "__main__":
    extract(tomllib.loads(CONFIG.read_text(encoding="utf-8")))
