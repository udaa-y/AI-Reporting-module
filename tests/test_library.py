"""
tests/test_library.py
──────────────────────
Query library: period parsing, wording-tolerant matching (and refusing near
misses), templating learned SQL, and the Ask AI flow that answers from the
library without calling the LLM — including Super Admin branch comparison.
"""

import datetime as dt

import pytest
import sqlglot

import app.agent.nodes.executor as executor_mod
import app.agent.nodes.sql_generator as sqlgen_mod
from app.assistant import library as library_mod
from app.assistant.library import Library, parse_period, render_sql, templatize
from app.utils.sql_safety import add_branch_dimension

from tests.test_auth_and_assistant import client, db, login, pipeline  # noqa: F401 (fixtures)

TODAY = dt.date(2026, 11, 12)


@pytest.mark.parametrize("text, label, start, end", [
    ("appointments last month", "last month", "2026-10-01", "2026-11-01"),
    ("visits this year", "this year", "2026-01-01", "2027-01-01"),
    ("patients in Q1 2026", "Q1 2026", "2026-01-01", "2026-04-01"),
    ("between 1 Jan and 15 Mar 2026", "01 Jan 2026 – 15 Mar 2026", "2026-01-01", "2026-03-16"),
    ("in the last 7 days", "last 7 days", "2026-11-06", "2026-11-13"),
    ("in March", "March 2026", "2026-03-01", "2026-04-01"),
    ("in 2025", "2025", "2025-01-01", "2026-01-01"),
    ("year to date", "year to date", "2026-01-01", "2026-11-13"),
    ("last week", "last week", "2026-11-02", "2026-11-09"),
])
def test_parse_period(text, label, start, end):
    period, _ = parse_period(text, TODAY)
    assert (period.label, str(period.start), str(period.end)) == (label, start, end)


@pytest.fixture
def lib():
    return library_mod.get_library()


@pytest.mark.parametrize("question, template, period", [
    ("Which doctors saw the most patients last month?", "appointments_per_doctor", "last month"),
    ("busiest physicians this year", "appointments_per_doctor", "this year"),
    ("appointments per doctor", "appointments_per_doctor", "this month"),       # template default
    ("doctors with the fewest visits this month", "least_busy_doctors", "this month"),
    ("monthly visits in 2025", "appointments_by_month", "2025"),
    ("Compare appointments this month vs last month", "appointments_vs_previous", "this month"),
    ("how many appointments were cancelled last week", "cancelled_appointments", "last week"),
])
def test_rewordings_match(lib, question, template, period):
    best, _ = lib.match(question, "appointments", False, TODAY)
    assert best and best.template.id == template and best.params["period"].label == period


def test_top_n_is_taken_from_the_question(lib):
    best, _ = lib.match("Top 5 doctors by visits in Q1 2026", "appointments", False, TODAY)
    assert best.params["top_n"] == 5
    assert "TOP 5" in render_sql(best.template, best.params) and "'2026-04-01'" in render_sql(best.template, best.params)


@pytest.mark.parametrize("question", [
    "cancelled appointments per doctor last month",    # adds a condition the template can't do
    "average age of patients",                          # nothing similar enough
])
def test_near_misses_are_not_answered_from_the_library(lib, question):
    best, _ = lib.match(question, "appointments", False, TODAY)
    assert best is None


def test_branch_templates_are_super_admin_only(lib):
    assert lib.match("appointments by branch this month", "appointments", False, TODAY)[0] is None
    best, _ = lib.match("appointments by branch this month", "appointments", True, TODAY)
    assert best.template.id == "appointments_by_branch"


def test_every_starter_template_renders_valid_tsql(lib):
    for t in lib.templates():
        params, _ = lib._params(t, None, None, TODAY)
        sqlglot.parse_one(render_sql(t, params), read="tsql")


def test_templatize_turns_dates_and_top_n_into_slots():
    sql = ("SELECT TOP 5 e.Name, COUNT(*) AS N FROM Appointment a JOIN Employee e ON e.Id = a.DoctorId "
           "WHERE a.VisitDate >= '2026-10-01' AND a.VisitDate < '2026-11-01' GROUP BY e.Name ORDER BY N DESC")
    t = templatize("Top 5 doctors by visits last month", sql, "appointments", today=TODAY)
    assert t.questions == ["Top {top_n} doctors by visits {period}"]
    assert "{date_from}" in t.sql and "{date_to}" in t.sql and "TOP {top_n}" in t.sql and not t.fixed
    q1 = parse_period("Q1 2026", TODAY)[0]
    assert "'2026-01-01'" in render_sql(t, {"period": q1, "top_n": 3}) and "TOP 3" in render_sql(t, {"period": q1, "top_n": 3})


