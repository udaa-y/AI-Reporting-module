"""
app/report_export/ageing.py
────────────────────────────
Excel and PDF for the Ageing report (data from app/report_controller/ageing.py).

Excel: "Ageing Summary" (companies with their networks folded under them, using
       Excel's +/- outline), "Pending Claims" (every claim, with filters), "Charts".
PDF:   title, ageing totals, the chart, the company / network table, and the
       claims of the company (or network) open on screen, if any.
"""

from typing import List

from app.report_controller import ageing as R
from app.report_export import Pdf, Sheet, add_chart_sheet, cell_text, save

EXCEL_MAX_CLAIMS = 50_000
PDF_MAX_CLAIMS = 500


def _summary_rows(data: dict):
    """(kind, first column text, record) for companies, their networks, and the grand total."""
    out = []
    for c in data["companies"]:
        out.append(("company", c["company"], c))
        for n in c["networks"]:
            out.append(("network", n["network"], n))
    out.append(("total", "Total", R._sum(data["companies"])))
    return out


def _drill_title(drill: dict) -> str:
    return " › ".join(x for x in (drill.get("company"), drill.get("network")) if x)


# ── Excel ─────────────────────────────────────────────────────────────────────

def build_xlsx(ctx: dict) -> bytes:
    from openpyxl import Workbook

    data = ctx["data"]
    wb = Workbook()

    # Summary: company rows, network rows grouped under them (click +/- in Excel to fold).
    s = Sheet(wb.active)
    s.ws.title = "Ageing Summary"
    s.ws.sheet_properties.outlinePr.summaryBelow = False
    row = s.title(f"{ctx['title']} — Pending claims", ctx)
    cols = R.SUMMARY_COLUMNS
    s.header(row, ["Insurance Company / Network"] + [c["label"] for c in cols])
    head_row = row
    formats = ["text"] + [c["format"] for c in cols]
    for kind, name, rec in _summary_rows(data):
        row += 1
        values = [name] + [rec[c["key"]] for c in cols]
        if kind == "company":
            s.row(row, values, formats, bold=True, fill=s.group_fill)
        elif kind == "network":
            s.row(row, values, formats, outline=1, indent=2)
        else:
            s.row(row, values, formats, bold=True, fill=s.total_fill)
    s.ws.freeze_panes = s.ws.cell(row=head_row + 1, column=2)
    s.widths([40] + [16] * len(cols))
    s.ws.cell(row=row + 2, column=1, value="Within 30 = Total Amount minus the four 'Over' columns. "
              "Over 30 = 31–60 days, Over 60 = 61–90, Over 90 = 91–120, Over 120 = more than 120 days "
              "since first submission.").font = s.Font(italic=True, color="5B6F8A")

    # Every pending claim.
    claims = sorted(data["claims"], key=lambda r: (r["company"] or "", r["network"] or "", -(r["pending_days"] or 0)))
    c = Sheet(wb.create_sheet("Pending Claims"))
    row = c.title(f"Pending claims · aged as of {cell_text(data['as_of'], 'date')}")
    if len(claims) > EXCEL_MAX_CLAIMS:
        c.ws.cell(row=2, column=1, value=f"First {EXCEL_MAX_CLAIMS:,} of {len(claims):,} claims.").font = \
            c.Font(color="C2352B")
        claims = claims[:EXCEL_MAX_CLAIMS]
    cols = R.CLAIM_COLUMNS
    c.header(row, [x["label"] for x in cols])
    head_row = row
    for rec in claims:
        row += 1
        c.row(row, [rec[x["key"]] for x in cols], [x["format"] for x in cols])
    from openpyxl.utils import get_column_letter
    c.ws.freeze_panes = c.ws.cell(row=head_row + 1, column=2)
    c.ws.auto_filter.ref = f"A{head_row}:{get_column_letter(len(cols))}{max(row, head_row + 1)}"
    c.widths([{"services": 40, "patient": 24, "doctor": 22, "company": 28}.get(x["key"], 15) for x in cols])

    add_chart_sheet(wb, ctx["images"])
    return save(wb)


# ── PDF ───────────────────────────────────────────────────────────────────────

def build_pdf(ctx: dict) -> bytes:
    data, drill = ctx["data"], ctx["drill"] or {}
    pdf = Pdf(ctx)
    pdf.title_band()

    totals = R._sum(data["companies"])
    pdf.heading("Pending amount by age")
    buckets = R.BUCKETS
    pdf.table(["Pending Claims", "Total Amount"] + [f"{b['label']} ({b['days']})" for b in buckets],
              [[cell_text(totals["claims"], "number"), cell_text(totals["total"], "currency")]
               + [cell_text(totals[b["key"]], "currency") for b in buckets]],
              ["number", "currency"] + ["currency"] * len(buckets))
    pdf.chart("ageing")

    pdf.heading("Insurance companies and networks")
    cols = R.SUMMARY_COLUMNS
    rows, bold, shaded = [], [], []
    for kind, name, rec in _summary_rows(data):
        if kind == "company":
            bold.append(len(rows))
            shaded.append(len(rows))
        rows.append([("      " + name) if kind == "network" else name]
                    + [cell_text(rec[c["key"]], c["format"]) for c in cols])
    if len(rows) == 1:
        pdf.note("No pending claims for these filters.")
    else:
        pdf.table(["Insurance Company / Network"] + [c["label"] for c in cols], rows,
                  ["text"] + [c["format"] for c in cols], bold_rows=bold, shaded_rows=shaded, total_last=True,
                  col_widths=_widths(pdf, len(cols)))
        pdf.note("Network rows are listed under their company. Within 30 = Total Amount minus the 'Over' columns.")

    # Claims of what is open on screen.
    if drill.get("company"):
        claims = R.claims_for(data, drill.get("company"), drill.get("network"))
        claims.sort(key=lambda r: -(r["pending_days"] or 0))
        pdf.page_break()
        pdf.heading(f"Pending claims — {_drill_title(drill)} ({len(claims):,})")
        if len(claims) > PDF_MAX_CLAIMS:
            pdf.note(f"Oldest {PDF_MAX_CLAIMS:,} of {len(claims):,} claims; the Excel file has all of them.")
            claims = claims[:PDF_MAX_CLAIMS]
        keys = ["claim_id", "patient", "network", "submission_date", "last_remittance",
                "claimed", "paid", "written_off", "pending", "pending_days", "age"]
        cols = [x for k in keys for x in R.CLAIM_COLUMNS if x["key"] == k]
        pdf.table([x["label"] for x in cols], [[cell_text(r[x["key"]], x["format"]) for x in cols] for r in claims],
                  [x["format"] for x in cols])
    else:
        pdf.note("Claim lines: open a company or network on screen to include its claims here; "
                 "the Excel file always has every pending claim.")
    return pdf.render()


def _widths(pdf: Pdf, n: int) -> List[float]:
    first = pdf.width * 0.24
    return [first] + [(pdf.width - first) / n] * n
