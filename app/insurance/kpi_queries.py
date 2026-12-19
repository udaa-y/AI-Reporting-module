"""
app/insurance/kpi_queries.py
─────────────────────────────
KPI CARDS of the Insurance page — ONE named query per card.

Every query:
  * returns ONE row with ONE column named  value
  * covers one date range:   :date_from (inclusive)  →  :date_to (EXCLUSIVE, the day after the end date)
  * is limited to a branch:  :branch_id  (NULL = all branches)
  * is run twice by the route: for the selected range and for the comparison range

They read the views from scripts/sql/005 + 006 (vw_Ins_Submissions, vw_Ins_Resubmissions,
vw_Ins_Bills, vw_Ins_Remittance — latest record of each service line), so the numbers match
the trend chart and Ask AI.

HOW TO ADD A KPI CARD
  1. Write a query below:        MY_NEW_THING_KPI = \"\"\" SELECT ... AS value ... \"\"\"
  2. Add a line to KPI_CARDS:    Kpi("my_new_thing", "My New Thing", "number", MY_NEW_THING_KPI,
                                     "What it means (shown on hover)", better="higher"),
     format = number | currency | percent;  better = which direction is good (colours the change)
  3. Optional: an icon for the key in frontend/src/components/kpi/KpiCard.jsx (ICONS).
  The card appears in the order of KPI_CARDS. No other code changes are needed.
"""

from dataclasses import dataclass
from typing import List

BRANCH = "(:branch_id IS NULL OR {alias}.branch_id = :branch_id)"


def _b(alias: str) -> str:
    return BRANCH.format(alias=alias)


# ── Submissions (claim submission date) ──────────────────────────────────────

TOTAL_CLAIMS_SUBMITTED_KPI = f"""
SELECT COUNT(DISTINCT s.claim_id) AS value
FROM dbo.vw_Ins_Submissions s
WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
OPTION (RECOMPILE)"""

# Payer share of the claims submitted in the period.
CLAIMED_AMOUNT_KPI = f"""
SELECT ISNULL(SUM(s.amount), 0) AS value
FROM dbo.vw_Ins_Submissions s
WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
OPTION (RECOMPILE)"""

# Claims submitted in the period with no remittance at all before the end date.
PENDING_CLAIMS_KPI = f"""
SELECT COUNT(*) AS value
FROM dbo.vw_Ins_Submissions s
WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
  AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                  WHERE r.RemittanceId = s.claim_id AND r.TransactionDate < :date_to)
OPTION (RECOMPILE)"""

# Payer share of those pending claims + Net of the denied lines remitted in the period.
OUTSTANDING_AMOUNT_KPI = f"""
SELECT ISNULL((SELECT SUM(s.amount)
               FROM dbo.vw_Ins_Submissions s
               WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
                 AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                                 WHERE r.RemittanceId = s.claim_id AND r.TransactionDate < :date_to)), 0)
     + ISNULL((SELECT SUM(d.amount)
               FROM dbo.vw_Ins_Remittance d
               WHERE d.dt >= :date_from AND d.dt < :date_to AND {_b("d")} AND d.denied = 1), 0) AS value
OPTION (RECOMPILE)"""

# Claims SUBMITTED in the period → what insurers have paid for them so far (any remittance
# date up to today; paid = latest record of each service line has no denial code).
RECEIVED_FOR_SUBMITTED_CLAIMS_KPI = f"""
SELECT ISNULL(SUM(r.amount), 0) AS value
FROM dbo.vw_Ins_Submissions s
JOIN dbo.vw_Ins_Remittance r ON r.claim_id = s.claim_id AND r.denied = 0
WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
OPTION (RECOMPILE)"""

# …and how many of those claims have received at least one payment.
PAID_SUBMITTED_CLAIMS_KPI = f"""
SELECT COUNT(DISTINCT s.claim_id) AS value
FROM dbo.vw_Ins_Submissions s
JOIN dbo.vw_Ins_Remittance r ON r.claim_id = s.claim_id AND r.denied = 0
WHERE s.dt >= :date_from AND s.dt < :date_to AND {_b("s")}
OPTION (RECOMPILE)"""

# ── Bills (bill date) ─────────────────────────────────────────────────────────

TOTAL_BILLED_AMOUNT_KPI = f"""
SELECT ISNULL(SUM(b.amount), 0) AS value
FROM dbo.vw_Ins_Bills b
WHERE b.dt >= :date_from AND b.dt < :date_to AND {_b("b")}
OPTION (RECOMPILE)"""

# ── Resubmissions (resubmission date) ────────────────────────────────────────

RESUBMITTED_CLAIMS_KPI = f"""
SELECT COUNT(DISTINCT x.claim_id) AS value
FROM dbo.vw_Ins_Resubmissions x
WHERE x.dt >= :date_from AND x.dt < :date_to AND {_b("x")}
OPTION (RECOMPILE)"""

# ── Remittance (remittance date; latest record of each service line) ─────────

# Paid by insurers in the period (lines without a denial code).
RECEIVED_AMOUNT_KPI = f"""
SELECT ISNULL(SUM(r.amount), 0) AS value
FROM dbo.vw_Ins_Remittance r
WHERE r.dt >= :date_from AND r.dt < :date_to AND {_b("r")} AND r.denied = 0
OPTION (RECOMPILE)"""

# Net of the lines denied in the period.
DENIED_AMOUNT_KPI = f"""
SELECT ISNULL(SUM(r.amount), 0) AS value
FROM dbo.vw_Ins_Remittance r
WHERE r.dt >= :date_from AND r.dt < :date_to AND {_b("r")} AND r.denied = 1
OPTION (RECOMPILE)"""

