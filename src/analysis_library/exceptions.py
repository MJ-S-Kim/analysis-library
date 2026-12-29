"""Exceptions raised at the public API boundary."""


class AnalysisLibraryError(Exception):
    """Base class for every error raised by this package."""


class InvalidInputError(AnalysisLibraryError, ValueError):
    """Input data or parameters violate the documented contract."""


class InsufficientHistoryError(AnalysisLibraryError, ValueError):
    """There are too few periods to build a single backtest split."""
