"""
app/insurance/queries.py
─────────────────────────
ALL SQL for the Insurance page lives here. Edit queries in this file; the
routes (app/api/routes/insurance.py) and exports (app/insurance/export.py)
only call them.

Dates (cash-flow reporting):
  claim submissions    EClaim_Submission.TransactionDate
  resubmissions        EClaim_Resubmission.TransactionDate
  remittance           Remittance.TransactionDate
  billed amount        ServiceBill.BillDate  (NetAmount)

Branch: every query filters on its OWN table's BranchId (submission, resubmission,
remittance, bill) — the same rule as the rest of the app.

Lines marked  -- REVIEW  are assumptions worth checking against your data.

How the pieces fit:
  SOURCES     one row per claim / bill / remittance line, with the SAME columns
              (dt, claim_id, branch_id, company_id, doctor_id, department, amount, …)
              so every chart, filter and table can use any of them.
  METRICS     what the trend chart can plot: a source + an aggregate.
  DIMENSIONS  filters and "break down by" options (columns of the sources).
  KPI_*       the KPI cards.
"""

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

# A remittance line is DENIED when it carries a denial code.            -- REVIEW
DENIED_SQL = "CASE WHEN NULLIF(LTRIM(RTRIM({r}.DenialCode)), '') IS NULL THEN 0 ELSE 1 END"

# Remittance.Net is stored as text: convert safely (bad values count as 0).
NET_SQL = "ISNULL(TRY_CAST({r}.Net AS decimal(18, 2)), 0)"

# ── Speed ─────────────────────────────────────────────────────────────────────
# Every source below is a plain SELECT (no GROUP BY / ROW_NUMBER), so the date
# range in the outer query is applied to the base table FIRST and only the rows in
# range are joined. Lookups go per row through indexes — run
# scripts/sql/004_insurance_indexes.sql once, it is what makes these fast.

# Payer share (amount claimed from the insurer) of ONE bill (alias sb): an index
# seek on ServiceBillDetails.BillId per bill, instead of summing the whole table.
PAYER_SHARE = """OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
             FROM dbo.ServiceBillDetails d
             WHERE d.BillId = sb.Id AND d.Active = 1) bd"""

# The first (active) submission of a claim: no earlier one exists.
FIRST_SUBMISSION = """NOT EXISTS (SELECT 1 FROM dbo.EClaim_Submission p
                  WHERE p.ClaimId = {x}.ClaimId AND p.Active = 1
                    AND (p.TransactionDate < {x}.TransactionDate
                         OR (p.TransactionDate = {x}.TransactionDate AND p.Id < {x}.Id)))"""

# ── Sources ───────────────────────────────────────────────────────────────────
# Every source returns: dt, claim_id, branch_id, company_id, doctor_id, department,
# amount, patient_id, denied, denial_code, denial_reason, service_code, settlement_date

# A claim counts once, on its FIRST submission (resubmissions are tracked separately).
SUBMISSIONS = f"""
SELECT x.TransactionDate AS dt, x.ClaimId AS claim_id, x.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.EClaim_Submission x
LEFT JOIN dbo.ServiceBill sb ON sb.Id = x.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
{PAYER_SHARE}
WHERE x.Active = 1
  AND {FIRST_SUBMISSION.format(x="x")}"""

RESUBMISSIONS = f"""
SELECT ecr.TransactionDate AS dt, ecr.ClaimId AS claim_id, ecr.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.EClaim_Resubmission ecr
LEFT JOIN dbo.ServiceBill sb ON sb.Id = ecr.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
{PAYER_SHARE}
WHERE ecr.Active = 1"""

# Insurance bills only (bills with an insurance company).               -- REVIEW
# Remove "AND sb.InsuranceCompanyId IS NOT NULL" to include cash bills too.
BILLS = """
SELECT sb.BillDate AS dt, CAST(sb.Id AS varchar(50)) AS claim_id, sb.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(sb.NetAmount, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.ServiceBill sb
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
WHERE sb.Active = 1 AND sb.InsuranceCompanyId IS NOT NULL"""

# One row per remittance LINE (activity). Remittance.RemittanceId = the claim's ClaimId.
# Company / clinician / denial names come from small lookup lists with one row per
# code (so a repeated code or licence can never count a line twice), hash-joined once
# instead of searched line by line.
COMPANY_BY_CODE = """(SELECT Code, MIN(Id) AS Id FROM dbo.InsuranceCompany
       WHERE Code IS NOT NULL GROUP BY Code)"""
CLINICIAN_BY_LICENSE = """(SELECT ClinicianLicense, MIN(Id) AS Id FROM dbo.Employee
       WHERE NULLIF(LTRIM(RTRIM(ClinicianLicense)), '') IS NOT NULL GROUP BY ClinicianLicense)"""
DENIAL_BY_CODE = """(SELECT DenialCode, MIN(DenialDescription) AS DenialDescription FROM dbo.DenialMaster
       GROUP BY DenialCode)"""

REMITTANCE = f"""
SELECT r.TransactionDate AS dt, r.RemittanceId AS claim_id, r.BranchId AS branch_id,
       ic.Id AS company_id, e.Id AS doctor_id, e.Department AS department,
       {NET_SQL.format(r="r")} AS amount, CAST(NULL AS int) AS patient_id,
       {DENIED_SQL.format(r="r")} AS denied, r.DenialCode AS denial_code,
       dm.DenialDescription AS denial_reason, r.Code AS service_code, r.SettlementDate AS settlement_date
FROM dbo.Remittance r
LEFT JOIN {COMPANY_BY_CODE} ic ON ic.Code = r.SenderId
LEFT JOIN {CLINICIAN_BY_LICENSE} el ON el.ClinicianLicense = r.ClinicianLicense
LEFT JOIN dbo.Employee e ON e.Id = el.Id
LEFT JOIN {DENIAL_BY_CODE} dm ON dm.DenialCode = r.DenialCode"""

SOURCES: Dict[str, str] = {
    "submissions": SUBMISSIONS,
    "resubmissions": RESUBMISSIONS,
    "bills": BILLS,
    "remittance": REMITTANCE,
}


# Remittance lines where amount counts ONLY for claims accepted at their latest
# remittance in the range (same rule as the "Received Amount" KPI card).
REMITTANCE_RECEIVED = f"""
SELECT t.dt, t.claim_id, t.branch_id, t.company_id, t.doctor_id, t.department,
       CASE WHEN t.n_denied_last = 0 THEN t.amount ELSE 0 END AS amount,
       t.patient_id, t.denied, t.denial_code, t.denial_reason,
       t.service_code, t.settlement_date
FROM (
    SELECT q.*,
           SUM(CASE WHEN q.dt = q.last_dt THEN q.denied ELSE 0 END)
               OVER (PARTITION BY q.claim_id) AS n_denied_last
    FROM (
        SELECT x.*, MAX(x.dt) OVER (PARTITION BY x.claim_id) AS last_dt
        FROM ({REMITTANCE}
        ) x
        WHERE x.dt >= :date_from AND x.dt < :date_to
    ) q
) t"""

SOURCES["remittance_received"] = REMITTANCE_RECEIVED



# Joins for names, applied OUTSIDE a source (alias `s`).
LABEL_JOINS: Dict[str, str] = {
    "company": "LEFT JOIN dbo.InsuranceCompany dic ON dic.Id = s.company_id",
    "doctor": "LEFT JOIN dbo.Employee de ON de.Id = s.doctor_id",
    "patient": "LEFT JOIN dbo.Patient dp ON dp.Id = s.patient_id",
    "branch": "LEFT JOIN dbo.BranchMaster dbr ON dbr.BranchId = s.branch_id",
}


# ── Trend-chart metrics ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class Metric:
    label: str
    format: str                 # number | currency
    source: str                 # key of SOURCES
    agg: str                    # aggregate over the source rows (alias s)
    date_label: str             # what the dates mean, shown under the chart
    list_where: str = ""        # extra condition for the drill-down list
    better: str = "higher"      # colour of changes: "higher" or "lower" is good


METRICS: Dict[str, Metric] = {
    "claims_submitted": Metric("Claims submitted", "number", "submissions",
                               "COUNT(DISTINCT s.claim_id)", "Claim submission date"),
    "claimed_amount": Metric("Claimed amount", "currency", "submissions",
                             "SUM(s.amount)", "Claim submission date"),
    "billed_amount": Metric("Billed amount", "currency", "bills",
                            "SUM(s.amount)", "Bill date"),
    "resubmitted_claims": Metric("Resubmitted claims", "number", "resubmissions",
                                 "COUNT(DISTINCT s.claim_id)", "Resubmission date", better="lower"),
    "remitted_claims": Metric("Claims remitted", "number", "remittance",
                              "COUNT(DISTINCT s.claim_id)", "Remittance date"),
    "received_amount": Metric("Received amount", "currency", "remittance",
                        "SUM(CASE WHEN s.denied = 0 THEN s.amount ELSE 0 END)", "Remittance date"),
    "denied_claims": Metric("Claims with denials", "number", "remittance",
                            "COUNT(DISTINCT CASE WHEN s.denied = 1 THEN s.claim_id END)", "Remittance date",
                            list_where="s.denied = 1", better="lower"),
    "denied_amount": Metric("Denied amount", "currency", "remittance",
                            "SUM(CASE WHEN s.denied = 1 THEN s.amount ELSE 0 END)", "Remittance date",
                            list_where="s.denied = 1", better="lower"),                            
}
DEFAULT_METRIC = "claims_submitted"


# ── Filters / breakdowns ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Dimension:
    label: str
    value_sql: str
    label_sql: Optional[str] = None
    joins: Tuple[str, ...] = ()
    filter: bool = True
    breakdown: bool = True
    all_branches_only: bool = False
    # Options for the filter dropdown. {branch} → "AND <alias>.BranchId = :branch_id" or "".
    options_sql: str = ""

    @property
    def label_expr(self) -> str:
        return self.label_sql or self.value_sql


DIMENSIONS: Dict[str, Dimension] = {
    "branch": Dimension(
        label="Branch", value_sql="s.branch_id", label_sql="dbr.BranchName", joins=("branch",),
        filter=False, all_branches_only=True,
    ),
    "company": Dimension(
        label="Insurance Company", value_sql="s.company_id", label_sql="dic.Name", joins=("company",),
        options_sql="""
SELECT ic.Id AS value, ic.Name AS label
FROM dbo.InsuranceCompany ic
WHERE ic.Active = 1 OR EXISTS (SELECT 1 FROM dbo.ServiceBill sb
                               WHERE sb.InsuranceCompanyId = ic.Id {branch_sb})""",
    ),
    "doctor": Dimension(
        label="Doctor", value_sql="s.doctor_id", label_sql="de.Name", joins=("doctor",),
        options_sql="""
SELECT sb.DoctorId AS value, MAX(e.Name) AS label
FROM dbo.ServiceBill sb
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
WHERE sb.InsuranceCompanyId IS NOT NULL AND sb.DoctorId IS NOT NULL {branch_sb}
GROUP BY sb.DoctorId""",
    ),
    "department": Dimension(
        label="Department", value_sql="s.department",
        options_sql="""
SELECT DISTINCT e.Department AS value, e.Department AS label
FROM dbo.ServiceBill sb
JOIN dbo.Employee e ON e.Id = sb.DoctorId
WHERE sb.InsuranceCompanyId IS NOT NULL AND e.Department IS NOT NULL {branch_sb}""",
    ),
}

# Columns of the drill-down list (deepest level): (key, header, SQL over alias s + LABEL_JOINS).
LIST_COLUMNS: Dict[str, list] = {
    "default": [
        ("claim_id", "Claim ID", "s.claim_id"),
        ("date", "Date", "s.dt"),
        ("branch", "Branch", "dbr.BranchName"),
        ("company", "Insurance Company", "dic.Name"),
        ("patient", "Patient", "dp.Name"),
        ("doctor", "Doctor", "de.Name"),
        ("department", "Department", "s.department"),
        ("amount", "Amount (AED)", "s.amount"),
    ],
    "bills": [
        ("claim_id", "Bill #", "s.claim_id"),
        ("date", "Bill Date", "s.dt"),
        ("branch", "Branch", "dbr.BranchName"),
        ("company", "Insurance Company", "dic.Name"),
        ("patient", "Patient", "dp.Name"),
        ("doctor", "Doctor", "de.Name"),
        ("department", "Department", "s.department"),
        ("amount", "Net Amount (AED)", "s.amount"),
    ],
    "remittance": [
        ("claim_id", "Claim ID", "s.claim_id"),
        ("date", "Remittance Date", "s.dt"),
        ("settlement_date", "Settlement Date", "s.settlement_date"),
        ("branch", "Branch", "dbr.BranchName"),
        ("company", "Insurance Company", "dic.Name"),
        ("doctor", "Clinician", "de.Name"),
        ("service_code", "Service Code", "s.service_code"),
        ("amount", "Net Paid (AED)", "s.amount"),
        ("denial_code", "Denial Code", "s.denial_code"),
        ("denial_reason", "Denial Reason", "s.denial_reason"),
    ],
}
LIST_LABEL_JOINS = ("branch", "company", "patient", "doctor")

NULL_TOKEN = "__null__"
NULL_LABEL = "Not specified"


# ── KPI cards ─────────────────────────────────────────────────────────────────
# Simple counts/sums run once for both ranges with conditional aggregation:
#   current = [:cur_from, :cur_to), previous = [:prev_from, :prev_to)
# {branch} → "AND s.branch_id = :branch_id" (or "" for all branches)

def _both(col: str) -> str:
    return (f"(({col} >= :cur_from AND {col} < :cur_to) "
            f"OR ({col} >= :prev_from AND {col} < :prev_to))")


CUR = "s.dt >= :cur_from AND s.dt < :cur_to"
PREV = "s.dt >= :prev_from AND s.dt < :prev_to"

KPI_SUBMISSIONS = f"""
SELECT COUNT(DISTINCT CASE WHEN {CUR}  THEN s.claim_id END) AS claims_submitted_cur,
       COUNT(DISTINCT CASE WHEN {PREV} THEN s.claim_id END) AS claims_submitted_prev,
       SUM(CASE WHEN {CUR}  THEN s.amount ELSE 0 END)      AS claimed_amount_cur,
       SUM(CASE WHEN {PREV} THEN s.amount ELSE 0 END)      AS claimed_amount_prev
FROM ({SUBMISSIONS}
) s
WHERE {_both("s.dt")} {{branch}}"""

KPI_BILLS = f"""
SELECT SUM(CASE WHEN {CUR}  THEN s.amount ELSE 0 END) AS billed_amount_cur,
       SUM(CASE WHEN {PREV} THEN s.amount ELSE 0 END) AS billed_amount_prev
FROM ({BILLS}
) s
WHERE {_both("s.dt")} {{branch}}"""

KPI_RESUBMISSIONS = f"""
SELECT COUNT(DISTINCT CASE WHEN {CUR}  THEN s.claim_id END) AS resubmitted_claims_cur,
       COUNT(DISTINCT CASE WHEN {PREV} THEN s.claim_id END) AS resubmitted_claims_prev
FROM ({RESUBMISSIONS}
) s
WHERE {_both("s.dt")} {{branch}}"""

# Claims REMITTED in the range (run once per range with :date_from / :date_to).
# A claim's outcome = its latest remittance in the range:
#   accepted  no line denied      rejected  every line denied      partial  some lines denied
# First pass = accepted, never resubmitted, and no earlier remittance for the claim.
# Denied amount = what was claimed (payer share) minus what was paid, on claims with denials.  -- REVIEW
# {branch_r} → "AND r.BranchId = :branch_id"
KPI_CLAIM_OUTCOMES = f"""
WITH lines AS (
    -- Remittance lines in the range, read ONCE; last_dt = the claim's latest remittance in the range.
    SELECT r.RemittanceId AS claim_id, r.TransactionDate AS dt,
    CASE WHEN {DENIED_SQL.format(r="r")} = 0 THEN {NET_SQL.format(r="r")} ELSE 0 END AS paid,
           {NET_SQL.format(r="r")} AS net, {DENIED_SQL.format(r="r")} AS denied,
           MAX(r.TransactionDate) OVER (PARTITION BY r.RemittanceId) AS last_dt,
    CASE WHEN {DENIED_SQL.format(r="r")} = 1 THEN {NET_SQL.format(r="r")} ELSE 0 END AS denied_net       
    FROM dbo.Remittance r
    WHERE r.TransactionDate >= :date_from AND r.TransactionDate < :date_to {{branch_r}}
),
outcome AS (
    SELECT claim_id, MAX(last_dt) AS last_dt, SUM(paid) AS received,
           SUM(CASE WHEN dt = last_dt THEN 1 ELSE 0 END) AS n_lines,
           SUM(CASE WHEN dt = last_dt THEN denied ELSE 0 END) AS n_denied,
           SUM(denied_net) AS denied_net
    FROM lines
    GROUP BY claim_id
),
claimed AS (
    -- Payer share of each remitted claim's first submitted bill (only these claims are looked up).
    SELECT o.claim_id, ISNULL(bd.payer_share, 0) AS amount
    FROM outcome o
    OUTER APPLY (SELECT TOP 1 x.ServiceBillId FROM dbo.EClaim_Submission x
                 WHERE x.ClaimId = o.claim_id AND x.Active = 1
                 ORDER BY x.TransactionDate, x.Id) fs
    LEFT JOIN dbo.ServiceBill sb ON sb.Id = fs.ServiceBillId
    {PAYER_SHARE}
),
flagged AS (
    -- (SQL Server does not allow EXISTS inside SUM, so the flag is worked out here)
    SELECT o.*,
           CASE WHEN o.n_denied = 0
                 AND NOT EXISTS (SELECT 1 FROM dbo.EClaim_Resubmission ecr
                                 WHERE ecr.ClaimId = o.claim_id AND ecr.Active = 1)
                 AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r2
                                 WHERE r2.RemittanceId = o.claim_id AND r2.TransactionDate < o.last_dt)
                THEN 1 ELSE 0 END AS first_pass
    FROM outcome o
)
SELECT COUNT(*) AS processed,
       SUM(CASE WHEN o.n_denied = 0 THEN 1 ELSE 0 END) AS accepted,
       SUM(CASE WHEN o.n_denied = o.n_lines THEN 1 ELSE 0 END) AS rejected,
       SUM(CASE WHEN o.n_denied > 0 AND o.n_denied < o.n_lines THEN 1 ELSE 0 END) AS partial,
       SUM(o.first_pass) AS first_pass,
       SUM(o.received) AS received,
       SUM(ISNULL(c.amount, 0)) AS claimed_processed,
       SUM(o.denied_net) AS denied_amount
FROM flagged o
LEFT JOIN claimed c ON c.claim_id = o.claim_id"""

# Claims SUBMITTED in the range with no remittance by the end of the range.
KPI_PENDING = f"""
WITH unremitted AS (
    -- Claims submitted in the range with no remittance before the end date.
    SELECT COUNT(*) AS pending_claims,
           SUM(ISNULL(s.amount, 0)) AS unremitted_amount
    FROM ({SUBMISSIONS}
    ) s
    WHERE s.dt >= :date_from AND s.dt < :date_to {{branch}}
      AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                      WHERE r.RemittanceId = s.claim_id
                        AND r.TransactionDate < :date_to)
),
denied AS (
    -- Denied lines remitted in the range (same rule as the Denied Amount card).
    SELECT SUM(s.amount) AS denied_amount
    FROM ({REMITTANCE}
    ) s
    WHERE s.dt >= :date_from AND s.dt < :date_to {{branch}}
      AND s.denied = 1
)
SELECT u.pending_claims AS pending,
       ISNULL(u.unremitted_amount, 0) + ISNULL(d.denied_amount, 0) AS pending_amount
FROM unremitted u
CROSS JOIN denied d"""

# (key, label, format, description, better) — card order.
KPI_DEFINITIONS = [
    ("claims_submitted", "Total Claims Submitted", "number",
     "Claims first submitted in the period (submission date)", "higher"),
    ("billed_amount", "Total Billed Amount", "currency",
     "Net amount of insurance bills (bill date)", "higher"),
     ("received_amount", "Received Amount", "currency",
          "Net paid by insurers in remittances in the period", "higher"),
    ("accepted_claims", "Accepted Claims", "number",
     "Claims remitted in the period with no denied line", "higher"),
    ("rejected_claims", "Rejected Claims", "number",
     "Claims remitted in the period with every line denied", "lower"),
    ("pending_claims", "Pending Claims", "number",
     "Claims submitted in the period with no remittance by the end date", "lower"),
    ("resubmitted_claims", "Resubmitted Claims", "number",
     "Claims resubmitted in the period (resubmission date)", "lower"),
    ("first_pass_rate", "First-Pass Acceptance Rate", "percent",
     "Remitted claims fully accepted the first time, never resubmitted", "higher"),
    ("claimed_amount", "Claimed Amount", "currency",
     "Payer share of claims submitted in the period", "higher"),
    ("denied_amount", "Denied Amount", "currency",
     "Claims remitted with denials in the period", "lower"),
    
    ("outstanding_amount", "Outstanding Amount", "currency",
     "Payer share of the unsubmitted claims and denied claims", "lower"),
]


