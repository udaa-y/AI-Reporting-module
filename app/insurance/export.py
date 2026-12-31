"""
app/insurance/export.py
────────────────────────
Excel (openpyxl) and PDF (reportlab) reports for the Insurance page.

Both are built from the same `context` the route assembles (KPIs, trend, company
performance, claim lines, chart images from the browser), so they always match
what is on screen.  Requires:  pip install openpyxl reportlab
"""

import base64
import datetime as dt
import io
from typing import Any, Dict, List, Optional

CURRENCY = "AED"
NAVY, SKY, GRID, MUTED = "0B2E59", "2F8FE0", "E8EEF6", "5B6F8A"


# ── Formatting ────────────────────────────────────────────────────────────────

def fmt_value(value: Any, fmt: str) -> str:
    if value is None or value == "":
        return "—"
    if fmt == "currency":
        return f"{CURRENCY} {value:,.2f}"
    if fmt == "percent":
        return f"{value:.1f}%"
    if fmt == "decimal":
        return f"{value:,.1f}"
    if fmt == "number":
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    return str(value)


def fmt_change(kpi: dict) -> str:
    c = kpi.get("change_pct")
    if c is None:
        return "—"
    sign = "+" if c > 0 else ""
    return f"{sign}{c:.1f}{' pts' if kpi.get('change_unit') == 'pts' else '%'}"


def fmt_date(d) -> str:
    d = dt.date.fromisoformat(str(d)[:10]) if not isinstance(d, dt.date) else d
    return d.strftime("%d %b %Y")


def period_text(rng) -> str:
    a, b = rng
    return fmt_date(a) if a == b else f"{fmt_date(a)} – {fmt_date(b)}"


def filters_text(filters: Dict[str, List[str]]) -> str:
    active = [f"{k}: {', '.join(v)}" for k, v in filters.items() if v]
    return "; ".join(active) if active else "None"


def _png(data_url: Optional[str]) -> Optional[bytes]:
    if not data_url or "," not in data_url:
        return None
    try:
        return base64.b64decode(data_url.split(",", 1)[1])
    except Exception:
        return None


def _trend_rows(trend: dict) -> (List[str], List[List[Any]]):
    stacked = len(trend["series"]) > 1
    metric = trend["metric"]["label"]
    head = ["Period"] + ([s["name"] for s in trend["series"]] if stacked else []) + [metric]
    if trend.get("previous") is not None:
        head += ["Comparison", "Change %"]
    rows = []
    for i, b in enumerate(trend["buckets"]):
        row = [b["label"] + (" (partial)" if b.get("partial") else "")]
        if stacked:
            row += [s["data"][i] for s in trend["series"]]
        row.append(trend["totals"][i])
        if trend.get("previous") is not None:
            prev = trend["previous"][i]
            row += [prev, round((trend["totals"][i] - prev) / prev * 100, 1) if prev else None]
        rows.append(row)
    return head, rows


def comp_has_networks(comp: dict) -> bool:
    return any(r.get("networks") for r in comp["rows"])


def _company_lines(comp: dict) -> list:
    """("company" | "network" | "total", record) in table order: each company, then its networks."""
    lines = []
    for rec in comp["rows"]:
        lines.append(("company", rec))
        lines += [("network", n) for n in rec.get("networks") or []]
    return lines + [("total", comp["totals"])]


# ── Excel ─────────────────────────────────────────────────────────────────────

