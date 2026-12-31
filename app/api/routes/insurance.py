"""
app/api/routes/insurance.py
────────────────────────────
Insurance page: KPIs, claims trend (drill-down), insurance company performance
and Excel / PDF export. Fixed SQL only (no LLM) — every query is in
app/insurance/queries.py.

  GET  /api/insurance/kpis        KPI cards + claim status + amount flow
  GET  /api/insurance/meta        metrics, filters, breakdowns and their options
  POST /api/insurance/series      trend chart data for one drill level
  POST /api/insurance/list        claim / bill / remittance lines (deepest drill level)
  POST /api/insurance/companies   insurance company performance
  POST /api/insurance/export/{xlsx|pdf}

Branch: non-Super-Admins are always held to their own branch (resolve_branch).
"""

import asyncio
import datetime as dt
import json
import logging
import time
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import bindparam, text

from app.api.routes.dashboard import comparison_range
from app.dashboard.time_buckets import (
    DRILL_TO, MAX_BUCKETS, auto_granularity, bucket_sql, buckets, count_buckets,
)
from app.db.sqlserver import get_db_session
from app.insurance import queries as Q
from app.security.auth import CurrentUser, require_user, resolve_branch

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/insurance", tags=["Insurance"])

TOP_N_SERIES = 7
CACHE_TTL_SECONDS = 300          # results reused for 5 minutes (switching back to a range is instant)
SLOW_QUERY_MS = 3000             # queries slower than this are logged as warnings
MAX_RANGE_DAYS = 3660
EXPORT_MAX_ROWS = 20000          # claim lines in an Excel export
_cache: Dict[str, Tuple[float, Any]] = {}


# ── Request models ────────────────────────────────────────────────────────────

class InsuranceQuery(BaseModel):
    from_date: dt.date
    to_date: dt.date
    branch_id: Optional[int] = None
    filters: Dict[str, List[Any]] = Field(default_factory=dict, description="{dimension_key: [values]}")


class SeriesRequest(InsuranceQuery):
    metric: str = Q.DEFAULT_METRIC
    granularity: Literal["auto", "day", "week", "month", "year"] = "auto"
    breakdown: Optional[str] = None
    compare: Literal["period", "year", "none"] = "period"


class ListRequest(InsuranceQuery):
    metric: str = Q.DEFAULT_METRIC
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=200)


class ExportRequest(InsuranceQuery):
    """The page as the user sees it: page range for KPIs/companies, drill level for the trend."""
    compare: Literal["period", "year", "none"] = "period"
    metric: str = Q.DEFAULT_METRIC
    breakdown: Optional[str] = None
    level_from: Optional[dt.date] = None
    level_to: Optional[dt.date] = None
    granularity: Literal["auto", "day", "week", "month", "year", "list"] = "auto"
    branch_label: str = ""
    filter_labels: Dict[str, List[str]] = Field(default_factory=dict)
    images: Dict[str, str] = Field(default_factory=dict, description="{chart: PNG data URL}")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def _fetch(name: str, sql: str, params: dict, expanding: List[str] = ()) -> List[dict]:
    """Run one query (name is for logs). The only function that touches the database."""
    stmt = text(sql)
    if expanding:
        stmt = stmt.bindparams(*(bindparam(n, expanding=True) for n in expanding))
    start = time.perf_counter()
    with get_db_session() as session:
        rows = [{k: _plain(v) for k, v in row.items()}
                for row in session.execute(stmt, params).mappings().all()]
    ms = (time.perf_counter() - start) * 1000
    # Every query's time is logged; slow ones as warnings so they stand out.
    logger.log(logging.WARNING if ms > SLOW_QUERY_MS else logging.INFO,
               "[Insurance] %-18s %7.0f ms  %d row(s)  %s → %s", name, ms, len(rows),
               params.get("date_from") or params.get("cur_from"), params.get("date_to") or params.get("cur_to"))
    return rows


async def _run(name: str, sql: str, params: dict, expanding: List[str] = ()) -> List[dict]:
    return await run_in_threadpool(_fetch, name, sql, params, list(expanding))


async def _gather(what: str, *jobs):
    try:
        return await asyncio.gather(*jobs)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("[Insurance] %s failed: %s", what, exc)
        reason = str(getattr(exc, "orig", exc)).splitlines()[0][:300]
        raise HTTPException(503, f"Could not load {what}: {reason}")


def _cached(key: str):
    hit = _cache.get(key)
    return hit[1] if hit and time.monotonic() - hit[0] < CACHE_TTL_SECONDS else None


def _store(key: str, value: Any) -> Any:
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.monotonic(), value)
    return value


def _key(prefix: str, model: BaseModel) -> str:
    return prefix + json.dumps(model.model_dump(mode="json", exclude={"images"}), sort_keys=True, default=str)


def _check_range(from_date: dt.date, to_date: dt.date) -> None:
    if from_date > to_date:
        raise HTTPException(400, "from_date must be on or before to_date.")
    if (to_date - from_date).days + 1 > MAX_RANGE_DAYS:
        raise HTTPException(400, f"Date range is limited to {MAX_RANGE_DAYS} days.")


def _validate(q: InsuranceQuery, metric: Optional[str] = None) -> None:
    _check_range(q.from_date, q.to_date)
    unknown = [k for k in q.filters if k not in Q.DIMENSIONS or not Q.DIMENSIONS[k].filter]
    if unknown:
        raise HTTPException(400, f"Unknown filter(s): {', '.join(unknown)}")
    if metric is not None and metric not in Q.METRICS:
        raise HTTPException(400, f"Unknown metric: {metric}")


def _where(q: InsuranceQuery, date_from: dt.date, date_to: dt.date) -> Tuple[str, dict, List[str], set]:
    """WHERE over a source (alias s): date range + branch + filters. Values are always bound."""
    clauses = ["s.dt >= :date_from AND s.dt < :date_to"]
    params: Dict[str, Any] = {"date_from": date_from, "date_to": date_to + dt.timedelta(days=1)}
    if q.branch_id is not None:
        clauses.append("s.branch_id = :branch_id")
        params["branch_id"] = q.branch_id
    expanding, joins = [], set()
    for key, values in q.filters.items():
        if not values:
            continue
        dim = Q.DIMENSIONS[key]
        real = [v for v in values if v != Q.NULL_TOKEN]
        parts = []
        if real:
            name = f"f_{key}"
            params[name] = real
            expanding.append(name)
            parts.append(dim.filter_sql.format(param=name) if dim.filter_sql else f"{dim.value_sql} IN :{name}")
        if Q.NULL_TOKEN in values:
            parts.append(dim.null_sql or f"{dim.value_sql} IS NULL")
        clauses.append("(" + " OR ".join(parts) + ")")
    return " AND ".join(clauses), params, expanding, joins


def _label_joins(keys) -> str:
    return "\n".join(Q.LABEL_JOINS[k] for k in Q.LABEL_JOINS if k in keys)


def _ranges(from_date: dt.date, to_date: dt.date, compare: str) -> dict:
    prev_from, prev_to = comparison_range(from_date, to_date, "period" if compare == "none" else compare)
    one = dt.timedelta(days=1)
    return {"cur_from": from_date, "cur_to": to_date + one, "prev_from": prev_from, "prev_to": prev_to + one,
            "prev": (prev_from, prev_to)}


def _pct(part, whole) -> Optional[float]:
    return round(part / whole * 100, 1) if whole else None


# ── KPIs ──────────────────────────────────────────────────────────────────────

# KPI queries run a few at a time (each card × 2 periods) so a page load never takes
# every connection in the pool.
_KPI_PARALLEL = 6


async def compute_kpis(from_date: dt.date, to_date: dt.date, compare: str, branch_id: Optional[int]) -> dict:
    """Every Kpi in kpi_queries.KPI_CARDS, for the range and the comparison range."""
    cache_key = f"kpis:{from_date}:{to_date}:{compare}:{branch_id}"
    hit = _cached(cache_key)
    if hit:
        return hit
    prev_from, prev_to = comparison_range(from_date, to_date, "period" if compare == "none" else compare)
    one = dt.timedelta(days=1)
    periods = {
        "cur": {"date_from": from_date, "date_to": to_date + one, "branch_id": branch_id},
        "prev": {"date_from": prev_from, "date_to": prev_to + one, "branch_id": branch_id},
    }
    gate = asyncio.Semaphore(_KPI_PARALLEL)

    async def value(kpi, period):
        async with gate:
            rows = await _run(f"kpi:{kpi.key}:{period}", kpi.sql, periods[period])
        v = rows[0].get("value") if rows else None
        return None if v is None and kpi.format == "percent" else (v or 0)

    start = time.perf_counter()
    jobs = [(k, p) for k in Q.KPI_CARDS for p in ("cur", "prev")]
    results = await _gather("insurance KPIs", *(value(k, p) for k, p in jobs))
    now, before = {}, {}
    for (k, p), v in zip(jobs, results):
        (now if p == "cur" else before)[k.key] = v

    kpis = []
    for k in Q.KPI_CARDS:
        if not k.card:
            continue
        value_, previous = now.get(k.key), before.get(k.key)
        if k.format == "percent":       # rates change in percentage points
            change = round(value_ - previous, 1) if value_ is not None and previous is not None else None
            unit = "pts"
        else:
            change, unit = (round((value_ - previous) / previous * 100, 1) if previous else None), "%"
        kpis.append({"key": k.key, "label": k.label, "format": k.format, "description": k.description,
                     "better": k.better, "value": value_, "previous": previous,
                     "change_pct": change, "change_unit": unit})

    response = {
        "range": {"from": from_date.isoformat(), "to": to_date.isoformat(),
                  "days": (to_date - from_date).days + 1},
        "previous_range": {"from": prev_from.isoformat(), "to": prev_to.isoformat(),
                           "compare": "period" if compare == "none" else compare},
        "branch_id": branch_id,
        "kpis": kpis,
        # Claim status donut and Amount flow bars (kpi_queries.STATUS_DONUT / AMOUNT_FLOW).
        "status": [{"key": key.replace("_claims", ""), "label": label, "value": now.get(key, 0)}
                   for key, label in Q.STATUS_DONUT],
        "amounts": [{"key": key, "label": label, "value": now.get(key, 0)} for key, label in Q.AMOUNT_FLOW],
        "query_time_ms": round((time.perf_counter() - start) * 1000),
    }
    return _store(cache_key, response)


@router.get("/kpis")
async def get_kpis(
    from_date: dt.date = Query(...), to_date: dt.date = Query(...),
    compare: Literal["period", "year"] = Query("period"),
    branch_id: Optional[int] = Query(None),
    user: CurrentUser = Depends(require_user),
):
    branch_id = resolve_branch(user, branch_id)
    _check_range(from_date, to_date)
    return await compute_kpis(from_date, to_date, compare, branch_id)


# ── Meta ──────────────────────────────────────────────────────────────────────

@router.get("/meta")
async def meta(branch_id: Optional[int] = Query(None), user: CurrentUser = Depends(require_user)):
    branch_id = resolve_branch(user, branch_id)
    cache_key = f"meta:{branch_id}"
    hit = _cached(cache_key)
    if hit:
        return hit
    params = {"branch_id": branch_id} if branch_id is not None else {}
    branch_sb = "AND sb.BranchId = :branch_id" if branch_id is not None else ""
    filter_keys = [k for k, d in Q.DIMENSIONS.items() if d.filter]
    lists = await _gather("filter options", *(
        _run(f"options_{k}", Q.DIMENSIONS[k].options_sql.format(branch_sb=branch_sb), params)
        for k in filter_keys))

    def options(rows):
        opts = [{"value": r["value"], "label": str(r["label"] if r["label"] not in (None, "") else r["value"]),
                 **({"parent": r["parent"]} if "parent" in r else {})}
                for r in rows if r["value"] is not None]
        return sorted(opts, key=lambda o: o["label"].lower()) + [{"value": Q.NULL_TOKEN, "label": Q.NULL_LABEL}]

    return _store(cache_key, {
        "metrics": [{"key": k, "label": m.label, "format": m.format, "date_label": m.date_label, "better": m.better}
                    for k, m in Q.METRICS.items()],
        "default_metric": Q.DEFAULT_METRIC,
        "filters": [{"key": k, "label": Q.DIMENSIONS[k].label, "options": options(rows),
                     **({"depends_on": Q.DIMENSIONS[k].depends_on} if Q.DIMENSIONS[k].depends_on else {})}
                    for k, rows in zip(filter_keys, lists)],
        "breakdowns": [{"key": k, "label": d.label} for k, d in Q.DIMENSIONS.items()
                       if d.breakdown and not (d.all_branches_only and branch_id is not None)],
        "granularities": ["year", "month", "week", "day"],
        "max_buckets": MAX_BUCKETS,
    })


# ── Trend series ──────────────────────────────────────────────────────────────

def _series_sql(req: SeriesRequest, granularity: str, date_from: dt.date, date_to: dt.date,
                breakdown: Optional[str]):
    metric = Q.METRICS[req.metric]
    where, params, expanding, joins = _where(req, date_from, date_to)
    bucket = bucket_sql(granularity, "s.dt")
    select_dim = group_dim = ""
    if breakdown:
        dim = Q.DIMENSIONS[breakdown]
        joins.update(dim.joins)
        select_dim = f", {dim.value_sql} AS dim_value, MAX({dim.label_expr}) AS dim_label"
        group_dim = f", {dim.value_sql}"
    sql = f"""
SELECT {bucket} AS bucket{select_dim}, {metric.agg} AS n
FROM ({Q.SOURCES[metric.source]}
) s
{_label_joins(joins)}
WHERE {where}
GROUP BY {bucket}{group_dim}"""
    return sql, params, expanding


async def compute_series(req: SeriesRequest) -> dict:
    cache_key = _key("series:", req)
    hit = _cached(cache_key)
    if hit:
        return hit
    metric = Q.METRICS[req.metric]
    granularity = auto_granularity(req.from_date, req.to_date) if req.granularity == "auto" else req.granularity
    if count_buckets(req.from_date, req.to_date, granularity) > MAX_BUCKETS:
        raise HTTPException(400, f"Too many {granularity}s in this range to chart. "
                                 "Choose a coarser grouping or a shorter range.")

    current_buckets = buckets(req.from_date, req.to_date, granularity)
    jobs = [_run("series", *_series_sql(req, granularity, req.from_date, req.to_date, req.breakdown))]
    prev_range = None
    if req.compare != "none":
        prev_from, prev_to = comparison_range(req.from_date, req.to_date, req.compare)
        prev_range = {"from": prev_from.isoformat(), "to": prev_to.isoformat(), "compare": req.compare}
        jobs.append(_run("series_previous", *_series_sql(req, granularity, prev_from, prev_to, None)))
    start = time.perf_counter()
    results = await _gather("the claims trend", *jobs)

    index = {b["key"]: i for i, b in enumerate(current_buckets)}
    totals = [0] * len(current_buckets)
    groups: Dict[Any, Dict[str, Any]] = {}
    for r in results[0]:
        i = index.get(str(r["bucket"])[:10])
        if i is None:
            continue
        n = r["n"] or 0
        totals[i] += n
        if req.breakdown:
            value = Q.NULL_TOKEN if r["dim_value"] is None else r["dim_value"]
            g = groups.setdefault(value, {
                "key": str(value),
                "name": Q.NULL_LABEL if r["dim_label"] in (None, "") else str(r["dim_label"]),
                "data": [0] * len(current_buckets), "total": 0})
            g["data"][i] += n
            g["total"] += n

    if req.breakdown:
        ranked = sorted(groups.values(), key=lambda g: g["total"], reverse=True)
        series_out = [{k: g[k] for k in ("key", "name", "data")} for g in ranked[:TOP_N_SERIES]]
        rest = ranked[TOP_N_SERIES:]
        if rest:
            other = [0] * len(current_buckets)
            for g in rest:
                other = [x + y for x, y in zip(other, g["data"])]
            series_out.append({"key": "__other__", "name": f"Other ({len(rest)})", "data": other})
    else:
        series_out = [{"key": req.metric, "name": metric.label, "data": totals}]

    previous = previous_total = None
    if prev_range:
        prev_buckets = buckets(dt.date.fromisoformat(prev_range["from"]),
                               dt.date.fromisoformat(prev_range["to"]), granularity)
        prev_index = {b["key"]: i for i, b in enumerate(prev_buckets)}
        prev_vals = [0] * len(prev_buckets)
        for r in results[1]:
            i = prev_index.get(str(r["bucket"])[:10])
            if i is not None:
                prev_vals[i] += r["n"] or 0
        previous = [prev_vals[i] if i < len(prev_vals) else None for i in range(len(current_buckets))]
        previous_total = sum(prev_vals)
        for i, b in enumerate(current_buckets):
            if i < len(prev_buckets):
                b["previous_label"] = prev_buckets[i]["label"]

    total = sum(totals)
    days = (req.to_date - req.from_date).days + 1
    peak_i = max(range(len(totals)), key=totals.__getitem__) if totals else None
    response = {
        "metric": {"key": req.metric, "label": metric.label, "format": metric.format,
                   "date_label": metric.date_label, "better": metric.better},
        "granularity": granularity,
        "drill_to": DRILL_TO[granularity],
        "range": {"from": req.from_date.isoformat(), "to": req.to_date.isoformat(), "days": days},
        "previous_range": prev_range,
        "buckets": current_buckets,
        "series": series_out,
        "totals": totals,
        "previous": previous,
        "summary": {
            "total": total,
            "previous_total": previous_total,
            "growth_pct": round((total - previous_total) / previous_total * 100, 1) if previous_total else None,
            "avg_per_day": round(total / days, 1),
            "avg_per_week": round(total / days * 7, 1),
            "avg_per_month": round(total / days * 30.44, 1),
            "peak": ({"label": current_buckets[peak_i]["label"], "value": totals[peak_i]}
                     if peak_i is not None and total else None),
        },
        "query_time_ms": round((time.perf_counter() - start) * 1000),
    }
    return _store(cache_key, response)


