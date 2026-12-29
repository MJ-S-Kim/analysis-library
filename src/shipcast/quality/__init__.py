"""Data quality checks that report problems without changing the data."""

from shipcast.quality.record_key import summarize_duplicates, validate_record_key

__all__ = ["summarize_duplicates", "validate_record_key"]
