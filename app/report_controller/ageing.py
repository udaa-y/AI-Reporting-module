"""
app/report_controller/ageing.py
────────────────────────────────
Ageing report: PENDING claims by insurance company → network → claims.
Stored procedure: dbo.SP_Ageing_Report_V2 (scripts/sql/007_ageing_report_SP.sql).

The SP returns 4 result sets: settled network breakdown, settled claims, pending
network breakdown, pending claims. Only the two PENDING sets are used here; they
are picked by their column names (see PENDING_NETWORKS / PENDING_CLAIMS), so
the order of the sets does not matter.

Drill levels (view):
    {}                                   companies, each with its networks (the dropdown)
    {"company": X}                       claims of company X (all networks)
    {"company": X, "network": Y}         claims of company X in network Y
"""

import datetime as dt
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

KEY = "ageing"
TITLE = "Ageing Report"
DESCRIPTION = "Pending insurance claims by company and network, aged Over 30 / 60 / 90 / 120 days"
ROLES = None            # None = every login. Example: ("superadmin", "admin")
COMPARE_ROLES = ("superadmin",)     # who sees "Compare Branches" (admins / staff only see one branch)

PROCEDURE = ("EXEC dbo.SP_Ageing_Report_V2 @SubmissionFromDate = ?, @SubmissionToDate = ?, "
             "@BranchId = ?, @AsOfDate = ?")

UNKNOWN = "Unknown"     # the SP's name for a missing company / network

# Age buckets as the SP defines them (AgeBucket / AGE). "Within 30" is not a column of
# the SP's network result set: it is Total Amount minus the four "Over" columns.
BUCKETS = [
    {"key": "within_30", "label": "Within 30", "days": "0–30 days",    "column": None},
    {"key": "over_30",   "label": "Over 30",   "days": "31–60 days",   "column": "Over 30"},
    {"key": "over_60",   "label": "Over 60",   "days": "61–90 days",   "column": "Over 60"},
    {"key": "over_90",   "label": "Over 90",   "days": "91–120 days",  "column": "Over 90"},
    {"key": "over_120",  "label": "Over 120",  "days": "over 120 days", "column": "Over 120"},
]

# Columns of the company / network table (on screen and in the exports).
SUMMARY_COLUMNS = [
    {"key": "claims", "label": "Pending Claims", "format": "number"},
    {"key": "total", "label": "Total Amount", "format": "currency"},
] + [{"key": b["key"], "label": b["label"], "format": "currency", "hint": b["days"]} for b in BUCKETS]

# SP column → key, for the claim lines (deepest level).
CLAIM_COLUMNS = [
    {"key": "claim_id",          "column": "Claim Id",             "label": "Claim ID",          "format": "text"},
    {"key": "patient",           "column": "Patient Name",         "label": "Patient",           "format": "text"},
    {"key": "doctor",            "column": "Doctor Name",          "label": "Doctor",            "format": "text"},
    {"key": "company",           "column": "Insurance Company",    "label": "Insurance Company", "format": "text"},
    {"key": "network",           "column": "Network",              "label": "Network",           "format": "text"},
    {"key": "submission_date",   "column": "Submission Date",      "label": "Submitted",         "format": "date"},
    {"key": "last_remittance",   "column": "Last Remittance Date", "label": "Last Remittance",   "format": "date"},
    {"key": "claimed",           "column": "Claimed Amount",       "label": "Claimed",           "format": "currency"},
    {"key": "paid",              "column": "Paid Amount",          "label": "Paid",              "format": "currency"},
    {"key": "written_off",       "column": "Written Off Amount",   "label": "Written Off",       "format": "currency"},
    {"key": "pending",           "column": "Pending Amount",       "label": "Pending",           "format": "currency"},
    {"key": "denied_services",   "column": "Denied Services",      "label": "Denied Services",   "format": "number"},
    {"key": "pending_days",      "column": "Pending Days",         "label": "Pending Days",      "format": "number"},
    {"key": "age",               "column": "AGE",                  "label": "Age",               "format": "text"},
]

