"""
app/assistant/scopes.py
────────────────────────
THE place to add, remove or re-permission "Ask AI" sections.

Each section limits which tables the AI may use for a question. That keeps the
prompt small (fewer tokens), makes the SQL more accurate, and is enforced by the
SQL validator — a question asked in "Appointments" can never read other tables.

  tables     semantic-layer table names (semantic/tables/*.yaml) the AI may use
  roles      which staff roles may ask in this section ("admin", "staff")
  icon       lucide-react icon name shown in the UI (add new ones to SCOPE_ICONS in AskAI.jsx)
  group      heading the section is listed under in the section dropdown
  starters   example questions shown on an empty chat
  compare_starters  branch-comparison questions shown to Super Admins
"""

from dataclasses import dataclass, field
from typing import List, Tuple


@dataclass(frozen=True)
class Scope:
    key: str
    label: str
    description: str
    tables: Tuple[str, ...]
    roles: Tuple[str, ...] = ("admin",)
    icon: str = "MessageSquare"
    starters: Tuple[str, ...] = ()
    compare_starters: Tuple[str, ...] = ()
    group: str = "Clinic"

    @property
    def all_tables(self) -> Tuple[str, ...]:
        return self.tables + ("BranchMaster",)


SCOPES: List[Scope] = [
    Scope(
        key="appointments",
        label="Appointments",
        description="Visits, visit status, follow-ups and doctor workload",
        tables=("Appointment", "Patient", "Employee"),
        roles=("admin", "staff"),
        icon="CalendarCheck",
        starters=(
            "How many appointments did we have each month this year?",
            "Which doctors saw the most patients last month?",
            "What share of appointments were follow-up visits last quarter?",
        ),
        # appointments
        compare_starters=(
            "Appointments by branch this month",
            "Monthly appointments by branch this year",
        ),
        
    ),
    Scope(
        key="services",
        label="Services Prescribed",
        description="Lab tests, procedures and other services, with quantity and cost",
        tables=("ServicePrescription", "Appointment", "Patient", "Employee"),
        icon="Stethoscope",
        starters=(
            "What are the top 10 services by revenue this year?",
            "How has monthly service revenue changed over the last 6 months?",
            "Which facility performed the most lab tests last month?",
        ),
        # services
        compare_starters=("Service revenue by branch this month",),
    ),
    Scope(
        key="medicines",
        label="Medicines",
        description="Medicines prescribed, by type, manufacturer and status",
        tables=("MedicinePrescription", "Appointment", "Patient"),
        icon="Pill",
        starters=(
            "What are the 10 most prescribed medicines this month?",
            "How many medicine lines were prescribed per week last month?",
            "Which manufacturers' medicines are prescribed most often?",
        ),
        # medicines
        compare_starters=("Medicine prescriptions by branch this month",),
    ),
    Scope(
        key="patients",
        label="Patients",
        description="Registrations, demographics, nationality and visit frequency",
        tables=("Patient", "Appointment"),
        roles=("admin", "staff"),
        icon="Users",
        starters=(
            "How many new patients registered each month this year?",
            "What is the gender split of patients seen last month?",
            "Which nationalities visit us most often?",
        ),
        # patients
        compare_starters=("New patients by branch this year",),
    ),
    Scope(
        key="doctors",
        label="Doctors & Departments",
        description="Doctor and department activity and workload",
        tables=("Employee", "Appointment"),
        icon="Building2",
        starters=(
            "How many appointments did each department handle last month?",
            "Which doctors had the most cancelled appointments this year?",
        ),
        # doctors
        compare_starters=("Appointments by department this month",),
    ),
    Scope(
        key="complaints",
        label="Complaints",
        description="Patient complaints recorded during visits",
        tables=("Complaints", "Appointment", "Patient"),
        icon="ClipboardList",
        starters=(
            "What are the most common patient complaints this month?",
            "How have complaints changed month by month this year?",
        ),
        
    ),

    Scope(
        key="diagnosis",
        label="Diagnosis",
        description="Diagnoses recorded at visits: codes, names and types",
        tables=("diagnosisPrescription", "Appointment", "Patient", "Employee"),
        roles=("admin", "staff"),            # drop "staff" to keep it admin-only
        icon="Activity",
        starters=(
            "What were the 10 most common diagnoses last month?",
            "How many diagnoses were recorded each month this year?",
            "Which doctors recorded the most diagnoses this month?",
        ),
        compare_starters=("Top diagnoses by branch this month",),
    ),

    # ── Insurance (views from scripts/sql/006_insurance_ask_ai_views.sql) ──────
    # Super Admins always; admins only for their own branch. Saved questions for
    # these sections are in semantic/few_shots/insurance.yaml (scope = the key below).
    Scope(
        key="billing",
        label="Billing",
        group="Insurance",
        description="Insurance bills, payment mode split (insurance / cash / company), services billed and insured patients",
        tables=("vw_Ins_Bills", "vw_Ins_Submissions", "vw_Ins_Remittance", "ServiceBill", "ServiceBillDetails", "ServicePrescription",
                "InsuranceCompany", "PatientInsurance", "Patient", "Employee"),
        roles=("admin",),
        icon="Receipt",
        starters=(
            "Total insurance billed amount this month",
            "Insurance vs cash vs company billing this month",
            "Top 10 services billed to insurance this month",
        ),
        compare_starters=("Insurance billed amount by branch this month",),
    ),
    Scope(
        key="submissions",
        label="Claim Submissions",
        group="Insurance",
        description="Claims submitted, claimed amounts by insurer / doctor / department, and pending claims (ageing)",
        tables=("vw_Ins_Submissions", "vw_Ins_PendingClaims", "vw_Ins_Remittance", "InsuranceCompany", "Patient", "Employee"),
        roles=("admin",),
        icon="Send",
        starters=(
            "How many claims were submitted this month?",
            "Claims submitted by insurer this month",
            "Pending claims ageing",
        ),
        compare_starters=("Claims submitted by branch this month", "Pending claims ageing by branch"),
    ),
    Scope(
        key="resubmissions",
        label="Resubmissions",
        group="Insurance",
        description="Claims resubmitted after a denial, by insurer and doctor, and whether they were paid afterwards",
        tables=("vw_Ins_Resubmissions", "vw_Ins_Remittance", "vw_Ins_Submissions", "InsuranceCompany", "Employee"),
        roles=("admin",),
        icon="RotateCcw",
        starters=(
            "How many claims were resubmitted this month?",
            "Resubmitted claims by month this year",
            "Resubmission success this year",
        ),
        compare_starters=("Resubmitted claims by branch this month",),
    ),
    Scope(
        key="remittance",
        label="Remittance",
        group="Insurance",
        description="Payments received from insurers, claim outcomes, collection rate, first-pass rate and turnaround",
        tables=("vw_Ins_Remittance", "vw_Ins_Submissions", "vw_Ins_Resubmissions", "vw_Ins_Bills",
                "InsuranceCompany", "Employee"),
        roles=("admin",),
        icon="Wallet",
        starters=(
            "How much did insurers pay us this month?",
            "Claim status this month",
            "Billed vs claimed vs received by month this year",
        ),
        compare_starters=("Amount received by branch this month", "Amount received by branch by month this year"),
    ),
    Scope(
        key="denials",
        label="Denials",
        group="Insurance",
        description="Denied claims and services, denial reasons, insurers and clinicians with the most denials",
        tables=("vw_Ins_Remittance", "vw_Ins_Resubmissions", "vw_Ins_Submissions",
                "DenialMaster", "InsuranceCompany", "Employee"),
        roles=("admin",),
        icon="ShieldAlert",
        starters=(
            "What is our denial rate this month?",
            "Top 10 denial reasons this month",
            "Which insurers deny the most this year?",
        ),
        compare_starters=("Denial rate by branch this month",),
    ),
]

_BY_KEY = {s.key: s for s in SCOPES}


def get_scope(key: str) -> Scope:
    return _BY_KEY[key]


def _allowed(role: str, scope: Scope) -> bool:
    return role == "superadmin" or role in scope.roles


def scopes_for(role: str) -> List[dict]:
    """Sections a role may use, in display order (what the UI receives)."""
    return [
        {"key": s.key, "label": s.label, "description": s.description,
         "icon": s.icon, "group": s.group, "starters": list(s.starters),
         "compare_starters": list(s.compare_starters) if role == "superadmin" else []}
        for s in SCOPES if _allowed(role, s)
    ]


def can_use(role: str, key: str) -> bool:
    return key in _BY_KEY and _allowed(role, _BY_KEY[key])