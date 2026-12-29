"""Column roles shared by every module of the package."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PanelSchema:
    """Column roles of a panel with one row per series and period.

    Attributes:
        time: Datetime column holding the period.
        target: Column holding the actual value to analyze or forecast.
        series: Columns that together identify a series, such as product and
            customer group.
        freq: Pandas frequency of ``time``, such as ``"MS"`` or ``"D"``.
        known_future: Columns whose future values are truly known in advance,
            such as calendar attributes. Every other column is withheld from
            ``future``.

    Examples:
        >>> from analysis_library import PanelSchema
        >>> schema = PanelSchema(
        ...     time="month", target="shipped", series=("product", "region"), freq="MS"
        ... )
        >>> schema.keys
        ('product', 'region', 'month')
    """

    time: str
    target: str
    series: tuple[str, ...]
    freq: str
    known_future: tuple[str, ...] = ()

    @property
    def keys(self) -> tuple[str, ...]:
        """Columns that identify a row."""
        return (*self.series, self.time)