# Columns that identify the two pending result sets.
PENDING_NETWORKS = ("Insurance Company", "Network", "Pending Claims", "Total Amount")
PENDING_CLAIMS = ("Claim Id", "Pending Amount", "Pending Days")


class Params(BaseModel):
    """Filters of the report. Claims whose FIRST submission is in from_date..to_date (both included)."""
    from_date: dt.date
    to_date: dt.date
    as_of: Optional[dt.date] = Field(None, description="Age claims on this date; empty = today")
    branch_id: Optional[int] = None

    def check(self) -> None:
        if self.from_date > self.to_date:
            raise ValueError("The submission 'from' date must be on or before the 'to' date.")
        if self.as_of and self.as_of < self.from_date:
            raise ValueError("The 'as of' date cannot be before the first submission date.")

    def labels(self) -> Dict[str, str]:
        """Filter lines printed on the exports."""
        return {"Submitted": f"{self.from_date:%d %b %Y} – {self.to_date:%d %b %Y}",
                "Aged as of": f"{(self.as_of or dt.date.today()):%d %b %Y}"}


# ── Data ──────────────────────────────────────────────────────────────────────

def run(params: Params) -> dict:
    """Runs the SP once; everything the screen and exports show comes from this."""
    from app.report_controller import find_result, run_procedure

    sets = run_procedure(KEY, PROCEDURE, [
        params.from_date, params.to_date,
        -1 if params.branch_id is None else params.branch_id,      # the SP's "all branches"
        params.as_of,                                               # NULL → the SP uses today
    ])
    networks = [_network_row(r) for r in find_result(sets, *PENDING_NETWORKS)]
    claims = [{**{c["key"]: r.get(c["column"]) for c in CLAIM_COLUMNS}, "branch_id": r.get("Branch Id")}
              for r in find_result(sets, *PENDING_CLAIMS)]
    return {"companies": _companies(networks), "claims": claims,
            "as_of": (params.as_of or dt.date.today()).isoformat()}


def _num(v) -> float:
    return round(float(v or 0), 2)


def _network_row(r: dict) -> dict:
    row = {"company": r.get("Insurance Company") or UNKNOWN, "network": r.get("Network") or UNKNOWN,
           "claims": int(r.get("Pending Claims") or 0), "total": _num(r.get("Total Amount"))}
    for b in BUCKETS[1:]:
        row[b["key"]] = _num(r.get(b["column"]))
    row["within_30"] = round(row["total"] - sum(row[b["key"]] for b in BUCKETS[1:]), 2)
    return row


def _sum(rows: List[dict]) -> dict:
    out = {"claims": sum(r["claims"] for r in rows)}
    for c in SUMMARY_COLUMNS[1:]:
        out[c["key"]] = round(sum(r[c["key"]] for r in rows), 2)
    return out


def _companies(networks: List[dict]) -> List[dict]:
    """Network rows grouped under their company, biggest pending amount first."""
    grouped: Dict[str, List[dict]] = {}
    for n in networks:
        grouped.setdefault(n["company"], []).append(n)
    companies = []
    for name, rows in grouped.items():
        rows.sort(key=lambda r: (r["network"] == UNKNOWN, -r["total"]))
        # No dropdown when the company has no network information at all.
        has_networks = not (len(rows) == 1 and rows[0]["network"] == UNKNOWN)
        companies.append({"company": name, **_sum(rows), "has_networks": has_networks,
                          "networks": rows if has_networks else []})
    companies.sort(key=lambda c: -c["total"])
    return companies


def claims_for(data: dict, company: Optional[str] = None, network: Optional[str] = None) -> List[dict]:
    return [c for c in data["claims"]
            if (company is None or (c["company"] or UNKNOWN) == company)
            and (network is None or (c["network"] or UNKNOWN) == network)]


# ── Screen ────────────────────────────────────────────────────────────────────

def view(data: dict, drill: Dict[str, Any], page: int = 1, page_size: int = 25) -> dict:
    company, network = drill.get("company"), drill.get("network")
    if company is None:
        totals = _sum(data["companies"]) if data["companies"] else _sum([])
        return {
            "level": "companies",
            "as_of": data["as_of"],
            "columns": SUMMARY_COLUMNS,
            "buckets": [{k: b[k] for k in ("key", "label", "days")} for b in BUCKETS],
            "companies": data["companies"],
            "totals": totals,
        }
    rows = claims_for(data, company, network)
    rows.sort(key=lambda r: (-(r["pending_days"] or 0), r["claim_id"] or ""))     # oldest first
    start = (page - 1) * page_size
    return {
        "level": "claims",
        "company": company,
        "network": network,
        "columns": [{k: c[k] for k in ("key", "label", "format")} for c in CLAIM_COLUMNS],
        "rows": rows[start:start + page_size],
        "total_rows": len(rows),
        "page": page,
        "page_size": page_size,
        "totals": {"claimed": round(sum(_num(r["claimed"]) for r in rows), 2),
                   "paid": round(sum(_num(r["paid"]) for r in rows), 2),
                   "written_off": round(sum(_num(r["written_off"]) for r in rows), 2),
                   "pending": round(sum(_num(r["pending"]) for r in rows), 2)},
    }


# ── Compare Branches ──────────────────────────────────────────────────────────
# Used by POST /api/reports/ageing/compare (the panel itself is in ReportsPage.jsx).
# Everything is worked out from the SP's pending claim lines ([Branch Id] column):
# two SP runs (this period + compare period, all branches), split by branch here.

COMPARE_METRICS = [
    {"key": "claims", "label": "Pending claims", "format": "number", "better": "lower"},
    {"key": "total", "label": "Total pending", "format": "currency", "better": "lower"},
] + [{"key": b["key"], "label": b["label"], "format": "currency", "better": "lower", "hint": b["days"]}
     for b in BUCKETS]

AGE_KEY = {b["label"]: b["key"] for b in BUCKETS}          # SP's AGE text → bucket key
TOP_COMPANIES = 8          # companies in the "by insurance company" table
AI_TOP_COMPANIES = 4       # per branch, sent to the AI (keeps the prompt small)

# What the AI is told about this report (the data itself is sent as compact JSON).
COMPARE_NOTES = (
    "Report: insurance claims ageing. 'Pending' = claimed amount not yet paid or written off. "
    "Buckets by days since first submission: w30 = 0-30, o30 = 31-60, o60 = 61-90, o90 = 91-120, o120 = over 120. "
    "'now' = claims first submitted in this period, aged as of its end; 'before' = the same for the compare period. "
    "Lower pending is better; money moving into o90/o120 is worse (older claims are harder to collect)."
)


def period_params(base: Dict[str, Any], from_date: dt.date, to_date: dt.date) -> Params:
    """Filters for one compare period: all branches, aged as of the period's end (or today)."""
    return Params(**{**base, "from_date": from_date, "to_date": to_date,
                     "as_of": min(to_date, dt.date.today()), "branch_id": None})


def _empty() -> dict:
    return {"claims": 0, "total": 0.0, **{b["key"]: 0.0 for b in BUCKETS}, "companies": {}}


def _by_branch(data: dict, branch_ids: List[int]) -> Dict[int, dict]:
    out = {bid: _empty() for bid in branch_ids}
    for c in data["claims"]:
        acc = out.get(c.get("branch_id"))
        if acc is None:
            continue
        amount = _num(c["pending"])
        acc["claims"] += 1
        acc["total"] += amount
        acc[AGE_KEY.get(c["age"], "within_30")] += amount
        company = c["company"] or UNKNOWN
        acc["companies"][company] = acc["companies"].get(company, 0.0) + amount
    for acc in out.values():
        for k in ["total"] + [b["key"] for b in BUCKETS]:
            acc[k] = round(acc[k], 2)
    return out


def _pct(now, before) -> Optional[float]:
    return None if not before else round((now - before) / before * 100, 1)


def compare(current: dict, previous: dict, branches: List[dict], periods: Dict[str, str]) -> dict:
    """
    branches: [{id, name}] in the order to show; periods: {"current": label, "previous": label}.
    Returns the generic compare shape the panel draws (metrics table, line charts,
    breakdown table) plus `ai_input`, the compact summary sent to the AI.
    """
    ids = [b["id"] for b in branches]
    cur, prev = _by_branch(current, ids), _by_branch(previous, ids)
    keys = [m["key"] for m in COMPARE_METRICS]

    rows = [{"id": b["id"], "name": b["name"],
             "current": {k: cur[b["id"]][k] for k in keys},
             "previous": {k: prev[b["id"]][k] for k in keys},
             "change": {k: _pct(cur[b["id"]][k], prev[b["id"]][k]) for k in keys}}
            for b in branches]

    bucket_labels = [b["label"] for b in BUCKETS]
    charts = [
        {"key": "total", "title": "Total pending by branch",
         "subtitle": "Compare period → this period, one line per branch",
         "format": "currency", "categories": [periods["previous"], periods["current"]],
         "series": [{"name": b["name"], "group": b["id"],
                     "data": [prev[b["id"]]["total"], cur[b["id"]]["total"]]} for b in branches]},
        {"key": "profile", "title": "Ageing profile by branch",
         "subtitle": "Pending amount in each age bucket · solid = this period, dashed = compare period",
         "format": "currency", "categories": bucket_labels,
         "series": [{"name": b["name"], "group": b["id"], "data": [cur[b["id"]][k["key"]] for k in BUCKETS]}
                    for b in branches]
                   + [{"name": b["name"], "group": b["id"], "dashed": True,
                       "data": [prev[b["id"]][k["key"]] for k in BUCKETS]} for b in branches]},
    ]

    # Pending amount by insurance company: biggest companies (this period) across the chosen branches.
    totals: Dict[str, float] = {}
    for bid in ids:
        for name, amount in cur[bid]["companies"].items():
            totals[name] = totals.get(name, 0.0) + amount
    top = sorted(totals, key=lambda n: -totals[n])[:TOP_COMPANIES]
    breakdown = {
        "title": "Pending amount by insurance company",
        "subtitle": f"Top {len(top)} companies this period · change vs compare period",
        "format": "currency",
        "rows": [{"label": name, "cells": {str(bid): {
            "current": round(cur[bid]["companies"].get(name, 0.0), 2),
            "previous": round(prev[bid]["companies"].get(name, 0.0), 2),
            "change": _pct(cur[bid]["companies"].get(name, 0.0), prev[bid]["companies"].get(name, 0.0)),
        } for bid in ids}} for name in top],
    }

    # Compact numbers for the AI: whole AED, short keys, top insurers only.
    short = {"claims": "claims", "total": "total", "within_30": "w30", "over_30": "o30",
             "over_60": "o60", "over_90": "o90", "over_120": "o120"}

    def brief(acc):
        return {short[k]: round(acc[k]) for k in keys}

    ai_input = {
        "periods": {"now": periods["current"], "before": periods["previous"]},
        "branches": [{
            "name": b["name"], "now": brief(cur[b["id"]]), "before": brief(prev[b["id"]]),
            "top_insurers_now_vs_before": [
                [n, round(cur[b["id"]]["companies"][n]), round(prev[b["id"]]["companies"].get(n, 0))]
                for n in sorted(cur[b["id"]]["companies"], key=lambda n: -cur[b["id"]]["companies"][n])[:AI_TOP_COMPANIES]],
        } for b in branches],
    }
    return {"metrics": COMPARE_METRICS, "branches": rows, "charts": charts, "breakdown": breakdown,
            "ai_input": ai_input}