@router.post("/series")
async def series(req: SeriesRequest, user: CurrentUser = Depends(require_user)):
    req.branch_id = resolve_branch(user, req.branch_id)
    _validate(req, req.metric)
    if req.breakdown and (req.breakdown not in Q.DIMENSIONS or not Q.DIMENSIONS[req.breakdown].breakdown):
        raise HTTPException(400, f"Unknown breakdown: {req.breakdown}")
    return await compute_series(req)


# ── Drill-down list ───────────────────────────────────────────────────────────

def _list_columns(metric_key: str) -> list:
    source = Q.METRICS[metric_key].source
    return Q.LIST_COLUMNS.get(source, Q.LIST_COLUMNS["default"])


def _list_sql(req: InsuranceQuery, metric_key: str, date_from: dt.date, date_to: dt.date):
    metric = Q.METRICS[metric_key]
    where, params, expanding, joins = _where(req, date_from, date_to)
    if metric.list_where:
        where += f" AND {metric.list_where}"
    columns = _list_columns(metric_key)
    select = ",\n       ".join(f"{sql} AS {key}" for key, _, sql in columns)
    base = f"FROM ({Q.SOURCES[metric.source]}\n) s\n{_label_joins(set(Q.LIST_LABEL_JOINS) | joins)}\nWHERE {where}"
    return select, base, params, expanding, columns


async def fetch_list(req: InsuranceQuery, metric_key: str, date_from: dt.date, date_to: dt.date,
                     offset: int, limit: int, with_total: bool = True) -> dict:
    select, base, params, expanding, columns = _list_sql(req, metric_key, date_from, date_to)
    # offset/limit are validated ints, written into the SQL (some ODBC drivers reject bound OFFSET/FETCH).
    rows_sql = (f"SELECT {select}\n{base}\nORDER BY s.dt DESC, s.claim_id DESC\n"
                f"OFFSET {int(offset)} ROWS FETCH NEXT {int(limit)} ROWS ONLY")
    jobs = [_run("list", rows_sql, params, expanding)]
    if with_total:
        jobs.append(_run("list_count", f"SELECT COUNT(*) AS n {base}", params, expanding))
    results = await _gather("claim lines", *jobs)
    return {
        "columns": [{"key": k, "label": label} for k, label, _ in columns],
        "rows": results[0],
        "total": (results[1][0]["n"] if results[1] else 0) if with_total else len(results[0]),
    }


@router.post("/list")
async def claim_list(req: ListRequest, user: CurrentUser = Depends(require_user)):
    req.branch_id = resolve_branch(user, req.branch_id)
    _validate(req, req.metric)
    out = await fetch_list(req, req.metric, req.from_date, req.to_date,
                           (req.page - 1) * req.page_size, req.page_size)
    return {**out, "page": req.page, "page_size": req.page_size}


# ── Insurance company performance ─────────────────────────────────────────────

async def compute_companies(req: InsuranceQuery) -> dict:
    # The table compares companies, so the insurance-company and network filters are not
    # applied to it (doctor / department filters are).
    req = InsuranceQuery(from_date=req.from_date, to_date=req.to_date, branch_id=req.branch_id,
                         filters={k: v for k, v in req.filters.items() if k not in ("company", "network")})
    cache_key = _key("companies:", req)
    hit = _cached(cache_key)
    if hit:
        return hit
    where, params, expanding, _ = _where(req, req.from_date, req.to_date)
    rows = (await _gather("insurance company performance",
                          _run("companies", Q.COMPANY_PERFORMANCE.format(where=where), params, expanding)))[0]
    out = _company_rows(rows)
    sums = {k: sum(r[k] or 0 for r in out) for k in (
        "claims_submitted", "claimed_amount", "remitted_claims", "received_amount", "denied_claims",
        "resubmitted_claims", "pending_claims", "pending_amount")}
    totals = {**sums, "company": "Total",
              "denial_rate": _pct(sums["denied_claims"], sums["remitted_claims"]),
              "collection_rate": _pct(sums["received_amount"], sums["claimed_amount"])}
    return _store(cache_key, {"rows": out, "totals": totals, "columns": COMPANY_COLUMNS})


_COMPANY_SUMS = ("claims_submitted", "claimed_amount", "remitted_claims", "received_amount", "denied_claims",
                 "resubmitted_claims", "pending_claims", "pending_amount")


