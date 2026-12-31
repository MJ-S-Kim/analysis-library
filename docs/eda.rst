Exploratory analysis
====================

.. currentmodule:: analysis_library.eda

Running everything
------------------

.. autofunction:: run_eda

.. autoclass:: EdaSettings

.. autoclass:: EdaResult

.. autofunction:: write_report

Columns
-------

.. autofunction:: profile_columns

Total over time
---------------

.. autofunction:: total_by_period

.. autofunction:: find_level_shifts

.. autofunction:: decompose

.. autofunction:: component_strength

.. autofunction:: seasonal_strength_limit

.. autofunction:: autocorrelation

Within a month
--------------

.. autofunction:: monthly_pattern

.. autofunction:: month_end_share

Comparing series
----------------

.. autofunction:: classify_demand

.. autofunction:: summarize_demand_types

.. autofunction:: segment_demand

.. autofunction:: compare_demand_levels

.. autofunction:: concentration

.. autofunction:: compare_groups

Plans and drivers
-----------------

.. autofunction:: plan_error

.. autofunction:: lagged_correlation

Charts
------

.. automodule:: analysis_library.eda.plots
   :members:
