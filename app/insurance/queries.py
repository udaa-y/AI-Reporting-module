"""
app/insurance/queries.py
─────────────────────────
Insurance page SQL.

  * KPI cards and company performance  → stored procedure  dbo.usp_Insurance
  * Trend chart / drill-down sources   → views  dbo.vw_Ins_*  (Python still builds
                                         the chart SQL because it changes per request)

Edit the SQL itself in SQL Server (scripts/sql/usp_Insurance.sql has the source).
This file only decides WHICH procedure section to call and keeps the same names
the routes already use (KPI_*, COMPANY_PERFORMANCE, SOURCES, METRICS, ...).

Dates (cash-flow reporting):
  claim submissions    EClaim_Submission.TransactionDate
  resubmissions        EClaim_Resubmission.TransactionDate
  remittance           Remittance.TransactionDate
  billed amount        ServiceBill.BillDate  (NetAmount)

Branch: every query filters on its OWN table's BranchId.
"""

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


# ── Procedure call templates ──────────────────────────────────────────────────
# The route calls  Q.KPI_xxx.format(branch=...) / .format(branch_r=...) /
# COMPANY_PERFORMANCE.format(where=...)  and binds :named parameters.  _Proc keeps
# that contract: .format() turns the route's branch / filter text into procedure
# arguments, so insurance.py needs no change.

class _Proc(str):
    def format(self, *args, **kw) -> str:          # noqa: A003 (same name as str.format on purpose)
        where = kw.get("where", "") or ""
        has_branch = bool(kw.get("branch") or kw.get("branch_r") or ":branch_id" in where)
        sql = str(self).replace("@@BRANCH@@", ":branch_id" if has_branch else "NULL")
        if "@@DOCTORS@@" in sql:
            # Filter values arrive as expanding bind parameters (:f_doctor / :f_department).
            # They are turned into one text list that the procedure splits.
            if ":f_doctor" in where:
                doctors = ("(SELECT ISNULL(STRING_AGG(CAST(e.Id AS varchar(20)), ','), '') "
                           "FROM dbo.Employee e WHERE e.Id IN :f_doctor)")
            elif "s.doctor_id IS NULL" in where:
                doctors = "''"
            else:
                doctors = "NULL"
            if ":f_department" in where:
                departments = ("(SELECT ISNULL(STRING_AGG(d.Department, '|'), '') "
                               "FROM (SELECT DISTINCT Department FROM dbo.Employee "
                               "WHERE Department IN :f_department) d)")
            elif "s.department IS NULL" in where:
                departments = "''"
            else:
                departments = "NULL"
            sql = (sql.replace("@@DOCTORS@@", doctors)
                      .replace("@@DEPARTMENTS@@", departments)
                      .replace("@@DOCTOR_NULL@@", "1" if "s.doctor_id IS NULL" in where else "0")
                      .replace("@@DEPARTMENT_NULL@@", "1" if "s.department IS NULL" in where else "0"))
        return sql


# ── Sources (views) ───────────────────────────────────────────────────────────
# Every source returns: dt, claim_id, branch_id, company_id, doctor_id, department,
# amount, patient_id, denied, denial_code, denial_reason, service_code, settlement_date
#   SUBMISSIONS    a claim counts once, on its FIRST active submission
#   RESUBMISSIONS  every active resubmission
#   BILLS          insurance bills only (see the view to include cash bills)
#   REMITTANCE     one row per remittance line; denied = DenialCode is not blank

SUBMISSIONS = "SELECT * FROM dbo.vw_Ins_Submissions"
RESUBMISSIONS = "SELECT * FROM dbo.vw_Ins_Resubmissions"
BILLS = "SELECT * FROM dbo.vw_Ins_Bills"
REMITTANCE = "SELECT * FROM dbo.vw_Ins_Remittance"

SOURCES: Dict[str, str] = {
    "submissions": SUBMISSIONS,
    "resubmissions": RESUBMISSIONS,
    "bills": BILLS,
    "remittance": REMITTANCE,
}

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


# ── KPI cards (stored procedure sections) ─────────────────────────────────────
# Two-period queries (current + previous in one call): :cur_from/:cur_to/:prev_from/:prev_to
# One-period queries (the route calls them once per period): :date_from/:date_to
# Upper bounds are exclusive. Branch is :branch_id, or NULL for all branches.

KPI_SUBMISSIONS = _Proc(
    "EXEC dbo.usp_Insurance @Section = 'kpi_submissions', "
    "@cur_from = :cur_from, @cur_to = :cur_to, @prev_from = :prev_from, @prev_to = :prev_to, "
    "@branch_id = @@BRANCH@@")

KPI_BILLS = _Proc(
    "EXEC dbo.usp_Insurance @Section = 'kpi_bills', "
    "@cur_from = :cur_from, @cur_to = :cur_to, @prev_from = :prev_from, @prev_to = :prev_to, "
    "@branch_id = @@BRANCH@@")

KPI_RESUBMISSIONS = _Proc(
    "EXEC dbo.usp_Insurance @Section = 'kpi_resubmissions', "
    "@cur_from = :cur_from, @cur_to = :cur_to, @prev_from = :prev_from, @prev_to = :prev_to, "
    "@branch_id = @@BRANCH@@")

# Claims REMITTED in the range: accepted / rejected / partial, first-pass, received,
# claimed_processed, denied_amount.
KPI_CLAIM_OUTCOMES = _Proc(
    "EXEC dbo.usp_Insurance @Section = 'kpi_outcomes', "
    "@date_from = :date_from, @date_to = :date_to, @branch_id = @@BRANCH@@")

# Pending claims + Outstanding amount (unremitted claims submitted in range + denied lines remitted in range).
KPI_PENDING = _Proc(
    "EXEC dbo.usp_Insurance @Section = 'kpi_pending', "
    "@date_from = :date_from, @date_to = :date_to, @branch_id = @@BRANCH@@")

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


# ── Insurance company performance (stored procedure section) ──────────────────
# The route passes {where} (date range + branch + doctor/department filters as bound
# parameters). _Proc.format() converts it into procedure arguments.
COMPANY_PERFORMANCE = _Proc(
    "SET NOCOUNT ON;\n"
    "DECLARE @doc nvarchar(max) = @@DOCTORS@@,\n"
    "        @dep nvarchar(max) = @@DEPARTMENTS@@;\n"
    "EXEC dbo.usp_Insurance @Section = 'company_performance', "
    "@date_from = :date_from, @date_to = :date_to, @branch_id = @@BRANCH@@, "
    "@doctor_ids = @doc, @doctor_null = @@DOCTOR_NULL@@, "
    "@departments = @dep, @department_null = @@DEPARTMENT_NULL@@")