def _with_rates(r: dict) -> dict:
    days = r.get("avg_days_to_remittance")
    return {**r,
            "denial_rate": _pct(r["denied_claims"], r["remitted_claims"]),
            "collection_rate": _pct(r["received_amount"], r["claimed_amount"]),
            "avg_days_to_remittance": round(days, 1) if days is not None else None}


def _roll_up(parts: List[dict]) -> dict:
    """Sum of several rows; average days weighted by the claims behind each average."""
    out = {k: sum(p.get(k) or 0 for p in parts) for k in _COMPANY_SUMS}
    weighted = [(p["avg_days_to_remittance"], p.get("tat_claims") or 1)
                for p in parts if p.get("avg_days_to_remittance") is not None]
    weight = sum(w for _, w in weighted)
    out["avg_days_to_remittance"] = sum(d * w for d, w in weighted) / weight if weight else None
    out["tat_claims"] = sum(p.get("tat_claims") or 0 for p in parts)
    return out


def _company_rows(rows: List[dict]) -> List[dict]:
    """
    The SP returns one row per company x network; this gives one row per company with its
    networks under `networks` (biggest claimed amount first). Network names that differ only
    in letter case / spaces are merged; no network = "Not specified".
    """
    companies: Dict[Any, dict] = {}
    for r in rows:
        c = companies.setdefault(r.get("company_id"), {"name": r.get("company"), "networks": {}})
        c["name"] = c["name"] or r.get("company")
        raw = (r.get("network") or "").strip()
        n = c["networks"].setdefault(raw.lower(), {"label": raw or Q.NULL_LABEL, "parts": []})
        n["parts"].append(r)
    out = []
    for company_id, c in companies.items():
        networks = [_with_rates({**_roll_up(n["parts"]), "network": n["label"],
                                 "network_value": n["parts"][0].get("network") and n["label"],
                                 "company_id": company_id})
                    for n in c["networks"].values()]
        networks.sort(key=lambda r: (r["claimed_amount"], r["received_amount"]), reverse=True)
        has_networks = not (len(networks) == 1 and networks[0]["network"] == Q.NULL_LABEL)
        out.append(_with_rates({**_roll_up([p for n in c["networks"].values() for p in n["parts"]]),
                                "company_id": company_id, "company": c["name"] or Q.NULL_LABEL,
                                "has_networks": has_networks, "networks": networks if has_networks else []}))
    out.sort(key=lambda r: (r["claimed_amount"], r["received_amount"]), reverse=True)
    return out


# (key, header, format) — table and export columns.
COMPANY_COLUMNS = [
    {"key": "company", "label": "Insurance Company", "format": "text"},
    {"key": "claims_submitted", "label": "Claims Submitted", "format": "number"},
    {"key": "claimed_amount", "label": "Claimed (AED)", "format": "currency"},
    {"key": "remitted_claims", "label": "Claims Remitted", "format": "number"},
    {"key": "received_amount", "label": "Received (AED)", "format": "currency"},
    {"key": "denied_claims", "label": "Claims with Denials", "format": "number"},
    {"key": "denial_rate", "label": "Denial Rate", "format": "percent"},
    {"key": "collection_rate", "label": "Collection Rate", "format": "percent"},
    {"key": "resubmitted_claims", "label": "Resubmitted", "format": "number"},
    {"key": "pending_claims", "label": "Pending Claims", "format": "number"},
    {"key": "pending_amount", "label": "Pending (AED)", "format": "currency"},
    {"key": "avg_days_to_remittance", "label": "Avg Days to Remittance", "format": "decimal"},
]


@router.post("/companies")
async def companies(req: InsuranceQuery, user: CurrentUser = Depends(require_user)):
    req.branch_id = resolve_branch(user, req.branch_id)
    _validate(req)
    return await compute_companies(req)


# ── Export ────────────────────────────────────────────────────────────────────

