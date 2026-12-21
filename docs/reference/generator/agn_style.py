"""Shared house style for the AgroNova reference documentation set.
Every AGN-DOC-xx generator imports this module so all PDFs look and read the same."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer,
                                Table, TableStyle, PageBreak, KeepTogether, NextPageTemplate)
from reportlab.platypus.tableofcontents import TableOfContents

D = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("Sans", D + "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Sans-Bold", D + "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Sans-It", D + "DejaVuSans-Oblique.ttf"))
pdfmetrics.registerFont(TTFont("Mono", D + "DejaVuSansMono.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily
registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-It", boldItalic="Sans-Bold")

# Palette
GREEN = colors.HexColor("#1F5E3B")
GREEN_L = colors.HexColor("#E8F1EB")
EARTH = colors.HexColor("#8A5A2B")
INK = colors.HexColor("#1D2420")
GREY = colors.HexColor("#5E6762")
RULE = colors.HexColor("#C9D3CC")

PROJECT = "AgroNova — Farmer Platform 2.0"

S = {
    "body": ParagraphStyle("body", fontName="Sans", fontSize=9.6, leading=14, textColor=INK, spaceAfter=6),
    "small": ParagraphStyle("small", fontName="Sans", fontSize=8.2, leading=11, textColor=INK),
    "cell": ParagraphStyle("cell", fontName="Sans", fontSize=8.4, leading=11.2, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Sans-Bold", fontSize=8.4, leading=11.2, textColor=INK),
    "th": ParagraphStyle("th", fontName="Sans-Bold", fontSize=8.4, leading=11, textColor=colors.white),
    "h1": ParagraphStyle("h1", keepWithNext=1, fontName="Sans-Bold", fontSize=15, leading=19, textColor=GREEN, spaceBefore=4, spaceAfter=8),
    "h2": ParagraphStyle("h2", keepWithNext=1, fontName="Sans-Bold", fontSize=11.5, leading=15, textColor=INK, spaceBefore=10, spaceAfter=5),
    "h3": ParagraphStyle("h3", keepWithNext=1, fontName="Sans-Bold", fontSize=10, leading=13, textColor=EARTH, spaceBefore=6, spaceAfter=3),
    "bullet": ParagraphStyle("bullet", fontName="Sans", fontSize=9.6, leading=13.6, textColor=INK, leftIndent=14, bulletIndent=4, spaceAfter=2.5),
    "note": ParagraphStyle("note", fontName="Sans", fontSize=8.8, leading=12.5, textColor=INK),
    "toc1": ParagraphStyle("toc1", fontName="Sans", fontSize=9.8, leading=15, leftIndent=0),
    "toc2": ParagraphStyle("toc2", fontName="Sans", fontSize=8.8, leading=12.5, leftIndent=16, textColor=GREY),
}


class AGNDoc(BaseDocTemplate):
    def __init__(self, path, doc_id, title, version, date, status, **kw):
        super().__init__(path, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm,
                         topMargin=22*mm, bottomMargin=20*mm, title=f"{doc_id} {title}",
                         author="AgroNova Engineering", subject=PROJECT, **kw)
        self.doc_id, self.doc_title, self.version, self.date, self.status = doc_id, title, version, date, status
        fr = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="f")
        self.addPageTemplates([PageTemplate("cover", [fr], onPage=self._cover),
                               PageTemplate("body", [fr], onPage=self._page)])
        self._h = 0

    def _cover(self, c, d):
        W, H = A4
        c.saveState()
        c.setFillColor(GREEN); c.rect(0, H-95*mm, W, 95*mm, stroke=0, fill=1)
        c.setFillColor(EARTH); c.rect(0, H-98*mm, W, 3*mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Sans", 10); c.drawString(20*mm, H-28*mm, PROJECT.upper())
        c.setFont("Sans-Bold", 26)
        y = H-52*mm
        for line in self.doc_title.split("\n"):
            c.drawString(20*mm, y, line); y -= 11*mm
        c.setFont("Sans", 11); c.drawString(20*mm, H-86*mm, f"Reference Document {self.doc_id}")
        c.setFillColor(INK); c.setFont("Sans", 9)
        rows = [("Document ID", self.doc_id), ("Version", self.version), ("Status", self.status),
                ("Date", self.date), ("Owner", "AgroNova Engineering"), ("Classification", "Internal reference")]
        y = 70*mm
        for k, v in rows:
            c.setFillColor(GREY); c.drawString(20*mm, y, k)
            c.setFillColor(INK); c.setFont("Sans-Bold", 9); c.drawString(60*mm, y, v); c.setFont("Sans", 9)
            y -= 6.5*mm
        c.setStrokeColor(RULE); c.line(20*mm, 22*mm, W-20*mm, 22*mm)
        c.setFillColor(GREY); c.setFont("Sans", 7.5)
        c.drawString(20*mm, 16*mm, "Part of the AgroNova Master Reference Documentation set (AGN-DOC-01 to AGN-DOC-23).")
        c.restoreState()

    def _page(self, c, d):
        W, H = A4
        c.saveState()
        c.setStrokeColor(RULE); c.setLineWidth(0.6)
        c.line(20*mm, H-14*mm, W-20*mm, H-14*mm)
        c.setFont("Sans", 7.5); c.setFillColor(GREY)
        c.drawString(20*mm, H-11.5*mm, PROJECT)
        c.drawRightString(W-20*mm, H-11.5*mm, f"{self.doc_id} · {self.doc_title.replace(chr(10), ' ')}")
        c.line(20*mm, 13*mm, W-20*mm, 13*mm)
        c.drawString(20*mm, 9*mm, f"Version {self.version} · {self.status}")
        c.drawRightString(W-20*mm, 9*mm, f"Page {d.page}")
        c.restoreState()

    def beforeDocument(self):
        self._h = 0

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name in ("h1", "h2"):
            lvl = 0 if f.style.name == "h1" else 1
            key = f"h{self._h}"; self._h += 1
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(f.getPlainText(), key, level=lvl, closed=lvl > 0)
            self.notify("TOCEntry", (lvl, f.getPlainText(), self.page, key))


# ---------- content helpers ----------
def P(t, st="body"): return Paragraph(t, S[st])
def H1(t): return Paragraph(t, S["h1"])
def H2(t): return Paragraph(t, S["h2"])
def H3(t): return Paragraph(t, S["h3"])
def B(items): return [Paragraph(i, S["bullet"], bulletText="•") for i in items]
def SP(h=6): return Spacer(1, h)


def T(header, rows, widths, bold_first=False, zebra=True):
    """Standard table: green header row, light zebra rows, fractional widths."""
    from reportlab.lib.units import mm as _mm
    total = A4[0] - 40*_mm
    cw = [w*total for w in widths]
    data = [[Paragraph(h, S["th"]) for h in header]]
    for r in rows:
        data.append([Paragraph(str(x), S["cellb"] if (bold_first and i == 0) else S["cell"]) for i, x in enumerate(r)])
    t = Table(data, colWidths=cw, repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), GREEN),
          ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
          ("BOX", (0, 0), (-1, -1), 0.6, RULE),
          ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if zebra:
        for i in range(2, len(data), 2):
            st.append(("BACKGROUND", (0, i), (-1, i), GREEN_L))
    t.setStyle(TableStyle(st))
    return t


def NOTE(text, label="Note"):
    total = A4[0] - 40*mm
    t = Table([[Paragraph(f"<b>{label}.</b> {text}", S["note"])]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), GREEN_L),
                           ("LINEBEFORE", (0, 0), (0, -1), 3, GREEN),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def toc():
    t = TableOfContents()
    t.levelStyles = [S["toc1"], S["toc2"]]
    return [NextPageTemplate("body"), PageBreak(), H1_plain("Contents"), t, PageBreak()]


def H1_plain(t):  # heading that is not added to the TOC
    return Paragraph(t, ParagraphStyle("h1p", parent=S["h1"]))


def build(doc, story):
    doc.multiBuild(story)
