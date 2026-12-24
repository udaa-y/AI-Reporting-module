"""
app/report_export/
───────────────────
Excel and PDF files for the Reports page: one file per report (same name as in
app/report_controller/), each with build_xlsx(ctx) and build_pdf(ctx).
This file holds the pieces they share: title, filter lines, tables, chart images.

ctx (built by the export route in app/api/routes/insurance.py):
    report, params, data, drill, title, branch, generated_by, images
"""

import datetime as dt
import importlib
import io
from typing import Any, List, Optional

from app.insurance.export import CURRENCY, GRID, MUTED, NAVY, _png, fmt_value

NUM_FORMATS = {"currency": f'"{CURRENCY}" #,##0.00', "number": "#,##0", "percent": '0.0"%"',
               "decimal": "#,##0.0", "date": "dd-mmm-yyyy"}


def build(report_key: str, fmt: str, ctx: dict) -> bytes:
    """Runs app/report_export/<report_key>.py → build_xlsx / build_pdf."""
    module = importlib.import_module(f"app.report_export.{report_key}")
    return (module.build_xlsx if fmt == "xlsx" else module.build_pdf)(ctx)


def info_lines(ctx: dict) -> List[tuple]:
    """(label, value) lines under the title: branch, the report's filters, who generated it."""
    return ([("Branch", ctx["branch"])] + list(ctx["params"].labels().items())
            + [("Generated", f"{dt.datetime.now():%d %b %Y %H:%M} by {ctx['generated_by']}")])


def as_date(v) -> Optional[dt.date]:
    if not v:
        return None
    return v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])


def cell_text(value: Any, fmt: str) -> str:
    if fmt == "date":
        d = as_date(value)
        return d.strftime("%d %b %Y") if d else "—"
    return fmt_value(value, fmt)


# ── Excel ─────────────────────────────────────────────────────────────────────

class Sheet:
    """Small helper around an openpyxl worksheet with the app's styles."""

    def __init__(self, ws):
        from openpyxl.styles import Border, Font, PatternFill, Side
        self.ws = ws
        self.Font = Font
        self.head_font, self.head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=NAVY)
        self.total_fill = PatternFill("solid", fgColor=GRID)
        self.group_fill = PatternFill("solid", fgColor="F3F7FC")
        self.border = Border(bottom=Side(style="thin", color="D5DEEA"))

    def title(self, text: str, ctx: Optional[dict] = None) -> int:
        """Title (and info lines); returns the next free row."""
        self.ws["A1"] = text
        self.ws["A1"].font = self.Font(bold=True, size=15, color=NAVY)
        row = 3
        for label, value in (info_lines(ctx) if ctx else []):
            self.ws.cell(row=row, column=1, value=label).font = self.Font(bold=True, color=MUTED)
            self.ws.cell(row=row, column=2, value=value)
            row += 1
        return row + 1

    def header(self, row: int, labels: List[str]) -> None:
        from openpyxl.styles import Alignment
        for c, label in enumerate(labels, 1):
            cell = self.ws.cell(row=row, column=c, value=label)
            cell.font, cell.fill = self.head_font, self.head_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        self.ws.row_dimensions[row].height = 30

    def row(self, row: int, values: List[Any], formats: List[str], bold=False, fill=None,
            outline: int = 0, indent: int = 0) -> None:
        from openpyxl.styles import Alignment
        for c, (v, f) in enumerate(zip(values, formats), 1):
            cell = self.ws.cell(row=row, column=c, value=as_date(v) if f == "date" else v)
            if f in NUM_FORMATS:
                cell.number_format = NUM_FORMATS[f]
            cell.border = self.border
            if bold:
                cell.font = self.Font(bold=True)
            if fill is not None:
                cell.fill = fill
            if c == 1 and indent:
                cell.alignment = Alignment(indent=indent)
        if outline:
            self.ws.row_dimensions[row].outlineLevel = outline

    def widths(self, values: List[int]) -> None:
        from openpyxl.utils import get_column_letter
        for c, w in enumerate(values, 1):
            self.ws.column_dimensions[get_column_letter(c)].width = w


def add_chart_sheet(wb, images: dict) -> None:
    """Charts as shown on screen, one under another (needs Pillow; skipped without it)."""
    pictures = [b for b in (_png(v) for v in images.values()) if b]
    if not pictures:
        return
    try:
        from openpyxl.drawing.image import Image as XLImage
        ws = wb.create_sheet("Charts")
        row = 1
        for data in pictures:
            img = XLImage(io.BytesIO(data))
            scale = min(1.0, 900 / img.width)
            img.width, img.height = img.width * scale, img.height * scale
            ws.add_image(img, f"A{row}")
            row += int(img.height / 20) + 2
    except Exception:
        pass


def save(wb) -> bytes:
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ── PDF ───────────────────────────────────────────────────────────────────────

