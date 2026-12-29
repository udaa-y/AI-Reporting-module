"""
app/report_controller/
───────────────────────
Reports page. One file per report; each runs its stored procedure and shapes the
data for its screen. The routes (GET/POST /api/reports...) are in
app/api/routes/insurance.py and work for every report listed here.

Each report file provides:
    KEY, TITLE, DESCRIPTION   shown in the report menu
    ROLES                     who may open it: None = every login, or e.g. ("superadmin", "admin")
    COMPARE_ROLES             who may use "Compare Branches" (leave out, with compare(), for no comparison)
    Params                    pydantic model of the report's filters (must have branch_id)
    run(params) -> dict       calls the SP (through run_procedure) and returns the raw data
    view(data, drill, page, page_size) -> dict   what the screen needs at that drill level
  Optional, for "Compare Branches":
    period_params(base, from_date, to_date) -> Params   filters for one compare period (all branches)
    compare(current, previous, branches, periods) -> dict   tables / line charts + `ai_input`
    COMPARE_NOTES             a few lines telling the AI what the report's numbers mean

Excel / PDF layouts are in app/report_export/<same file name>.py.

To add a report:  write app/report_controller/<name>.py, add it to REPORTS below,
add app/report_export/<name>.py, and a view in frontend/src/reports/.
"""

import datetime as dt
import logging
import time
from decimal import Decimal
from typing import Any, List, Sequence

from fastapi import HTTPException

from app.report_controller import ageing

logger = logging.getLogger(__name__)

# key -> report file. The order here is the order of the report menu.
REPORTS = {
    ageing.KEY: ageing,
}

SLOW_PROCEDURE_MS = 10_000      # SPs slower than this are logged as warnings


def get_report(key: str, user) -> Any:
    """The report file for `key`, if it exists and this user may open it."""
    report = REPORTS.get(key)
    if report is None:
        raise HTTPException(404, f"Unknown report '{key}'.")
    if not can_open(report, user):
        raise HTTPException(403, "You do not have access to this report.")
    return report


def can_open(report, user) -> bool:
    roles = getattr(report, "ROLES", None)
    return roles is None or user.role in roles


def can_compare(report, user) -> bool:
    roles = getattr(report, "COMPARE_ROLES", None)
    return hasattr(report, "compare") and roles is not None and user.role in roles and can_open(report, user)


def report_menu(user) -> List[dict]:
    return [{"key": r.KEY, "title": r.TITLE, "description": r.DESCRIPTION, "can_compare": can_compare(r, user)}
            for r in REPORTS.values() if can_open(r, user)]


# ── Running a stored procedure ────────────────────────────────────────────────

def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def run_procedure(name: str, sql: str, params: Sequence[Any]) -> List[dict]:
    """
    Runs `sql` (e.g. "EXEC dbo.MySP @A = ?, @B = ?") and returns EVERY result set
    the SP sends back, in order: [{"columns": [...], "rows": [{column: value}, ...]}, ...].
    Blocking: call it with run_in_threadpool.
    """
    from app.db.sqlserver import get_engine

    start = time.perf_counter()
    conn = get_engine().raw_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, list(params))
        sets: List[dict] = []
        while True:
            if cursor.description:                       # a SELECT result (not a row count)
                columns = [c[0] for c in cursor.description]
                rows = [{c: _plain(v) for c, v in zip(columns, row)} for row in cursor.fetchall()]
                sets.append({"columns": columns, "rows": rows})
            if not cursor.nextset():
                break
        cursor.close()
    finally:
        conn.close()                                     # back to the pool
    ms = (time.perf_counter() - start) * 1000
    logger.log(logging.WARNING if ms > SLOW_PROCEDURE_MS else logging.INFO,
               "[Reports] %-12s %7.0f ms  %s result set(s)  %s", name, ms,
               "/".join(str(len(s["rows"])) for s in sets) or "0", [p for p in params])
    return sets


def find_result(sets: List[dict], *columns: str) -> List[dict]:
    """
    Rows of the first result set that has all of `columns`. Finding sets by their
    columns (not their position) keeps a report working if the SP adds or
    reorders result sets.
    """
    for result in sets:
        if all(c in result["columns"] for c in columns):
            return result["rows"]
    found = [r["columns"] for r in sets]
    raise RuntimeError(f"The stored procedure returned no result set with columns {list(columns)}; got {found}")


# ── AI findings for "Compare Branches" ────────────────────────────────────────
# One small call per comparison: the report's compact summary (no claim lines, no
# patient data) in, a short write-up out. The route caches the answer.

INSIGHT_MAX_TOKENS = 380
INSIGHT_SYSTEM = (
    "You are a healthcare revenue-cycle analyst writing for clinic managers. Use ONLY the numbers in the data; "
    "never invent or estimate figures. Amounts are AED; write them like AED 12,400 or AED 1.2M. Be specific and brief."
)
INSIGHT_FORMAT = (
    "Write, in plain text:\n"
    "1) One headline sentence on the overall change.\n"
    "2) 3 to 5 lines starting with '- ': best and worst branch, where ageing got better or worse "
    "(name the buckets), and which insurers drive it.\n"
    "3) One line starting with 'Action: ' with the most useful next step.\n"
    "At most 160 words. No markdown headings or bold."
)


async def write_insight(report, ai_input: dict) -> dict:
    """{"text", "model", "input_tokens", "output_tokens"} — raises if the AI is not set up or fails."""
    import json

    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI

    from app.config import get_settings

    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("The OpenAI key is not set (OPENAI_API_KEY).")
    model = settings.summary_model or settings.llm_intent_model
    kwargs = {"model": model, "temperature": 0.2, "api_key": settings.openai_api_key,
              "max_tokens": INSIGHT_MAX_TOKENS, "timeout": 40}
    if settings.clean_openai_base_url:
        kwargs["base_url"] = settings.clean_openai_base_url
    data = json.dumps(ai_input, separators=(",", ":"), ensure_ascii=False)
    start = time.perf_counter()
    resp = await ChatOpenAI(**kwargs).ainvoke([
        SystemMessage(content=INSIGHT_SYSTEM),
        HumanMessage(content=f"{getattr(report, 'COMPARE_NOTES', '')}\nDATA: {data}\n\n{INSIGHT_FORMAT}"),
    ])
    usage = getattr(resp, "usage_metadata", None) or {}
    logger.info("[Reports] %s insight: %s, %d in / %d out tokens, %.1f s", report.KEY, model,
                usage.get("input_tokens", 0), usage.get("output_tokens", 0), time.perf_counter() - start)
    text = (resp.content or "").strip()
    if not text:
        raise RuntimeError("The AI returned an empty answer.")
    return {"text": text, "model": model, "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens")}
