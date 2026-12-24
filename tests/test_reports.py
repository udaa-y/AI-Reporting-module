"""
Reports page (/api/reports): menu, Ageing report drill levels, branch rules, exports.
The stored procedure is replaced by fake result sets shaped like SP_Ageing_Report_V2's.
"""

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.routes.insurance as ins
import app.report_controller as rc
from app.report_controller import ageing
from app.security.auth import CurrentUser, require_user

CALLS = []

SETTLED_NET = ["Insurance Company", "Network", "Settled Claims", "Total Amount", "Over 30", "Over 60", "Over 90", "Over 120"]
SETTLED_CLAIMS = ["S.No.", "Claim Id", "Settlement Date", "Payment Amount", "AGE"]
PENDING_NET = ["Insurance Company", "Network", "Pending Claims", "Total Amount", "Over 30", "Over 60", "Over 90", "Over 120"]
PENDING_CLAIMS = ["S.No.", "Claim Id", "Patient Name", "Doctor Name", "Insurance Company", "Network", "Service (s)",
                  "Submission Date", "Last Remittance Date", "Claimed Amount", "Paid Amount", "Written Off Amount",
                  "Pending Amount", "Denied Services", "Pending Days", "AGE"]


def _claim(i, company, network, pending, days):
    return dict(zip(PENDING_CLAIMS, [i, f"C{i}", f"Patient {i}", "Dr A", company, network, "Consultation",
                                     "2026-01-05", None, pending + 10, 10, 0, pending, 0, days, "Over 30"]))


def fake_procedure(name, sql, params):
    CALLS.append((name, sql, list(params)))
    pending_net = [
        dict(zip(PENDING_NET, ["Daman", "Gold", 2, 300.0, 100.0, 0, 0, 50.0])),
        dict(zip(PENDING_NET, ["Daman", "Silver", 1, 1000.0, 0, 0, 1000.0, 0])),
        dict(zip(PENDING_NET, ["ADNIC", "Unknown", 1, 50.0, 0, 0, 0, 0])),
    ]
    claims = [_claim(1, "Daman", "Gold", 100, 40), _claim(2, "Daman", "Gold", 200, 150),
              _claim(3, "Daman", "Silver", 1000, 100), _claim(4, "ADNIC", "Unknown", 50, 10)]
    # Order as the SP sends them; the settled ones must be ignored.
    return [{"columns": SETTLED_NET, "rows": [dict(zip(SETTLED_NET, ["X", "Y", 9, 9, 9, 9, 9, 9]))]},
            {"columns": SETTLED_CLAIMS, "rows": []},
            {"columns": PENDING_NET, "rows": pending_net},
            {"columns": PENDING_CLAIMS, "rows": claims}]


@pytest.fixture
def client(monkeypatch):
    def make(role="superadmin", branch=None):
        monkeypatch.setattr(rc, "run_procedure", fake_procedure)
        app = FastAPI()
        app.include_router(ins.reports_router)
        app.dependency_overrides[require_user] = lambda: CurrentUser(
            id=1, username="u", display_name="Test User", role=role, employee_id=None, branch_id=branch)
        ins._cache.clear()
        CALLS.clear()
        return TestClient(app)
    return make


P = {"from_date": "2026-01-01", "to_date": "2026-03-31"}


def test_menu_lists_the_ageing_report(client):
    r = client(role="staff", branch=3).get("/api/reports").json()
    assert [x["key"] for x in r["reports"]] == ["ageing"]


def test_companies_with_network_dropdown_and_age_buckets(client):
    c = client()
    d = c.post("/api/reports/ageing", json={"params": P}).json()
    assert d["level"] == "companies"
    daman, adnic = d["companies"]                                  # biggest pending amount first
    assert daman["company"] == "Daman" and daman["claims"] == 3 and daman["total"] == 1300
    assert daman["over_30"] == 100 and daman["over_90"] == 1000 and daman["over_120"] == 50
    assert daman["within_30"] == 150                               # 1300 − (100 + 1000 + 50)
    assert [n["network"] for n in daman["networks"]] == ["Silver", "Gold"]
    assert daman["has_networks"] and not adnic["has_networks"] and adnic["networks"] == []
    assert d["totals"]["total"] == 1350
    # SP called once with all branches = -1 and today's ageing (NULL)
    (_, sql, params), = CALLS
    assert "SP_Ageing_Report_V2" in sql and params[2] == -1 and params[3] is None


def test_drill_to_claims_reuses_the_sp_result(client):
    c = client()
    c.post("/api/reports/ageing", json={"params": P})
    d = c.post("/api/reports/ageing", json={"params": P, "drill": {"company": "Daman", "network": "Gold"}}).json()
    assert d["level"] == "claims" and d["total_rows"] == 2
    assert [r["claim_id"] for r in d["rows"]] == ["C2", "C1"]       # oldest first
    assert d["totals"]["pending"] == 300
    whole = c.post("/api/reports/ageing", json={"params": P, "drill": {"company": "Daman"}}).json()
    assert whole["total_rows"] == 3
    assert len(CALLS) == 1                                         # cached: the SP ran once


def test_admin_and_staff_are_held_to_their_branch(client):
    c = client(role="admin", branch=7)
    c.post("/api/reports/ageing", json={"params": P})
    assert CALLS[0][2][2] == 7
    r = c.post("/api/reports/ageing", json={"params": {**P, "branch_id": 9}})
    assert r.status_code == 403


def test_bad_filters_and_unknown_report(client):
    c = client()
    assert c.post("/api/reports/ageing", json={"params": {"from_date": "2026-03-01", "to_date": "2026-01-01"}}).status_code == 400
    assert c.post("/api/reports/ageing", json={"params": {"to_date": "2026-01-01"}}).status_code == 400
    assert c.post("/api/reports/nope", json={"params": P}).status_code == 404


def test_roles_limit_who_sees_a_report(client, monkeypatch):
    monkeypatch.setattr(ageing, "ROLES", ("superadmin",))
    c = client(role="staff", branch=1)
    assert c.get("/api/reports").json()["reports"] == []
    assert c.post("/api/reports/ageing", json={"params": P}).status_code == 403


def test_excel_and_pdf_exports(client):
    from openpyxl import load_workbook
    c = client()
    x = c.post("/api/reports/ageing/export/xlsx", json={"params": P, "branch_label": "All branches"})
    assert x.status_code == 200 and "ageing-report" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[:2] == ["Ageing Summary", "Pending Claims"]
    summary = [r[0] for r in wb["Ageing Summary"].iter_rows(values_only=True)]
    assert summary.index("Daman") < summary.index("Silver") < summary.index("Gold") < summary.index("ADNIC")
    assert wb["Pending Claims"].max_row >= 4 + 4
    p = c.post("/api/reports/ageing/export/pdf", json={"params": P, "drill": {"company": "Daman"}})
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