class Pdf:
    """A landscape A4 PDF with the app's title band, tables and chart images."""

    def __init__(self, ctx: dict):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm

        self.ctx, self.colors, self.mm = ctx, colors, mm
        self.navy, self.grid, self.muted = (colors.HexColor("#" + c) for c in (NAVY, GRID, MUTED))
        self.page_w, self.page_h = landscape(A4)
        self.margin = 14 * mm
        self.width = self.page_w - 2 * self.margin
        self.h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, textColor=colors.white, leading=21)
        self.sub = ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, textColor=colors.HexColor("#BFE3FF"), leading=13)
        self.h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12.5, textColor=self.navy, leading=16,
                                 spaceBefore=10, spaceAfter=6)
        self.small = ParagraphStyle("small", fontName="Helvetica", fontSize=8, textColor=self.muted, leading=10)
        self.cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.5, leading=9)
        self.cell_b = ParagraphStyle("cellb", parent=self.cell, fontName="Helvetica-Bold")
        self.cell_h = ParagraphStyle("cellh", parent=self.cell_b, textColor=colors.white)
        self.story: List[Any] = []

    @staticmethod
    def esc(t) -> str:
        return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def title_band(self) -> None:
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        lines = "  ·  ".join(v for _, v in info_lines(self.ctx))
        band = Table([[Paragraph(self.esc(self.ctx["title"]), self.h1)], [Paragraph(self.esc(lines), self.sub)]],
                     colWidths=[self.width])
        band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), self.navy),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 12),
                                  ("TOPPADDING", (0, 0), (0, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)]))
        self.story += [band, Spacer(1, 6)]

    def heading(self, text: str) -> None:
        from reportlab.platypus import Paragraph
        self.story.append(Paragraph(self.esc(text), self.h2))

    def note(self, text: str) -> None:
        from reportlab.platypus import Paragraph
        self.story.append(Paragraph(self.esc(text), self.small))

    def col_widths(self, formats: List[str]) -> List[float]:
        weight = {"text": 2.4, "currency": 1.5, "number": 1.0, "date": 1.2}
        w = [weight.get(f, 1.2) for f in formats]
        return [self.width * x / sum(w) for x in w]

    def table(self, head: List[str], rows: List[List[str]], formats: List[str],
              bold_rows=(), shaded_rows=(), total_last=False, col_widths=None) -> None:
        """rows hold display text. bold_rows / shaded_rows are 0-based data row numbers."""
        from reportlab.platypus import Paragraph, Table, TableStyle
        text_cols = {i for i, f in enumerate(formats) if f == "text"}
        data = [[Paragraph(self.esc(h), self.cell_h) for h in head]]
        for r, values in enumerate(rows):
            style = self.cell_b if r in bold_rows else self.cell
            data.append([Paragraph(self.esc(v), style) if i in text_cols else self.esc(v)
                         for i, v in enumerate(values)])
        t = Table(data, colWidths=col_widths or self.col_widths(formats), repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), self.navy), ("FONT", (0, 1), (-1, -1), "Helvetica", 7.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -1), 0.3, self.grid),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        for i, f in enumerate(formats):
            if f != "text":
                style.append(("ALIGN", (i, 1), (i, -1), "RIGHT"))
        for r in bold_rows:
            style.append(("FONT", (0, r + 1), (-1, r + 1), "Helvetica-Bold", 7.5))
        for r in shaded_rows:
            style.append(("BACKGROUND", (0, r + 1), (-1, r + 1), self.colors.HexColor("#F3F7FC")))
        if total_last:
            style += [("BACKGROUND", (0, -1), (-1, -1), self.grid), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.5)]
        t.setStyle(TableStyle(style))
        self.story.append(t)

    def chart(self, key: str, max_h: float = 75) -> None:
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image
        data = _png(self.ctx["images"].get(key))
        if not data:
            return
        iw, ih = ImageReader(io.BytesIO(data)).getSize()
        scale = min(self.width / iw, max_h * self.mm / ih)
        self.story.append(Image(io.BytesIO(data), width=iw * scale, height=ih * scale))

    def page_break(self) -> None:
        from reportlab.platypus import PageBreak
        self.story.append(PageBreak())

    def render(self) -> bytes:
        from reportlab.platypus import SimpleDocTemplate

        def on_page(canvas, doc):
            canvas.saveState()
            canvas.setFont("Helvetica", 7.5)
            canvas.setFillColor(self.muted)
            canvas.drawString(self.margin, 8 * self.mm, f"AI Reporting Module · {self.ctx['title']} · {self.ctx['branch']}")
            canvas.drawRightString(self.page_w - self.margin, 8 * self.mm, f"Page {doc.page}")
            canvas.restoreState()

        out = io.BytesIO()
        doc = SimpleDocTemplate(out, pagesize=(self.page_w, self.page_h), leftMargin=self.margin,
                                rightMargin=self.margin, topMargin=self.margin, bottomMargin=14 * self.mm,
                                title=self.ctx["title"], author="AI Reporting Module")
        doc.build(self.story, onFirstPage=on_page, onLaterPages=on_page)
        return out.getvalue()