def test_templatize_keeps_relative_sql_fixed_to_its_period():
    sql = "SELECT COUNT(*) FROM Appointment a WHERE a.VisitDate >= DATEADD(month, -1, GETDATE())"
    t = templatize("appointments last month", sql, "appointments", today=TODAY)
    assert t.fixed == {"period": "last:month"} and t.sql == sql


def test_learned_rephrasing_joins_the_existing_template(tmp_path):
    lib = Library(str(tmp_path), str(tmp_path / "learned.yaml"))
    sql = "SELECT COUNT(*) AS N FROM Appointment a WHERE a.VisitDate >= '2026-10-01' AND a.VisitDate < '2026-11-01'"
    first = lib.learn("how many visits last month", sql, "appointments")
    second = lib.learn("total visit count for last month", sql, "appointments")
    assert first == second and len(lib.templates()) == 1
    assert len(lib.templates()[0].questions) == 2
    reloaded = Library(str(tmp_path), str(tmp_path / "learned.yaml"))
    best, _ = reloaded.match("visit count in March", "appointments", False, TODAY)  # new period, same question
    assert best and "'2026-03-01'" in render_sql(best.template, best.params)


def test_add_branch_dimension():
    rules = {"appointment": {"column": "BranchId"}}
    sql = ("SELECT TOP 10 e.Name AS Doctor, COUNT(*) AS N FROM Appointment a JOIN Employee e ON e.Id = a.DoctorId "
           "GROUP BY e.Name ORDER BY N DESC")
    out = add_branch_dimension(sql, rules)
    assert out.startswith("SELECT cmp_br.BranchName AS Branch, e.Name AS Doctor") and "TOP" not in out
    assert "LEFT JOIN BranchMaster AS cmp_br ON cmp_br.BranchId = a.BranchId" in out
    assert "GROUP BY e.Name, cmp_br.BranchName" in out
    single = add_branch_dimension("SELECT COUNT(*) AS N FROM Appointment a", rules)
    assert "GROUP BY cmp_br.BranchName" in single


# ── Ask AI flow ───────────────────────────────────────────────────────────────

@pytest.fixture
def no_llm(pipeline, monkeypatch):
    """Fails the test if anything tries to call the SQL LLM; records executed SQL."""
    class Forbidden:
        def invoke(self, _):
            raise AssertionError("LLM was called")
    executed = []
    monkeypatch.setattr(sqlgen_mod, "get_sql_llm", lambda: Forbidden())
    monkeypatch.setattr(executor_mod, "_execute_sync", lambda sql: executed.append(sql) or {
        "columns": ["Doctor", "Appointments", "Patients"],
        "rows": [{"Doctor": "Dr A", "Appointments": 40, "Patients": 30},
                 {"Doctor": "Dr B", "Appointments": 25, "Patients": 20}], "row_count": 2})
    return executed


def ask(client, **body):
    return client.post("/assistant/ask", json={"scope": "appointments", **body}).json()["messages"][1]


def test_library_answer_uses_no_llm(client, no_llm):
    login(client, "reception")
    reply = ask(client, question="Which doctors saw the most patients last month?")
    p = reply["payload"]
    assert p["source"] == "library" and p["template_id"] == "appointments_per_doctor"
    assert p["period_label"] == "last month" and p["chart"]["type"] == "horizontal_bar"
    assert "IN (1)" in no_llm[-1]                                  # still branch-scoped
    assert "**65** appointments" in reply["content"] and p["related"]


def test_suggestions_then_pick_one(client, no_llm):
    login(client, "reception")
    reply = ask(client, question="cancelled appointments per doctor last month")
    assert reply["payload"]["status"] == "suggestions"
    choice = reply["payload"]["suggestions"][0]
    picked = ask(client, question=choice["question"], template_id=choice["template_id"])
    assert picked["payload"]["source"] == "library" and picked["payload"]["template_id"] == choice["template_id"]


def test_staff_branch_comparison_is_explained_without_llm(client, no_llm):
    login(client, "reception")
    reply = ask(client, question="Compare appointments across branches this month")
    assert reply["payload"]["status"] == "info" and "Super Admins" in reply["content"]
    assert client.post("/assistant/ask", json={"scope": "appointments", "question": "x per y",
                                               "compare_branch_ids": [1, 2]}).status_code == 403


