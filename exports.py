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