# ── Insurance company performance ─────────────────────────────────────────────
# {where} is the shared filter (alias s): date range + branch + filters.
# Companies are keyed by ISNULL(company_id, -1) so "no company" still lines up.
COMPANY_PERFORMANCE = f"""
WITH sub AS (
    SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(DISTINCT s.claim_id) AS claims_submitted,
           SUM(s.amount) AS claimed_amount
    FROM ({SUBMISSIONS}
    ) s
    WHERE {{where}}
    GROUP BY ISNULL(s.company_id, -1)
),
res AS (
    SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(DISTINCT s.claim_id) AS resubmitted_claims
    FROM ({RESUBMISSIONS}
    ) s
    WHERE {{where}}
    GROUP BY ISNULL(s.company_id, -1)
),
rem_claims AS (
    -- Remittance lines in the range, read ONCE and rolled up per claim.
    SELECT s.claim_id, MAX(s.company_id) AS company_id, SUM(CASE WHEN s.denied = 0 THEN s.amount ELSE 0 END) AS received,
           MAX(s.denied) AS any_denied, MIN(s.dt) AS first_remittance
    FROM ({REMITTANCE}
    ) s
    WHERE {{where}}
    GROUP BY s.claim_id
),
rem AS (
    SELECT ISNULL(company_id, -1) AS company_id, COUNT(*) AS remitted_claims,
           SUM(any_denied) AS denied_claims, SUM(received) AS received_amount
    FROM rem_claims
    GROUP BY ISNULL(company_id, -1)
),
pend AS (
    SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(*) AS pending_claims, SUM(s.amount) AS pending_amount
    FROM ({SUBMISSIONS}
    ) s
    WHERE {{where}}
      AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                      WHERE r.RemittanceId = s.claim_id AND r.TransactionDate < :date_to)
    GROUP BY ISNULL(s.company_id, -1)
),
tat AS (
    -- Days from first submission to first remittance, for claims remitted in the period.
    -- (only the remitted claims' submission dates are looked up)
    SELECT ISNULL(x.company_id, -1) AS company_id,
           AVG(CAST(DATEDIFF(day, fs.first_submitted, x.first_remittance) AS float)) AS avg_days_to_remittance
    FROM rem_claims x
    CROSS APPLY (SELECT MIN(p.TransactionDate) AS first_submitted FROM dbo.EClaim_Submission p
                 WHERE p.ClaimId = x.claim_id AND p.Active = 1) fs
    WHERE fs.first_submitted IS NOT NULL
    GROUP BY ISNULL(x.company_id, -1)
),
k AS (
    SELECT company_id FROM sub UNION SELECT company_id FROM res
    UNION SELECT company_id FROM rem UNION SELECT company_id FROM pend
)
SELECT k.company_id, ic.Name AS company,
       ISNULL(sub.claims_submitted, 0) AS claims_submitted, ISNULL(sub.claimed_amount, 0) AS claimed_amount,
       ISNULL(rem.remitted_claims, 0) AS remitted_claims, ISNULL(rem.received_amount, 0) AS received_amount,
       ISNULL(rem.denied_claims, 0) AS denied_claims, ISNULL(res.resubmitted_claims, 0) AS resubmitted_claims,
       ISNULL(pend.pending_claims, 0) AS pending_claims, ISNULL(pend.pending_amount, 0) AS pending_amount,
       tat.avg_days_to_remittance
FROM k
LEFT JOIN dbo.InsuranceCompany ic ON ic.Id = k.company_id
LEFT JOIN sub ON sub.company_id = k.company_id
LEFT JOIN res ON res.company_id = k.company_id
LEFT JOIN rem ON rem.company_id = k.company_id
LEFT JOIN pend ON pend.company_id = k.company_id
LEFT JOIN tat ON tat.company_id = k.company_id"""
