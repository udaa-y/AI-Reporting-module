"""
app/insurance/trend_queries.py
───────────────────────────────
CLAIMS TREND chart of the Insurance page (and its drill-down list).

  SOURCES        the views each metric reads (one row per claim / bill / remittance line)
  *_TREND        one named entry per metric in the "Show" dropdown: which view + what to add up
  DIMENSIONS     filters and "Break down by" options
  LIST_COLUMNS   columns of the claim / bill / remittance list at the deepest drill level

The chart SQL itself is built per request (date range, grouping, filters, breakdown):
  SELECT <bucket(s.dt)>, <measure> FROM (<source>) s WHERE <range, branch, filters> GROUP BY ...
so a metric only needs its view and its measure.

HOW TO ADD A METRIC: add a TrendMetric below (e.g. MY_THING_TREND = TrendMetric(...)) and list it
in METRICS. It appears in the chart's "Show" dropdown and in the Excel / PDF export.
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

# ── Sources (views from scripts/sql/005 + 006) ───────────────────────────────
# Every view returns: dt, claim_id, branch_id, company_id, network, doctor_id, department, amount,
# patient_id, denied, denial_code, denial_reason, service_code, settlement_date (+ names).
#   submissions    a claim counts once, on its FIRST active submission   (dt = submission date)
#   resubmissions  every active resubmission                             (dt = resubmission date)
#   bills          insurance bills only                                  (dt = bill date)
#   remittance     latest record of each service line; denied = has a denial code (dt = remittance date)

SUBMISSIONS_SOURCE = "SELECT * FROM dbo.vw_Ins_Submissions"
RESUBMISSIONS_SOURCE = "SELECT * FROM dbo.vw_Ins_Resubmissions"
BILLS_SOURCE = "SELECT * FROM dbo.vw_Ins_Bills"
REMITTANCE_SOURCE = "SELECT * FROM dbo.vw_Ins_Remittance"

SOURCES: Dict[str, str] = {
    "submissions": SUBMISSIONS_SOURCE,
    "resubmissions": RESUBMISSIONS_SOURCE,
    "bills": BILLS_SOURCE,
    "remittance": REMITTANCE_SOURCE,
}

# Joins for names, applied OUTSIDE a source (alias `s`).
LABEL_JOINS: Dict[str, str] = {
    "company": "LEFT JOIN dbo.InsuranceCompany dic ON dic.Id = s.company_id",
    "doctor": "LEFT JOIN dbo.Employee de ON de.Id = s.doctor_id",
    "patient": "LEFT JOIN dbo.Patient dp ON dp.Id = s.patient_id",
    "branch": "LEFT JOIN dbo.BranchMaster dbr ON dbr.BranchId = s.branch_id",
    # One insurance company = all InsuranceCompany rows with the same Code (or Name when Code is
    # blank); there is one row per network. group_id = the lowest Id of the company's rows.
    "company_group": """LEFT JOIN (SELECT Id, MIN(Id) OVER (PARTITION BY k) AS group_id, MIN(Name) OVER (PARTITION BY k) AS group_name
           FROM (SELECT Id, Name, COALESCE(NULLIF(LTRIM(RTRIM(Code)), ''), Name) AS k
                 FROM dbo.InsuranceCompany) x) dcg ON dcg.Id = s.company_id""",
}

# Rows of the same insurance company (all its networks) as any of the chosen Ids.
COMPANY_KEY = "COALESCE(NULLIF(LTRIM(RTRIM({a}.Code)), ''), {a}.Name)"
SAME_COMPANY_SQL = (
    "s.company_id IN (SELECT g.Id FROM dbo.InsuranceCompany g WHERE " + COMPANY_KEY.format(a="g")
    + " IN (SELECT " + COMPANY_KEY.format(a="c") + " FROM dbo.InsuranceCompany c WHERE c.Id IN :{param}))")


# ── Trend metrics ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TrendMetric:
    label: str
    format: str                 # number | currency
    source: str                 # key of SOURCES
    agg: str                    # measure over the source rows (alias s)
    date_label: str             # what the dates mean, shown under the chart
    list_where: str = ""        # extra condition for the drill-down list
    better: str = "higher"      # colour of changes: "higher" or "lower" is good


Metric = TrendMetric            # older name, kept for compatibility

CLAIMS_SUBMITTED_TREND = TrendMetric(
    "Claims submitted", "number", "submissions",
    "COUNT(DISTINCT s.claim_id)", "Claim submission date")

CLAIMED_AMOUNT_TREND = TrendMetric(
    "Claimed amount", "currency", "submissions",
    "SUM(s.amount)", "Claim submission date")

BILLED_AMOUNT_TREND = TrendMetric(
    "Billed amount", "currency", "bills",
    "SUM(s.amount)", "Bill date")

RESUBMITTED_CLAIMS_TREND = TrendMetric(
    "Resubmitted claims", "number", "resubmissions",
    "COUNT(DISTINCT s.claim_id)", "Resubmission date", better="lower")

REMITTED_CLAIMS_TREND = TrendMetric(
    "Claims remitted", "number", "remittance",
    "COUNT(DISTINCT s.claim_id)", "Remittance date")

RECEIVED_AMOUNT_TREND = TrendMetric(
    "Received amount", "currency", "remittance",
    "SUM(CASE WHEN s.denied = 0 THEN s.amount ELSE 0 END)", "Remittance date")

DENIED_CLAIMS_TREND = TrendMetric(
    "Claims with denials", "number", "remittance",
    "COUNT(DISTINCT CASE WHEN s.denied = 1 THEN s.claim_id END)", "Remittance date",
    list_where="s.denied = 1", better="lower")

DENIED_AMOUNT_TREND = TrendMetric(
    "Denied amount", "currency", "remittance",
    "SUM(CASE WHEN s.denied = 1 THEN s.amount ELSE 0 END)", "Remittance date",
    list_where="s.denied = 1", better="lower")

# Order of the chart's "Show" dropdown (key → metric).
METRICS: Dict[str, TrendMetric] = {
    "claims_submitted": CLAIMS_SUBMITTED_TREND,
    "claimed_amount": CLAIMED_AMOUNT_TREND,
    "billed_amount": BILLED_AMOUNT_TREND,
    "resubmitted_claims": RESUBMITTED_CLAIMS_TREND,
    "remitted_claims": REMITTED_CLAIMS_TREND,
    "received_amount": RECEIVED_AMOUNT_TREND,
    "denied_claims": DENIED_CLAIMS_TREND,
    "denied_amount": DENIED_AMOUNT_TREND,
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
    # Optional WHERE for chosen values ({param} = the bound list) and for "Not specified",
    # when they differ from "<value_sql> IN (…)" / "<value_sql> IS NULL".
    filter_sql: str = ""
    null_sql: str = ""
    # Dropdown that lists only the options of what is picked in another filter
    # (its options_sql returns a `parent` column = that filter's value).
    depends_on: Optional[str] = None

    @property
    def label_expr(self) -> str:
        return self.label_sql or self.value_sql


DIMENSIONS: Dict[str, Dimension] = {
    "branch": Dimension(
        label="Branch", value_sql="s.branch_id", label_sql="dbr.BranchName", joins=("branch",),
        filter=False, all_branches_only=True,
    ),
    # One entry per company (all its networks); filter values are the company's group_id.
    "company": Dimension(
        label="Insurance Company", value_sql="dcg.group_id", label_sql="dcg.group_name", joins=("company_group",),
        filter_sql=SAME_COMPANY_SQL, null_sql="s.company_id IS NULL",
        options_sql="""
