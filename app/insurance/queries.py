"""
app/insurance/queries.py
─────────────────────────
WHERE TO FIND THE INSURANCE SQL (this file only gathers the names the routes use):

  KPI cards ...................  app/insurance/kpi_queries.py      one *_KPI query per card + KPI_CARDS
  Claims trend chart ..........  app/insurance/trend_queries.py    one *_TREND entry per metric, filters,
                                                                    drill-down list columns
  Insurance company table .....  app/insurance/company_queries.py  COMPANY_PERFORMANCE_TABLE
                                                                    (→ dbo.usp_Insurance 'company_performance')
  Ask AI ......................  semantic/few_shots/insurance.yaml one template per question (by id)
  Views / stored procedure ....  scripts/sql/005_insurance_SP.sql, scripts/sql/006_insurance_ask_ai_views.sql

Dates (cash-flow reporting): submissions / resubmissions / remittance use their TransactionDate,
billed amount uses ServiceBill.BillDate. Branch: every query filters on its own table's BranchId.
"""

from app.insurance.company_queries import COMPANY_PERFORMANCE_TABLE  # noqa: F401
from app.insurance.kpi_queries import AMOUNT_FLOW, KPI_CARDS, STATUS_DONUT, Kpi  # noqa: F401
from app.insurance.trend_queries import (  # noqa: F401
    DEFAULT_METRIC, DIMENSIONS, LABEL_JOINS, LIST_COLUMNS, LIST_LABEL_JOINS, METRICS, NULL_LABEL,
    NULL_TOKEN, SOURCES, Dimension, Metric, TrendMetric,
)

COMPANY_PERFORMANCE = COMPANY_PERFORMANCE_TABLE     # name used by the routes