def test_super_admin_compares_selected_branches(client, no_llm):
    login(client)
    reply = ask(client, question="appointments per doctor this month", compare_branch_ids=[2, 1])
    p = reply["payload"]
    assert p["source"] == "library" and p["compare"] and p["branch_ids"] == [1, 2]
    assert "cmp_br.BranchName AS Branch" in no_llm[-1] and "IN (1, 2)" in no_llm[-1]
    assert p["chart"] is None or p["chart"]["type"] in ("grouped_bar", "stacked_bar", "bar")


def test_super_admin_all_branches_uses_branch_templates(client, no_llm):
    login(client)
    reply = ask(client, question="which branch had the most appointments last month")
    assert reply["payload"]["template_id"] == "appointments_by_branch"
    assert "BranchId IN" not in no_llm[-1]                         # all branches: no filter


# ── Insurance (semantic/few_shots/insurance.yaml) ─────────────────────────────

from app.assistant import scopes as scopes_mod                       # noqa: E402
from app.semantic.loader import SemanticLoader                       # noqa: E402
from app.utils.sql_safety import apply_branch_scope, validate_sql    # noqa: E402


@pytest.fixture
def ins_lib(monkeypatch):
    lib = library_mod.get_library()
    lib.set_insurer_source(lambda: [(12, "Daman"), (3, "AXA Gulf"), (7, "National Health Insurance"),
                                    (9, "Insurance Company")])
    yield lib
    lib.set_insurer_source(None)


INSURANCE_RULES = SemanticLoader("semantic").load_branch_rules()
INSURANCE_SECTIONS = {"billing", "submissions", "resubmissions", "remittance", "denials"}


def test_insurance_views_are_branch_aware():
    for view in ("vw_ins_submissions", "vw_ins_resubmissions", "vw_ins_bills", "vw_ins_remittance",
                 "vw_ins_pendingclaims"):
        assert INSURANCE_RULES[view]["column"] == "branch_id"


def test_every_insurance_template_is_valid_and_branch_scoped(ins_lib):
    ins = [t for t in ins_lib.templates() if t.id.startswith("ins_")]
    assert len(ins) >= 38
    ids = {t.id for t in ins_lib.templates()}
    for t in ins:
        assert set(t.scopes) <= INSURANCE_SECTIONS, t.id
        assert all(f in ids for f in t.followups), (t.id, t.followups)
        params, _ = ins_lib._params(t, None, None, TODAY)
        if t.insurer:
            params["insurer"] = (12, "Daman")
        sql = render_sql(t, params)
        if t.insurer:
            assert "= 12" in sql, t.id
        for key in t.scopes:
            allowed = {x.lower() for x in scopes_mod.get_scope(key).all_tables}
            check = validate_sql(sql, allowed_tables=allowed)
            assert check.passed, (t.id, check.errors)
            scoped = apply_branch_scope(check.sanitized_sql, [2], INSURANCE_RULES)
            assert "IN (2)" in scoped, t.id
            sqlglot.parse_one(scoped, read="tsql")


@pytest.mark.parametrize("question, scope, template, period", [
    ("How many claims did we submit last month?", "submissions", "ins_claims_total", "last month"),
    ("e-claims sent to insurers in Q1 2026", "submissions", "ins_claims_total", "Q1 2026"),
    ("how much did the insurance companies pay us this year", "remittance", "ins_received_total", "this year"),
    ("collection rate by payer this year", "remittance", "ins_collection_rate_by_company", "this year"),
    ("ageing report", "submissions", "ins_pending_ageing", None),
    ("Billed vs claimed vs received by month this year", "billing", "ins_billed_claimed_received_by_month", "this year"),
    ("most common rejection reasons last month", "denials", "ins_top_denial_reasons", "last month"),
    ("which payers deny the most this year", "denials", "ins_denied_by_company", "this year"),
    ("first time acceptance rate this month", "denials", "ins_first_pass_rate", "this month"),
    ("were resubmitted claims paid this year", "resubmissions", "ins_resubmission_outcome", "this year"),
])
def test_insurance_rewordings_match(ins_lib, question, scope, template, period):
    best, _ = ins_lib.match(question, scope, False, TODAY)
    assert best and best.template.id == template, (question, best and best.template.id)
    if period:
        assert best.params["period"].label == period