SELECT MIN(ic.Id) AS value, MIN(ic.Name) AS label
FROM dbo.InsuranceCompany ic
WHERE ic.Active = 1 OR EXISTS (SELECT 1 FROM dbo.ServiceBill sb
                               WHERE sb.InsuranceCompanyId = ic.Id {branch_sb})
GROUP BY COALESCE(NULLIF(LTRIM(RTRIM(ic.Code)), ''), ic.Name)""",
    ),
    # Networks of the chosen companies (InsuranceCompany.Network; for remittances, Remittance.Network).
    "network": Dimension(
        label="Network", value_sql="s.network", depends_on="company",
        options_sql="""
SELECT DISTINCT g.group_id AS parent, LTRIM(RTRIM(c.Network)) AS value, LTRIM(RTRIM(c.Network)) AS label
FROM (SELECT Id, Network, COALESCE(NULLIF(LTRIM(RTRIM(Code)), ''), Name) AS k FROM dbo.InsuranceCompany) c
JOIN (SELECT COALESCE(NULLIF(LTRIM(RTRIM(Code)), ''), Name) AS k, MIN(Id) AS group_id
      FROM dbo.InsuranceCompany GROUP BY COALESCE(NULLIF(LTRIM(RTRIM(Code)), ''), Name)) g ON g.k = c.k
WHERE NULLIF(LTRIM(RTRIM(c.Network)), '') IS NOT NULL""",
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
