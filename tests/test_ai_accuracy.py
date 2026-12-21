"""
tests/test_ai_accuracy.py
──────────────────────────
What reaches the AI for a NEW question (not a saved one), and the checks around it:

  1. the SQL prompt carries each table's business rules, join notes, vocabulary / domain
     notes (only lines about the section's tables) and the closest saved questions
  2. the intent check only sees the chosen section's tables
  3. the closest saved questions are picked with synonyms and filled in for the
     question's own period / insurer
  4. the period is worked out in Python and given as exact dates
  6. invented columns are caught before the database, and the retry is told why
  7. a missing period is not a reason to ask a clarifying question
  8. Explain never sends patient-identifying values to the AI
"""

import datetime as dt

import pytest
from langchain_core.runnables import RunnableLambda

import app.agent.nodes.intent_analyzer as intent_mod
import app.agent.nodes.sql_generator as sqlgen_mod
import app.vanna_ai.analyst as analyst_mod
from app.agent.nodes.formatter import error_formatter_node
from app.agent.nodes.intent_analyzer import IntentAnalysisResult, intent_analyzer_node
from app.agent.nodes.validator import validator_node
from app.assistant import library as library_mod
from app.assistant.scopes import get_scope
from app.utils.sql_safety import unknown_columns

from tests.test_auth_and_assistant import client, db, login, pipeline  # noqa: F401 (fixtures)

TODAY = dt.date(2026, 11, 12)


@pytest.fixture
def daman():
    lib = library_mod.get_library()
    lib.set_insurer_source(lambda: [(12, "Daman")])
    yield
    lib.set_insurer_source(None)


@pytest.fixture
def sql_prompts(pipeline, monkeypatch):  # noqa: F811
    """Every message sent to the SQL model, per call; answers from `replies` in order."""
    calls, replies = [], []

    class LLM:
        def invoke(self, messages):
            calls.append([m.content for m in messages])
            sql = replies.pop(0) if replies else "SELECT COUNT(*) AS N FROM vw_Ins_Remittance r WHERE r.denied = 1"
            return type("R", (), {"content": sql})()

    monkeypatch.setattr(sqlgen_mod, "get_sql_llm", lambda: LLM())
    return calls, replies


def ask(client, scope, question):  # noqa: F811
    return client.post("/assistant/ask", json={"scope": scope, "question": question, "force_llm": True}).json()


# 1 + 3 + 4 ───────────────────────────────────────────────────────────────────

def test_sql_prompt_has_rules_join_notes_examples_and_exact_dates(client, sql_prompts, daman):  # noqa: F811
    calls, _ = sql_prompts
    login(client)
    ask(client, "denials", "denials by clinician for Daman last month")
    system, user = calls[0]
    # table business rules (vw_ins_remittance.yaml) and join notes
    assert "Rules: Received amount = SUM(CASE WHEN denied = 0" in system
    assert "-- " in system and "Aggregate remittance lines per claim_id" in system
    # closest saved question, filled in for THIS question's period and insurer
    assert "ins_denials_by_clinician" not in system           # ids are not shown, only Q + SQL
    assert "Top 10 doctors with the most denials last month for Daman" in system
    assert "r.company_id = 12" in system and "'2026-" in system
    # exact dates, worked out in Python
    assert "DATE RANGE:" in user and "\"last month\"" in user


def test_section_prompt_never_mentions_other_sections_tables(client, sql_prompts):  # noqa: F811
    calls, _ = sql_prompts
    login(client)
    ask(client, "denials", "denials by clinician this month")
    system = calls[0][0]
    for other in ("ServiceBillDetails", "PatientInsurance", "MedicinePrescription", "Complaints"):
        assert other not in system


def test_date_guidance_is_exact():
    g = sqlgen_mod._date_guidance("received amount last month", TODAY)
    assert ">= '2026-10-01' AND < '2026-11-01'" in g and ">= '2026-09-01' AND < '2026-10-01'" in g
    g = sqlgen_mod._date_guidance("pending claims by insurer", TODAY)
    assert ">= '2026-11-01' AND < '2026-12-01'" in g and "do not filter by date" in g


# 2 + 7 ───────────────────────────────────────────────────────────────────────

