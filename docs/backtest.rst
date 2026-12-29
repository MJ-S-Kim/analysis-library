Backtest
========

.. currentmodule:: shipcast.backtest

Running a backtest
------------------

.. autofunction:: run_backtest

.. autofunction:: score

Describing plans and models
---------------------------

The panel itself is described by :class:`shipcast.PanelSchema`.

.. autoclass:: PlanSource

.. autodata:: shipcast.backtest.schema.Forecaster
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