# Claim outcome of the claims remitted in the period (per claim, its lines remitted in the period):
#   accepted = no line denied · rejected = every line denied · partially paid = some lines denied
_CLAIM_OUTCOME = f"""
SELECT r.claim_id, COUNT(*) AS n_lines, SUM(r.denied) AS n_denied
FROM dbo.vw_Ins_Remittance r
WHERE r.dt >= :date_from AND r.dt < :date_to AND {_b("r")}
GROUP BY r.claim_id"""

ACCEPTED_CLAIMS_KPI = f"""
SELECT COUNT(*) AS value FROM ({_CLAIM_OUTCOME}) c
WHERE c.n_denied = 0
OPTION (RECOMPILE)"""

REJECTED_CLAIMS_KPI = f"""
SELECT COUNT(*) AS value FROM ({_CLAIM_OUTCOME}) c
WHERE c.n_denied = c.n_lines
OPTION (RECOMPILE)"""

PARTIALLY_PAID_CLAIMS_KPI = f"""
SELECT COUNT(*) AS value FROM ({_CLAIM_OUTCOME}) c
WHERE c.n_denied > 0 AND c.n_denied < c.n_lines
OPTION (RECOMPILE)"""

# Remitted claims fully accepted and never resubmitted ÷ all remitted claims, in %.
# (SQL Server does not allow EXISTS inside SUM, so resubmitted claims are joined instead.)
FIRST_PASS_RATE_KPI = f"""
SELECT CAST(100.0 * SUM(CASE WHEN c.n_denied = 0 AND rs.claim_id IS NULL THEN 1 ELSE 0 END)
            / NULLIF(COUNT(*), 0) AS decimal(6, 1)) AS value
FROM ({_CLAIM_OUTCOME}) c
LEFT JOIN (SELECT DISTINCT ecr.ClaimId AS claim_id
           FROM dbo.EClaim_Resubmission ecr WHERE ecr.Active = 1) rs ON rs.claim_id = c.claim_id
OPTION (RECOMPILE)"""


# ── The cards ─────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Kpi:
    key: str                # card id (also its icon key in KpiCard.jsx)
    label: str
    format: str             # number | currency | percent
    sql: str
    description: str
    better: str = "higher"  # "higher" or "lower" is good
    card: bool = True       # False = computed for the charts only, not shown as a card


# Card order on the page.
KPI_CARDS: List[Kpi] = [
    Kpi("claims_submitted", "Total Claims Submitted", "number", TOTAL_CLAIMS_SUBMITTED_KPI,
        "Claims first submitted in the period (submission date)"),
    Kpi("billed_amount", "Total Billed Amount", "currency", TOTAL_BILLED_AMOUNT_KPI,
        "Net amount of insurance bills (bill date)"),
    Kpi("received_amount", "Received Amount", "currency", RECEIVED_AMOUNT_KPI,
        "Paid by insurers in the period (remittance date), whenever the claim was submitted"),
    Kpi("received_for_submitted_claims", "Received for Claims Submitted", "currency",
        RECEIVED_FOR_SUBMITTED_CLAIMS_KPI,
        "Paid so far for the claims submitted in the period (any remittance date up to today)"),
    Kpi("paid_submitted_claims", "Claims Paid (of Submitted)", "number", PAID_SUBMITTED_CLAIMS_KPI,
        "Claims submitted in the period that have received at least one payment so far"),
    Kpi("accepted_claims", "Accepted Claims", "number", ACCEPTED_CLAIMS_KPI,
        "Claims remitted in the period with no denied line"),
    Kpi("rejected_claims", "Rejected Claims", "number", REJECTED_CLAIMS_KPI,
        "Claims remitted in the period with every line denied", better="lower"),
    Kpi("pending_claims", "Pending Claims", "number", PENDING_CLAIMS_KPI,
        "Claims submitted in the period with no remittance by the end date", better="lower"),
    Kpi("resubmitted_claims", "Resubmitted Claims", "number", RESUBMITTED_CLAIMS_KPI,
        "Claims resubmitted in the period (resubmission date)", better="lower"),
    Kpi("first_pass_rate", "First-Pass Acceptance Rate", "percent", FIRST_PASS_RATE_KPI,
        "Remitted claims fully accepted the first time, never resubmitted"),
    Kpi("claimed_amount", "Claimed Amount", "currency", CLAIMED_AMOUNT_KPI,
        "Payer share of claims submitted in the period"),
    Kpi("denied_amount", "Denied Amount", "currency", DENIED_AMOUNT_KPI,
        "Net of the lines denied in remittances in the period", better="lower"),
    Kpi("outstanding_amount", "Outstanding Amount", "currency", OUTSTANDING_AMOUNT_KPI,
        "Payer share of pending claims + denied lines remitted in the period", better="lower"),
    # Not a card: used by the Claim status donut.
    Kpi("partial_claims", "Partially Paid Claims", "number", PARTIALLY_PAID_CLAIMS_KPI,
        "Claims remitted in the period with some lines denied", card=False),
]

# Claim status donut and Amount flow bars: (KPI key, label).
STATUS_DONUT = [("accepted_claims", "Accepted"), ("partial_claims", "Partially paid"),
                ("rejected_claims", "Rejected"), ("pending_claims", "Pending")]
AMOUNT_FLOW = [("billed_amount", "Billed"), ("claimed_amount", "Claimed"), ("received_amount", "Received"),
               ("denied_amount", "Denied"), ("outstanding_amount", "Outstanding")]