def build_xlsx(ctx: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=NAVY)
    total_fill = PatternFill("solid", fgColor=GRID)
    thin = Side(style="thin", color="D5DEEA")
    border = Border(bottom=thin)
    num_formats = {"currency": f'"{CURRENCY}" #,##0.00', "number": "#,##0", "percent": '0.0"%"',
                   "decimal": "#,##0.0", "date": "dd-mmm-yyyy"}

    def header(ws, row: int, labels: List[str]):
        for c, label in enumerate(labels, 1):
            cell = ws.cell(row=row, column=c, value=label)
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = 30

    def widths(ws, values: Dict[int, int]):
        for col, w in values.items():
            ws.column_dimensions[get_column_letter(col)].width = w

    # Summary
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = ctx["title"]
    ws["A1"].font = Font(bold=True, size=15, color=NAVY)
    info = [("Branch", ctx["branch"]), ("Period", period_text(ctx["range"])),
            ("Compared with", period_text((ctx["kpis"]["previous_range"]["from"], ctx["kpis"]["previous_range"]["to"]))),
            ("Filters (charts and company table)", filters_text(ctx["filters"])),
            ("Generated", f"{dt.datetime.now():%d %b %Y %H:%M} by {ctx['generated_by']}")]
    for i, (k, v) in enumerate(info, 3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True, color=MUTED)
        ws.cell(row=i, column=2, value=v)
    row = len(info) + 4
    header(ws, row, ["KPI", "Value", "Previous", "Change", "Definition"])
    for k in ctx["kpis"]["kpis"]:
        row += 1
        ws.cell(row=row, column=1, value=k["label"]).font = Font(bold=True)
        for col, v in ((2, k["value"]), (3, k["previous"])):
            cell = ws.cell(row=row, column=col, value=v)
            cell.number_format = num_formats.get(k["format"], "General")
        ws.cell(row=row, column=4, value=fmt_change(k))
        ws.cell(row=row, column=5, value=k["description"])
        for col in range(1, 6):
            ws.cell(row=row, column=col).border = border
    row += 2
    header(ws, row, ["Claim status", "Claims"])
    for s in ctx["kpis"]["status"]:
        row += 1
        ws.cell(row=row, column=1, value=s["label"])
        ws.cell(row=row, column=2, value=s["value"]).number_format = num_formats["number"]
    row += 2
    header(ws, row, ["Amount flow", f"Amount ({CURRENCY})"])
    for a in ctx["kpis"]["amounts"]:
        row += 1
        ws.cell(row=row, column=1, value=a["label"])
        ws.cell(row=row, column=2, value=a["value"]).number_format = num_formats["currency"]
    widths(ws, {1: 34, 2: 22, 3: 18, 4: 12, 5: 70})

    # Trend
    trend = ctx.get("trend")
    if trend:
        ws = wb.create_sheet("Trend")
        ws["A1"] = f"{trend['metric']['label']} by {trend['granularity']} · {period_text(ctx['level'])}"
        ws["A1"].font = Font(bold=True, size=13, color=NAVY)
        ws["A2"] = f"Dates: {trend['metric']['date_label']}" + (
            f" · Broken down by {ctx['breakdown']}" if ctx.get("breakdown") else "")
        ws["A2"].font = Font(color=MUTED)
        head, rows = _trend_rows(trend)
        header(ws, 4, head)
        fmt = num_formats["currency" if trend["metric"]["format"] == "currency" else "number"]
        for r, values in enumerate(rows, 5):
            for c, v in enumerate(values, 1):
                cell = ws.cell(row=r, column=c, value=v)
                if c > 1:
                    cell.number_format = '0.0"%"' if head[c - 1] == "Change %" else fmt
        total_row = 5 + len(rows)
        ws.cell(row=total_row, column=1, value="Total").font = Font(bold=True)
        for c in range(2, len(head) + 1):
            if head[c - 1] == "Change %":
                continue
            letter = get_column_letter(c)
            cell = ws.cell(row=total_row, column=c, value=f"=SUM({letter}5:{letter}{total_row - 1})")
            cell.number_format, cell.font = fmt, Font(bold=True)
        for c in range(1, len(head) + 1):
            ws.cell(row=total_row, column=c).fill = total_fill
        ws.freeze_panes = "B5"
        widths(ws, {c: (22 if c == 1 else 16) for c in range(1, len(head) + 1)})

    # Companies
    comp = ctx["companies"]
    ws = wb.create_sheet("Insurance Companies")
    ws["A1"] = f"Insurance company performance · {period_text(ctx['range'])}"
    ws["A1"].font = Font(bold=True, size=13, color=NAVY)
    cols = comp["columns"]
    header(ws, 3, [c["label"] for c in cols])
    # Each company, then its networks folded under it (Excel's +/- outline buttons).
    ws.sheet_properties.outlinePr.summaryBelow = False
    r = 3
    for kind, rec in _company_lines(comp):
        r += 1
        for c, col in enumerate(cols, 1):
            value = rec.get("network") if kind == "network" and col["key"] == "company" else rec.get(col["key"])
            cell = ws.cell(row=r, column=c, value=value)
            if col["format"] in num_formats:
                cell.number_format = num_formats[col["format"]]
            if kind == "total":
                cell.font, cell.fill = Font(bold=True), total_fill
            elif kind == "company" and comp_has_networks(comp):
                cell.font = Font(bold=True)
            elif kind == "network" and c == 1:
                cell.alignment = Alignment(indent=2)
        if kind == "network":
            ws.row_dimensions[r].outlineLevel = 1
    ws.freeze_panes = "B4"
    ws.auto_filter.ref = f"A3:{get_column_letter(len(cols))}{r - 1}"
    widths(ws, {c: (34 if c == 1 else 15) for c in range(1, len(cols) + 1)})

    # Claim lines
    lines = ctx.get("lines")
    if lines:
        ws = wb.create_sheet("Claim Lines")
        ws["A1"] = f"{ctx['metric'].label} — lines · {period_text(ctx['level'])}"
        ws["A1"].font = Font(bold=True, size=13, color=NAVY)
        if lines["total"] > len(lines["rows"]):
            ws["A2"] = f"First {len(lines['rows']):,} of {lines['total']:,} lines (newest first)."
            ws["A2"].font = Font(color="C2352B")
        cols = lines["columns"]
        header(ws, 3, [c["label"] for c in cols])
        for r, rec in enumerate(lines["rows"], 4):
            for c, col in enumerate(cols, 1):
                v = rec.get(col["key"])
                if col["key"] in ("date", "settlement_date") and v:
                    v = dt.date.fromisoformat(str(v)[:10])
                cell = ws.cell(row=r, column=c, value=v)
                if col["key"] in ("date", "settlement_date"):
                    cell.number_format = num_formats["date"]
                elif col["key"] == "amount":
                    cell.number_format = num_formats["currency"]
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = f"A3:{get_column_letter(len(cols))}{3 + len(lines['rows'])}"
        widths(ws, {c: 18 for c in range(1, len(cols) + 1)})

    # Charts (as shown on screen)
    images = [(k, _png(v)) for k, v in ctx["images"].items()]
    images = [(k, b) for k, b in images if b]
    if images:
        try:
            from openpyxl.drawing.image import Image as XLImage
            ws = wb.create_sheet("Charts")
            row = 1
            for _, data in images:
                img = XLImage(io.BytesIO(data))
                scale = min(1.0, 900 / img.width)
                img.width, img.height = img.width * scale, img.height * scale
                ws.add_image(img, f"A{row}")
                row += int(img.height / 20) + 2
        except Exception:      # Pillow missing: the data sheets are still complete
            pass

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ── PDF ───────────────────────────────────────────────────────────────────────

