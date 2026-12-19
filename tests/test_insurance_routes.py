"""
tests/test_insurance_routes.py
───────────────────────────────
Insurance page API with a fake database: every KPI card runs its own query (kpi_queries.py)
for both periods, every query is valid T-SQL, branches are enforced, and the trend /
company table / exports still work.
"""

import datetime as dt
import random
import re

import pytest
import sqlglot
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.routes.insurance as ins
from app.insurance import kpi_queries
from app.security.auth import CurrentUser, require_user

SEEN = []


def fake_fetch(name, sql, params, expanding=()):
    if not sql.lstrip().upper().startswith(("SET NOCOUNT", "EXEC")):          # procedure calls aside
        sqlglot.parse_one(re.sub(r":(\w+)", r"@\1", sql), read="tsql")       # raises on bad SQL
    SEEN.append((name, params))
    rnd = random.Random(f"{name}{params.get('date_from')}")
    if name.startswith("kpi:"):
        key = name.split(":")[1]
        return [{"value": 71.5 if key == "first_pass_rate" else rnd.randint(10, 900)}]
    if name.startswith("options_"):
        return [{"value": 1, "label": "Daman"}, {"value": 2, "label": "ADNIC"}]
    if name in ("series", "series_previous"):
        return [{"bucket": params["date_from"], "n": 5}]
    if name == "companies":
        return [{"company_id": 1, "company": "Daman", "claims_submitted": 10, "claimed_amount": 1000.0,
                 "remitted_claims": 8, "received_amount": 700.0, "denied_claims": 2, "resubmitted_claims": 1,
                 "pending_claims": 2, "pending_amount": 200.0, "avg_days_to_remittance": 21.0}]
    if name == "list_count":
        return [{"n": 1}]
    if name == "list":
        return [{"claim_id": "C1", "date": "2026-11-03", "amount": 100.0}]
    raise AssertionError(f"unexpected query {name}")


@pytest.fixture
def client(monkeypatch):
    def make(role="superadmin", branch=None):
        monkeypatch.setattr(ins, "_fetch", fake_fetch)
        app = FastAPI()
        app.include_router(ins.router)
        app.dependency_overrides[require_user] = lambda: CurrentUser(
            id=1, username="u", display_name="Test User", role=role, employee_id=None, branch_id=branch)
        ins._cache.clear()
        SEEN.clear()
        return TestClient(app)
    return make


R = {"from_date": "2026-11-01", "to_date": "2026-11-30"}


def test_every_kpi_card_runs_its_own_query_for_both_periods(client):
    c = client()
    d = c.get("/api/insurance/kpis", params=R).json()
    cards = [k.key for k in kpi_queries.KPI_CARDS if k.card]
    assert [k["key"] for k in d["kpis"]] == cards
    assert {"received_for_submitted_claims", "paid_submitted_claims"} <= set(cards)
    ran = {n for n, _ in SEEN}
    for k in kpi_queries.KPI_CARDS:
        assert f"kpi:{k.key}:cur" in ran and f"kpi:{k.key}:prev" in ran
    cur = next(p for n, p in SEEN if n == "kpi:claims_submitted:cur")
    assert cur["date_from"] == dt.date(2026, 11, 1) and cur["date_to"] == dt.date(2026, 12, 1)
    assert cur["branch_id"] is None
    fpr = next(k for k in d["kpis"] if k["key"] == "first_pass_rate")
    assert fpr["change_unit"] == "pts"
    assert [s["key"] for s in d["status"]] == ["accepted", "partial", "rejected", "pending"]
    assert [a["key"] for a in d["amounts"]][0] == "billed_amount"


def test_kpis_are_held_to_the_users_branch(client):
    c = client("admin", 2)
    assert c.get("/api/insurance/kpis", params={**R, "branch_id": 3}).status_code == 403
    c.get("/api/insurance/kpis", params=R)
    assert all(p["branch_id"] == 2 for n, p in SEEN if n.startswith("kpi:"))


def test_kpi_queries_take_the_documented_parameters():
    for k in kpi_queries.KPI_CARDS:
        assert set(re.findall(r":(\w+)", k.sql)) <= {"date_from", "date_to", "branch_id"}, k.key
        assert re.search(r"\bAS value\b", k.sql), k.key


def test_trend_companies_list_and_exports_still_work(client):
    c = client()
    meta = c.get("/api/insurance/meta").json()
    for m in meta["metrics"]:
        assert c.post("/api/insurance/series", json={**R, "metric": m["key"]}).status_code == 200
    assert c.post("/api/insurance/companies", json=R).json()["rows"][0]["company"] == "Daman"
    assert c.post("/api/insurance/list", json={**R, "metric": "received_amount"}).json()["total"] == 1
    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
        r = c.post(f"/api/insurance/export/{fmt}", json={**R, "images": {}})
        assert r.status_code == 200 and r.content.startswith(magic), fmt