@router.post("/export/{fmt}")
async def export(fmt: Literal["xlsx", "pdf"], req: ExportRequest, user: CurrentUser = Depends(require_user)):
    from app.insurance.export import build_pdf, build_xlsx

    req.branch_id = resolve_branch(user, req.branch_id)
    _validate(req, req.metric)
    level_from, level_to = req.level_from or req.from_date, req.level_to or req.to_date
    _check_range(level_from, level_to)
    is_list = req.granularity == "list"

    kpis = await compute_kpis(req.from_date, req.to_date,
                              "period" if req.compare == "none" else req.compare, req.branch_id)
    company_data = await compute_companies(req)
    trend = None
    if not is_list:
        trend = await compute_series(SeriesRequest(
            from_date=level_from, to_date=level_to, branch_id=req.branch_id, filters=req.filters,
            metric=req.metric, granularity=req.granularity, breakdown=req.breakdown, compare=req.compare))
    # Claim lines behind the trend (Excel: all of them up to a cap; PDF: only at the list level).
    lines = None
    if fmt == "xlsx" or is_list:
        cap = EXPORT_MAX_ROWS if fmt == "xlsx" else 300
        lines = await fetch_list(req, req.metric, level_from, level_to, 0, cap, with_total=True)
        lines["cap"] = cap

    context = {
        "title": "Insurance — KPIs & Company Performance",
        "branch": req.branch_label or ("All branches" if req.branch_id is None else f"Branch {req.branch_id}"),
        "range": (req.from_date, req.to_date),
        "level": (level_from, level_to),
        "generated_by": user.display_name,
        "filters": req.filter_labels,
        "metric": Q.METRICS[req.metric],
        "breakdown": Q.DIMENSIONS[req.breakdown].label if req.breakdown in Q.DIMENSIONS else None,
        "kpis": kpis, "trend": trend, "companies": company_data, "lines": lines,
        "images": req.images,
    }
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    if fmt == "xlsx":
        content = await run_in_threadpool(build_xlsx, context)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = await run_in_threadpool(build_pdf, context)
        media = "application/pdf"
    return Response(content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="insurance-report-{stamp}.{fmt}"'})


# ══ Reports page (Ageing report, …) ═══════════════════════════════════════════
# One set of routes for EVERY report; each report's own logic is in
# app/report_controller/<report>.py and its Excel / PDF layout in app/report_export/<report>.py.
#
#   GET  /api/reports                          reports this login may open (the report menu)
#   POST /api/reports/{report}                 run a report → data for the screen at one drill level
#   POST /api/reports/{report}/export/{xlsx|pdf}
#   POST /api/reports/{report}/compare         Compare Branches: tables + line charts (2 SP runs)
#   POST /api/reports/{report}/compare/insight AI findings on that comparison (1 small OpenAI call)
#
# Access: every report has ROLES in its file (None = every login). Admin and staff are
# always held to their own branch (resolve_branch), same as the Insurance page.

from app import report_controller as reports           # noqa: E402

reports_router = APIRouter(prefix="/api/reports", tags=["Reports"])


class ReportRequest(BaseModel):
    params: Dict[str, Any] = Field(default_factory=dict, description="The report's filters (see its Params)")
    drill: Dict[str, Any] = Field(default_factory=dict, description="Drill level, e.g. {company, network}")
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=500)


class ReportExportRequest(ReportRequest):
    branch_label: str = ""
    images: Dict[str, str] = Field(default_factory=dict, description="{chart: PNG data URL}")


def _report_params(report, req: ReportRequest, user: CurrentUser):
    raw = dict(req.params)
    raw["branch_id"] = resolve_branch(user, raw.get("branch_id"))
    try:
        params = report.Params(**raw)
        params.check()
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(400, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}")
    except ValueError as exc:                # the report's own check()
        raise HTTPException(400, str(exc))
    return params


async def _report_data(report, params) -> dict:
    """The SP's data, reused for 5 minutes (drilling down and exporting do not re-run the SP)."""
    key = f"report:{report.KEY}:" + params.model_dump_json()
    hit = _cached(key)
    if hit is not None:
        return hit
    try:
        data = await run_in_threadpool(report.run, params)
    except Exception as exc:
        logger.exception("[Reports] %s failed: %s", report.KEY, exc)
        reason = str(getattr(exc, "orig", exc)).splitlines()[0][:300]
        raise HTTPException(503, f"Could not load the {report.TITLE}: {reason}")
    return _store(key, data)


@reports_router.get("")
async def report_menu(user: CurrentUser = Depends(require_user)):
    return {"reports": reports.report_menu(user)}


@reports_router.post("/{report_key}")
async def run_report(report_key: str, req: ReportRequest, user: CurrentUser = Depends(require_user)):
    report = reports.get_report(report_key, user)
    params = _report_params(report, req, user)
    data = await _report_data(report, params)
    return report.view(data, req.drill, req.page, req.page_size)


