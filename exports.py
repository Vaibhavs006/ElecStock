"""Turn a table (headers + rows) into a CSV or PDF file."""
import csv
import io
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _text(v):
    return "" if v is None else str(v)


def _csv_safe(v):
    # a spreadsheet would run text starting with these characters as a formula
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else _text(v)


def to_csv(headers, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    w.writerows([_csv_safe(v) for v in r] for r in rows)
    return buf.getvalue().encode("utf-8-sig")  # the BOM makes Excel read it as UTF-8


def to_pdf(title, headers, rows):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=f"ElecStock - {title}",
                            leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    cell, head = styles["BodyText"].clone("cell"), styles["BodyText"].clone("head")
    cell.fontSize = head.fontSize = 8
    cell.leading = head.leading = 10
    head.fontName, head.textColor = "Helvetica-Bold", colors.white
    data = [[Paragraph(escape(h), head) for h in headers]]
    data += [[Paragraph(escape(_text(v)), cell) for v in r] for r in rows]
    # column widths follow the longest text in each column, within limits
    longest = [min(34, max([len(h)] + [len(_text(r[i])) for r in rows]) + 2) for i, h in enumerate(headers)]
    table = Table(data, colWidths=[doc.width * n / sum(longest) for n in longest], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#212529")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f5f7")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d0d6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))

    def footer(canvas, d):
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(d.pagesize[0] - 36, 20, f"Page {d.page}")
    doc.build([Paragraph(f"ElecStock: {escape(title)}", styles["Title"]),
               Paragraph(f"{len(rows)} rows, generated {datetime.now():%d %b %Y %H:%M}", styles["BodyText"]),
               Spacer(1, 8), table], onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
