Backtest
========

.. currentmodule:: analysis_library.backtest

Running a backtest
------------------

.. autofunction:: run_backtest

.. autofunction:: score

Describing plans and models
---------------------------

The panel itself is described by :class:`analysis_library.PanelSchema`.

.. autoclass:: PlanSource

.. autodata:: analysis_library.backtest.schema.Forecaster
   :no-value:

Baselines
---------

.. autofunction:: naive

.. autofunction:: seasonal_naive

.. autofunction:: from_column

Building blocks
---------------

.. autofunction:: rolling_origin_splits

.. autoclass:: Split
   :members: origin

.. autofunction:: select_snapshot
