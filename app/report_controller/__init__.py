"""
app/report_controller/
───────────────────────
Reports page. One file per report; each runs its stored procedure and shapes the
data for its screen. The routes (GET/POST /api/reports...) are in
app/api/routes/insurance.py and work for every report listed here.

Each report file provides:
    KEY, TITLE, DESCRIPTION   shown in the report menu
    ROLES                     who may open it: None = every login, or e.g. ("superadmin", "admin")
    Params                    pydantic model of the report's filters (must have branch_id)
    run(params) -> dict       calls the SP (through run_procedure) and returns the raw data
    view(data, drill, page, page_size) -> dict   what the screen needs at that drill level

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


def report_menu(user) -> List[dict]:
    return [{"key": r.KEY, "title": r.TITLE, "description": r.DESCRIPTION}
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