def test_insurer_named_in_question_filters_the_template(ins_lib):
    best, _ = ins_lib.match("Top 5 denial reasons for Daman last month", "denials", False, TODAY)
    assert best.template.id == "ins_top_denial_reasons" and best.params["insurer"] == (12, "Daman")
    assert best.params["top_n"] == 5 and best.params["period"].label == "last month"
    sql = render_sql(best.template, best.params)
    assert "AND r.company_id = 12" in sql and "TOP 5" in sql
    assert best.question_text().endswith("for Daman")
    # longest name wins; names made of generic words are ignored
    best, _ = ins_lib.match("denial rate for national health insurance this month", "denials", False, TODAY)
    assert best.params["insurer"] == (7, "National Health Insurance")
    best, _ = ins_lib.match("denied amount by insurance company this month", "denials", False, TODAY)
    assert best.template.id == "ins_denied_by_company" and "insurer" not in best.params


def test_insurer_with_a_template_that_cannot_filter_is_not_auto(ins_lib):
    best, suggestions = ins_lib.match("claims submitted by insurer for AXA Gulf this month", "submissions", False, TODAY)
    assert best is None or best.template.insurer


def test_explicit_followups_come_first_and_keep_the_insurer(ins_lib):
    related = ins_lib.related("denial rate last month", "denials", False, exclude="ins_denial_rate",
                              period=parse_period("last month", TODAY)[0], insurer=(12, "Daman"))
    assert related[0].startswith("Top 10 denial reasons") and related[0].endswith("for Daman")
    assert "insurer" in related[1].lower()        # by-insurer template: no "for Daman"
    assert "for Daman" not in related[1]


def test_insurance_sections_are_admin_only():
    staff = [s["key"] for s in scopes_mod.scopes_for("staff")]
    admin = [s["key"] for s in scopes_mod.scopes_for("admin")]
    assert not INSURANCE_SECTIONS & set(staff)
    assert INSURANCE_SECTIONS <= set(admin)
    assert scopes_mod.scopes_for("superadmin")[-1]["compare_starters"]


def test_validator_accepts_cte_names_but_checks_their_tables():
    ok = validate_sql("WITH c AS (SELECT a.PatientId FROM Appointment a) SELECT COUNT(*) AS N FROM c",
                      allowed_tables={"appointment"})
    assert ok.passed, ok.errors
    bad = validate_sql("WITH c AS (SELECT * FROM EmployeeLogin) SELECT * FROM c", allowed_tables={"appointment"})
    assert not bad.passed and "employeelogin" in bad.errors[0]


def test_admin_asks_insurance_question_from_the_library(client, no_llm, ins_lib):
    login(client, "branchadmin")
    reply = client.post("/assistant/ask", json={"scope": "denials",
                                                "question": "Top 5 denial reasons for Daman last month"}).json()
    p = reply["messages"][1]["payload"]
    assert p["source"] == "library" and p["template_id"] == "ins_top_denial_reasons"
    assert p["period_label"] == "last month · Daman"
    sql = no_llm[-1]
    assert "r.company_id = 12" in sql and "branch_id IN (" in sql and "TOP 5" in sql
    assert any(q.endswith("for Daman") for q in p["related"])


def test_staff_cannot_use_insurance_sections(client, no_llm):
    login(client, "reception")
    r = client.post("/assistant/ask", json={"scope": "submissions", "question": "claims submitted this month"})
    assert r.status_code == 403


def test_related_keeps_a_slightly_shorter_asked_period(ins_lib):
    related = ins_lib.related("denial rate last month", "denials", False, exclude="ins_denial_rate",
                              period=parse_period("last month", TODAY)[0])
    assert "last month" in related[0]          # November (30 days) still fits a "this month" default


def test_every_insurance_section_has_questions_and_a_branch_comparison(ins_lib):
    for key in INSURANCE_SECTIONS:
        mine = [t for t in ins_lib.templates() if key in t.scopes]
        assert len(mine) >= 4, key
        assert any(t.branch_compare for t in mine), key


def test_followups_are_usable_in_the_section(ins_lib):
    for t in ins_lib.templates():
        for f in t.followups:
            assert set(ins_lib.get(f).scopes) & set(t.scopes), (t.id, f)


def test_insurance_starters_are_saved_questions(ins_lib):
    for s in scopes_mod.SCOPES:
        if s.key not in INSURANCE_SECTIONS:
            continue
        for q in s.starters:
            assert ins_lib.match(q, s.key, False, TODAY)[0], (s.key, q)
        for q in s.compare_starters:
            assert ins_lib.match(q, s.key, True, TODAY)[0], (s.key, q)
