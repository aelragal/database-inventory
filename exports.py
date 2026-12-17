"""Generate Excel and PDF reports from inventory metadata."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import xlsxwriter
import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from inventory import Inventory

DATABASE_HEADERS = ("Database / container", "Type", "Availability", "Scan status", "Tables", "Details")
TABLE_HEADERS = ("Database / container", "Schema / owner", "Table", "Type")


def database_rows(result):
    for db in result.databases:
        count = len(db.tables) if db.status == "Scanned" else None
        yield db.name, db.kind, db.availability, db.status, count, db.detail


def table_rows(result):
    for db in result.databases:
        for table in db.tables:
            yield db.name, table.schema_name, table.name, table.kind


def summary_rows(result):
    yield "Engine", result.engine
    yield "Scope", result.scope
    yield "Databases / containers discovered", len(result.databases)
    yield "Databases / containers scanned", sum(db.status == "Scanned" for db in result.databases)
    yield "Tables listed", sum(len(db.tables) for db in result.databases)
    for note in result.notes:
        yield "Note", note


def excel_report(result: Inventory) -> bytes:
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False,
                                     "strings_to_urls": False}) as book:
        header = book.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#194244"})
        sections = (
            ("Summary", ("Field", "Value"), summary_rows(result), (37, 100)),
            ("Databases", DATABASE_HEADERS, database_rows(result), (35, 29, 24, 16, 11, 76)),
            ("Tables", TABLE_HEADERS, table_rows(result), (35, 35, 50, 23)),
        )
        for name, headings, data, widths in sections:
            sheet = None
            row = 0
            for index, values in enumerate(data):
                row = index % 1_048_575 + 1
                if row == 1:
                    if sheet is not None:
                        sheet.autofilter(0, 0, 1_048_575, len(headings) - 1)
                    part = index // 1_048_575 + 1
                    label = name if part == 1 else f"{name} {part}"
                    sheet = excel_sheet(book, label, headings, widths, header)
                sheet.write_row(row, 0, values)
            if sheet is None:
                sheet = excel_sheet(book, name, headings, widths, header)
            if name != "Summary":
                sheet.autofilter(0, 0, row, len(headings) - 1)
    return output.getvalue()


def excel_sheet(book, name, headings, widths, header):
    sheet = book.add_worksheet(name)
    sheet.freeze_panes(1, 0)
    sheet.write_row(0, 0, headings, header)
    for col, width in enumerate(widths):
        sheet.set_column(col, col, width)
    return sheet


FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
FONT_FALLBACK = Path(reportlab.__file__).with_name("fonts") / "Vera.ttf"
pdfmetrics.registerFont(TTFont("Inventory", str(FONT_PATH if FONT_PATH.is_file() else FONT_FALLBACK)))
PDF_GLYPHS = pdfmetrics.getFont("Inventory").face.charWidths


def pdf_text(value):
    if value is None:
        return ""
    # Keep identifiers readable even when the host font lacks a character.
    value = "".join(
        char if ord(char) in PDF_GLYPHS and char.isprintable()
        else f"\\u{{{ord(char):X}}}" for char in str(value)
    )
    return escape(value)


def pdf_report(result: Inventory) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=34, rightMargin=34,
                            topMargin=36, bottomMargin=38, title="Database Inventory")
    styles = getSampleStyleSheet()
    styles["Title"].alignment = TA_LEFT
    text_style = ParagraphStyle("Cell", fontName="Inventory", fontSize=8, leading=11,
                                 textColor=colors.HexColor("#183238"))
    header_style = ParagraphStyle("HeaderCell", parent=text_style, textColor=colors.white)

    def report_table(headings, data, widths):
        heading = [Paragraph(pdf_text(value), header_style) for value in headings]
        body = [[Paragraph(pdf_text(value), text_style) for value in row] for row in data]
        table = LongTable([heading, *body], colWidths=widths, repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#194244")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EFF5F4")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return table

    story = [Paragraph("Database Inventory", styles["Title"]),
             report_table(("Field", "Value"), summary_rows(result), (180, 555))]
    sections = (
        ("Databases and containers", DATABASE_HEADERS, database_rows(result), (140, 90, 100, 65, 50, 290)),
        ("Tables", TABLE_HEADERS, table_rows(result), (180, 170, 265, 120)),
    )
    for title, headings, data, widths in sections:
        story += [Spacer(1, 16), Paragraph(title, styles["Heading2"])]
        batch = []
        has_rows = False
        for row in data:
            has_rows = True
            batch.append(row)
            if len(batch) == 250:
                story.append(report_table(headings, batch, widths))
                batch = []
        if batch:
            story.append(report_table(headings, batch, widths))
        elif not has_rows:
            story.append(Paragraph("No entries to display.", text_style))

    def page_footer(canvas, document):
        canvas.setFont("Inventory", 8)
        canvas.setFillColor(colors.HexColor("#476366"))
        canvas.drawRightString(document.pagesize[0] - 34, 22, f"Page {document.page}")

    doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return output.getvalue()
