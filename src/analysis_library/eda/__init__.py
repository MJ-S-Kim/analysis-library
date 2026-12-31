"""Exploratory analyses that lead to modeling decisions."""

from analysis_library.eda.month_end import month_end_share, monthly_pattern
from analysis_library.eda.profile import profile_columns
from analysis_library.eda.relation import lagged_correlation, plan_error
from analysis_library.eda.report import write_report
from analysis_library.eda.runner import EdaResult, EdaSettings, run_eda
from analysis_library.eda.series import (
    classify_demand,
    compare_demand_levels,
    compare_groups,
    concentration,
    segment_demand,
    summarize_demand_types,
)
from analysis_library.eda.trend import (
    autocorrelation,
    component_strength,
    decompose,
    find_level_shifts,
    seasonal_strength_limit,
    total_by_period,
)

__all__ = [
    "EdaResult",
    "EdaSettings",
    "autocorrelation",
    "classify_demand",
    "compare_demand_levels",
    "compare_groups",
    "component_strength",
    "concentration",
    "decompose",
    "find_level_shifts",
    "lagged_correlation",
    "month_end_share",
    "monthly_pattern",
    "plan_error",
    "profile_columns",
    "run_eda",
    "seasonal_strength_limit",
    "segment_demand",
    "summarize_demand_types",
    "total_by_period",
    "write_report",
]