def build_pdf(ctx: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    navy, sky, grid, muted = (colors.HexColor("#" + c) for c in (NAVY, SKY, GRID, MUTED))
    page_w, page_h = landscape(A4)
    margin = 14 * mm
    width = page_w - 2 * margin

    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, textColor=colors.white, leading=21)
    sub = ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, textColor=colors.HexColor("#BFE3FF"), leading=13)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12.5, textColor=navy, leading=16,
                        spaceBefore=10, spaceAfter=6)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=8, textColor=muted, leading=10)
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.5, leading=9)
    cell_b = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold")
    cell_h = ParagraphStyle("cellh", parent=cell_b, textColor=colors.white)

    def esc(t) -> str:
        return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(muted)
        canvas.drawString(margin, 8 * mm, f"AI Reporting Module · {ctx['title']} · {ctx['branch']}")
        canvas.drawRightString(page_w - margin, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    def widths_for(formats):
        """Column widths in proportion to what they hold (names and amounts get more room)."""
        weight = {"text": 2.4, "currency": 1.6, "number": 1.1, "percent": 1.15, "decimal": 1.15}
        w = [weight.get(f, 1.2) for f in formats]
        return [width * x / sum(w) for x in w]

    def data_table(head, rows, col_widths=None, total_last=False, align_from=1):
        data = [[Paragraph(esc(h), cell_h) for h in head]] + [
            [Paragraph(esc(v), cell) if i < align_from else esc(v) for i, v in enumerate(r)] for r in rows]
        t = Table(data, colWidths=col_widths, repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), navy), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 7.5), ("ALIGN", (align_from, 1), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -1), 0.3, grid),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7FAFD")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        if total_last:
            style += [("BACKGROUND", (0, -1), (-1, -1), grid), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.5)]
        t.setStyle(TableStyle(style))
        return t

    def chart(key, max_w, max_h):
        data = _png(ctx["images"].get(key))
        if not data:
            return None
        reader = ImageReader(io.BytesIO(data))
        iw, ih = reader.getSize()
        scale = min(max_w / iw, max_h / ih)
        return Image(io.BytesIO(data), width=iw * scale, height=ih * scale)

    story = []
    # Title band
    band = Table([[Paragraph(esc(ctx["title"]), h1)],
                  [Paragraph(esc(f"{ctx['branch']}  ·  {period_text(ctx['range'])}  ·  generated "
                                 f"{dt.datetime.now():%d %b %Y %H:%M} by {ctx['generated_by']}"), sub)]],
                 colWidths=[width])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("LEFTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (0, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)]))
    story += [band, Spacer(1, 4)]
    prev = ctx["kpis"]["previous_range"]
    story.append(Paragraph(esc(f"Changes are vs {period_text((prev['from'], prev['to']))}.  "
                               f"Filters (charts and company table): {filters_text(ctx['filters'])}"), small))

    # KPI cards: 4 per row
    story.append(Paragraph("Key indicators", h2))
    cards = []
    for k in ctx["kpis"]["kpis"]:
        good = k["better"] == "higher"
        c = k.get("change_pct")
        color = "#5B6F8A" if not c else ("#13865B" if (c > 0) == good else "#C2352B")
        cards.append(Paragraph(
            f'<font size="7.5" color="#5B6F8A">{esc(k["label"].upper())}</font><br/>'
            f'<font size="14" color="#0B2E59"><b>{esc(fmt_value(k["value"], k["format"]))}</b></font><br/>'
            f'<font size="7.5" color="{color}"><b>{esc(fmt_change(k))}</b></font>'
            f'<font size="7" color="#5B6F8A">  vs {esc(fmt_value(k["previous"], k["format"]))}</font>',
            ParagraphStyle("card", leading=15)))
    grid_rows = [cards[i:i + 4] + [""] * (4 - len(cards[i:i + 4])) for i in range(0, len(cards), 4)]
    kt = Table(grid_rows, colWidths=[width / 4] * 4)
    kt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, grid), ("INNERGRID", (0, 0), (-1, -1), 0.5, grid),
                            ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                            ("LEFTPADDING", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(kt)

    # Status + amount flow charts side by side
    status_img, amounts_img = chart("status", width / 2 - 6, 62 * mm), chart("amounts", width / 2 - 6, 62 * mm)
    if status_img or amounts_img:
        story.append(Paragraph("Claim status and amount flow", h2))
        row = Table([[status_img or "", amounts_img or ""]], colWidths=[width / 2, width / 2])
        row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        story.append(row)
    else:
        story.append(Paragraph("Claim status", h2))
        story.append(data_table(["Status", "Claims"], [[s["label"], fmt_value(s["value"], "number")]
                                                         for s in ctx["kpis"]["status"]], [60 * mm, 30 * mm]))

    # Trend
    trend = ctx.get("trend")
    metric = ctx["metric"]
    story.append(PageBreak())
    title = f"{metric.label} — {period_text(ctx['level'])}"
    if trend:
        title += f" · by {trend['granularity']}"
    if ctx.get("breakdown"):
        title += f" · broken down by {ctx['breakdown']}"
    story.append(Paragraph(esc(title), h2))
    story.append(Paragraph(esc(f"Dates: {metric.date_label}"), small))
    img = chart("trend", width, 95 * mm)
    if img:
        story += [Spacer(1, 4), img]
    if trend:
        head, rows = _trend_rows(trend)
        fmt = "currency" if trend["metric"]["format"] == "currency" else "number"
        shown = [[r[0]] + [("—" if v is None else (f"{v:+.1f}%" if head[i + 1] == "Change %" else fmt_value(v, fmt)))
                           for i, v in enumerate(r[1:])] for r in rows[:62]]
        story += [Spacer(1, 6), data_table(head, shown, widths_for(["text"] + [fmt] * (len(head) - 1)))]
        if len(rows) > 62:
            story.append(Paragraph(f"Showing 62 of {len(rows)} periods — see the Excel export for all.", small))

    lines = ctx.get("lines")
    if lines and ctx.get("trend") is None:
        cols = lines["columns"]
        rows = [[("—" if r.get(c["key"]) in (None, "") else
                  fmt_date(r[c["key"]]) if c["key"] in ("date", "settlement_date") else
                  fmt_value(r[c["key"]], "currency") if c["key"] == "amount" else r[c["key"]])
                 for c in cols] for r in lines["rows"]]
        story += [Spacer(1, 6), data_table([c["label"] for c in cols], rows, align_from=len(cols))]
        if lines["total"] > len(rows):
            story.append(Paragraph(f"Showing {len(rows):,} of {lines['total']:,} lines — "
                                   "see the Excel export for all.", small))

    # Companies
    comp = ctx["companies"]
    story.append(PageBreak())
    story.append(Paragraph(esc(f"Insurance company performance · {period_text(ctx['range'])}"), h2))
    img = chart("companies", width, 80 * mm)
    if img:
        story += [img, Spacer(1, 6)]
    cols = comp["columns"]
    lines = _company_lines(comp)
    rows = [[("\u00a0" * 6 + str(rec.get("network"))) if kind == "network" and c["key"] == "company"
             else fmt_value(rec.get(c["key"]), c["format"]) for c in cols] for kind, rec in lines]
    table = data_table([c["label"] for c in cols], rows, widths_for([c["format"] for c in cols]), total_last=True)
    if comp_has_networks(comp):          # companies in bold, their networks shaded under them
        extra = []
        for i, (kind, _) in enumerate(lines[:-1], 1):
            if kind == "company":
                extra.append(("FONT", (0, i), (-1, i), "Helvetica-Bold", 7.5))
            else:
                extra.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F3F7FC")))
                extra.append(("TEXTCOLOR", (0, i), (-1, i), muted))
        table.setStyle(TableStyle(extra))
    story.append(table)
    if comp_has_networks(comp):
        story.append(Paragraph("Network rows are listed under their company.", small))

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=16 * mm, title=ctx["title"],
                            author="AI Reporting Module")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return out.getvalue()