@reports_router.post("/{report_key}/export/{fmt}")
async def export_report(report_key: str, fmt: Literal["xlsx", "pdf"], req: ReportExportRequest,
                        user: CurrentUser = Depends(require_user)):
    from app.report_export import build

    report = reports.get_report(report_key, user)
    params = _report_params(report, req, user)
    data = await _report_data(report, params)
    context = {
        "report": report, "params": params, "data": data, "drill": req.drill,
        "title": report.TITLE,
        "branch": req.branch_label or ("All branches" if params.branch_id is None else f"Branch {params.branch_id}"),
        "generated_by": user.display_name,
        "images": req.images,
    }
    content = await run_in_threadpool(build, report.KEY, fmt, context)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if fmt == "xlsx"
             else "application/pdf")
    return Response(content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{report.KEY}-report-{stamp}.{fmt}"'})


# ── Compare Branches (any report with compare() in its file) ──────────────────

MAX_COMPARE_BRANCHES = 8
INSIGHT_TTL_SECONDS = 1800       # same comparison within 30 minutes → no new OpenAI call
_insights: Dict[str, Tuple[float, dict]] = {}


class ComparePeriod(BaseModel):
    from_date: dt.date
    to_date: dt.date


class CompareRequest(BaseModel):
    params: Dict[str, Any] = Field(default_factory=dict, description="The report's other filters, as on screen")
    current: ComparePeriod
    previous: ComparePeriod
    branch_ids: List[int] = Field(default_factory=list, description="Empty = all branches (up to 8)")


def _period_label(p: ComparePeriod) -> str:
    return f"{p.from_date:%d %b %Y} – {p.to_date:%d %b %Y}"


async def _branches_for(ids: List[int]) -> List[dict]:
    sql = "SELECT BranchId AS id, BranchName AS name FROM dbo.BranchMaster{where} ORDER BY BranchName"
    rows = await _run("report branches", sql.format(where=" WHERE BranchId IN :ids" if ids else ""),
                      {"ids": ids} if ids else {}, ["ids"] if ids else [])
    if ids:                                          # keep the order the user picked
        by_id = {r["id"]: r for r in rows}
        rows = [by_id[i] for i in ids if i in by_id]
    if not rows:
        raise HTTPException(400, "None of the chosen branches exist.")
    if len(rows) > MAX_COMPARE_BRANCHES:
        raise HTTPException(400, f"Pick up to {MAX_COMPARE_BRANCHES} branches to compare.")
    return rows


async def _comparison(report_key: str, req: CompareRequest, user: CurrentUser) -> Tuple[Any, dict]:
    report = reports.get_report(report_key, user)
    if not reports.can_compare(report, user):
        raise HTTPException(403, "Compare Branches is not available for your login.")
    periods = {}
    for name, p in (("current", req.current), ("previous", req.previous)):
        _check_range(p.from_date, p.to_date)
        try:
            periods[name] = report.period_params(req.params, p.from_date, p.to_date)
            periods[name].check()
        except ValidationError as exc:
            first = exc.errors()[0]
            raise HTTPException(400, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    key = "compare:" + report.KEY + req.model_dump_json()
    hit = _cached(key)
    if hit is not None:
        return report, hit
    branches = await _branches_for(req.branch_ids)
    current, previous = await asyncio.gather(_report_data(report, periods["current"]),
                                             _report_data(report, periods["previous"]))
    labels = {"current": _period_label(req.current), "previous": _period_label(req.previous)}
    result = report.compare(current, previous, branches, labels)
    result["periods"] = {name: {"from": p.from_date.isoformat(), "to": p.to_date.isoformat(),
                                "as_of": periods[name].model_dump().get("as_of"), "label": labels[name]}
                         for name, p in (("current", req.current), ("previous", req.previous))}
    return report, _store(key, result)


@reports_router.post("/{report_key}/compare")
async def compare_branches(report_key: str, req: CompareRequest, user: CurrentUser = Depends(require_user)):
    from app.config import get_settings

    _, result = await _comparison(report_key, req, user)
    return {**{k: v for k, v in result.items() if k != "ai_input"},
            "insight_available": bool(get_settings().openai_api_key)}


@reports_router.post("/{report_key}/compare/insight")
async def compare_insight(report_key: str, req: CompareRequest, user: CurrentUser = Depends(require_user)):
    report, result = await _comparison(report_key, req, user)
    key = report.KEY + json.dumps(result["ai_input"], sort_keys=True, default=str)
    hit = _insights.get(key)
    if hit and time.monotonic() - hit[0] < INSIGHT_TTL_SECONDS:
        return {**hit[1], "cached": True}
    try:
        answer = await reports.write_insight(report, result["ai_input"])
    except Exception as exc:
        logger.warning("[Reports] %s insight failed: %s", report.KEY, exc)
        raise HTTPException(503, f"AI findings are unavailable right now: {str(exc)[:200]}")
    if len(_insights) > 200:
        _insights.clear()
    _insights[key] = (time.monotonic(), answer)
    return {**answer, "cached": False}