def test_intent_check_sees_only_the_sections_tables(monkeypatch):
    seen = {}

    def fake(prompt_value):
        seen["text"] = prompt_value.to_string()
        return IntentAnalysisResult(status="clear", confidence=0.9, reasoning="ok")

    monkeypatch.setattr(intent_mod, "get_intent_llm", lambda: RunnableLambda(fake))
    scope = get_scope("denials")
    intent_analyzer_node({"raw_query": "denial rate", "scope_key": "denials",
                          "scope_tables": list(scope.all_tables), "retrieved_tables": []})
    text = seen["text"]
    assert "vw_Ins_Remittance" in text and "SECTION: Denials" in text
    assert "MedicinePrescription" not in text and "ServiceBillDetails" not in text
    assert "is NOT a reason to ask" in text


def test_irrelevant_question_shows_the_models_reason():
    out = error_formatter_node({"intent_status": "irrelevant",
                                "clarification_question": "Billing data is in the Billing section."})
    assert out["final_response"]["message"] == "Billing data is in the Billing section."


# 6 ───────────────────────────────────────────────────────────────────────────

def test_unknown_columns():
    cols = {"appointment": {"id", "visitdate", "doctorid"}, "employee": {"id", "name"}}
    sql = ("WITH c AS (SELECT a.DoctorId, COUNT(*) AS n FROM Appointment a GROUP BY a.DoctorId) "
           "SELECT e.Name, c.n, x.whatever FROM c JOIN Employee e ON e.Id = c.DoctorId "
           "JOIN (SELECT 1 AS whatever) x ON 1 = 1")
    assert unknown_columns(sql, cols) == []                                  # CTE / derived columns ignored
    assert unknown_columns("SELECT a.VisitDat FROM Appointment a", cols) == ["a.VisitDat (appointment)"]
    assert unknown_columns("SELECT a.* FROM Appointment a", cols) == []


def test_invented_column_is_rejected_and_the_retry_is_told_why(client, sql_prompts):  # noqa: F811
    calls, replies = sql_prompts
    replies += ["SELECT SUM(r.paid_amount) AS Paid FROM vw_Ins_Remittance r",
                "SELECT SUM(r.amount) AS Paid FROM vw_Ins_Remittance r WHERE r.denied = 0"]
    login(client)
    reply = ask(client, "remittance", "total paid this month")["messages"][1]
    assert len(calls) == 2
    correction = calls[1][1]
    assert "Unknown column(s): r.paid_amount" in correction and "amount" in correction
    assert reply["payload"]["status"] == "success"


def test_validator_passes_good_sql_and_feeds_back_bad():
    tables = [{"table_name": "Appointment", "columns": [{"name": "Id"}, {"name": "VisitDate"}]}]
    ok = validator_node({"generated_sql": "SELECT a.VisitDate FROM Appointment a", "retrieved_tables": tables})
    assert ok["validation_result"]["passed"] and ok["last_db_error"] is None
    bad = validator_node({"generated_sql": "SELECT a.Visit FROM Appointment a", "retrieved_tables": tables})
    assert not bad["validation_result"]["passed"]
    assert "Use only these columns — Appointment: Id, VisitDate" in bad["last_db_error"]


# 8 ───────────────────────────────────────────────────────────────────────────

def test_explain_never_sends_patient_names(monkeypatch):
    sent = []

    class VN:
        fast_model = "x"

        def system_message(self, m):
            return m

        def user_message(self, m):
            return m

        def submit_prompt(self, messages, **kw):
            sent.append("\n".join(messages))
            if kw.get("json"):
                return '{"questions": ["What about [Patient Name 1]?"], "chart": null}'
            return "**Answer** [Patient Name 1] had the most visits."

    import app.vanna_ai.engine as engine_mod
    monkeypatch.setattr(engine_mod, "get_vanna_or_none", lambda: VN())
    monkeypatch.setattr(engine_mod, "context_for", lambda q, t=None: "")
    analyst_mod._cache.clear()
    rows = [{"PatientName": "Aisha Khan", "FileNo": "F-1001", "Doctor": "Dr. Raj", "Visits": 9},
            {"PatientName": "Omar Ali", "FileNo": "F-1002", "Doctor": "Dr. Raj", "Visits": 4}]
    out = analyst_mod.generate_analysis("visits per patient", "SELECT 1", list(rows[0]), rows)
    everything = "\n".join(sent)
    assert "Aisha" not in everything and "F-1001" not in everything
    assert "Dr. Raj" in everything                                  # business data still sent
    assert "Aisha Khan had the most visits" in out["analysis"]      # real name restored locally
    assert out["followup_questions"] == ["What about Aisha Khan?"]
