"""Shared ReportLab theme for the maintained HideVideo PDF guides."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

NAVY = colors.HexColor("#13233A")
BLUE = colors.HexColor("#2563EB")
CYAN = colors.HexColor("#0891B2")
GREEN = colors.HexColor("#15803D")
AMBER = colors.HexColor("#B45309")
RED = colors.HexColor("#B91C1C")
INK = colors.HexColor("#172033")
MUTED = colors.HexColor("#5B687A")
PALE = colors.HexColor("#F4F7FB")
LINE = colors.HexColor("#D8E0EA")
WHITE = colors.white

_base = getSampleStyleSheet()
TITLE = ParagraphStyle(
    "HVTitle", parent=_base["Title"], fontName="Helvetica-Bold",
    fontSize=27, leading=32, textColor=NAVY, alignment=TA_LEFT, spaceAfter=9,
)
SUBTITLE = ParagraphStyle(
    "HVSubtitle", parent=_base["Normal"], fontName="Helvetica",
    fontSize=12.5, leading=18, textColor=MUTED, spaceAfter=18,
)
H1 = ParagraphStyle(
    "HVH1", parent=_base["Heading1"], fontName="Helvetica-Bold",
    fontSize=18, leading=23, textColor=BLUE, spaceBefore=12, spaceAfter=8,
)
H2 = ParagraphStyle(
    "HVH2", parent=_base["Heading2"], fontName="Helvetica-Bold",
    fontSize=13.5, leading=18, textColor=NAVY, spaceBefore=10, spaceAfter=6,
)
H3 = ParagraphStyle(
    "HVH3", parent=_base["Heading3"], fontName="Helvetica-Bold",
    fontSize=11, leading=15, textColor=CYAN, spaceBefore=7, spaceAfter=4,
)
BODY = ParagraphStyle(
    "HVBody", parent=_base["BodyText"], fontName="Helvetica",
    fontSize=9.6, leading=14.2, textColor=INK, alignment=TA_LEFT, spaceAfter=6,
)
SMALL = ParagraphStyle(
    "HVSmall", parent=BODY, fontSize=8.2, leading=11.2, textColor=MUTED,
)
BULLET = ParagraphStyle(
    "HVBullet", parent=BODY, leftIndent=13, firstLineIndent=-8, spaceAfter=3,
)
CELL = ParagraphStyle(
    "HVCell", parent=BODY, fontSize=7.7, leading=10, spaceAfter=0,
)
CELL_HEAD = ParagraphStyle(
    "HVCellHead", parent=CELL, fontName="Helvetica-Bold", textColor=WHITE,
    alignment=TA_CENTER,
)
CALLOUT = ParagraphStyle(
    "HVCallout", parent=BODY, fontSize=8.8, leading=12.5, spaceAfter=0,
)


def para(text: str, style=BODY) -> Paragraph:
    return Paragraph(text, style)


def bullet(text: str) -> Paragraph:
    return Paragraph(f"&bull;&nbsp;&nbsp;{text}", BULLET)


def rule() -> HRFlowable:
    return HRFlowable(width="100%", thickness=1, color=LINE, spaceBefore=4, spaceAfter=9)


def callout(title: str, text: str, color=BLUE) -> Table:
    table = Table(
        [[Paragraph(f"<b>{title}</b><br/>{text}", CALLOUT)]],
        colWidths=[15.7 * cm],
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("LINEBEFORE", (0, 0), (0, -1), 4, color),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 11),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return table


def data_table(headers: list[str], rows: list[list[str]], widths: list[float], color=BLUE) -> Table:
    data = [[Paragraph(f"<b>{value}</b>", CELL_HEAD) for value in headers]]
    data.extend([[Paragraph(str(value), CELL) for value in row] for row in rows])
    table = Table(data, colWidths=[value * cm for value in widths], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), color),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PALE]),
        ("GRID", (0, 0), (-1, -1), 0.45, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def section_break() -> PageBreak:
    return PageBreak()


def cover(story: list, title: str, subtitle: str, edition: str) -> None:
    story.extend([
        Spacer(1, 1.3 * cm),
        para("HIDEVIDEO", ParagraphStyle(
            "Brand", parent=SMALL, fontName="Helvetica-Bold", fontSize=10,
            textColor=CYAN, spaceAfter=12,
        )),
        para(title, TITLE),
        para(subtitle, SUBTITLE),
        rule(),
        para(f"Edição {edition} - alinhada ao código da revisão 98a7952", SMALL),
        Spacer(1, 0.55 * cm),
    ])


def build_pdf(path: Path, title: str, subject: str, story: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(path), pagesize=A4, topMargin=1.8 * cm, bottomMargin=1.65 * cm,
        leftMargin=2.15 * cm, rightMargin=2.15 * cm,
        title=title, subject=subject, author="HideVideo",
    )

    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(2.15 * cm, 1.25 * cm, A4[0] - 2.15 * cm, 1.25 * cm)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(2.15 * cm, 0.85 * cm, f"HideVideo | revisão {date.today():%d/%m/%Y}")
        canvas.drawRightString(A4[0] - 2.15 * cm, 0.85 * cm, f"Página {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return path
