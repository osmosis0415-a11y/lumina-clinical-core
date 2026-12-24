"""The Word file."""
import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


def _safe(text):
    return "".join(c for c in str(text or "") if c in "\n\t" or (ord(c) >= 32 and c not in "\ufffe\uffff"))


def _para(doc, text, bold=False, size=11, centre=False, after=3, before=0):
    p = doc.add_paragraph()
    r = p.add_run(_safe(text))
    r.bold, r.font.size = bold, Pt(size)
    p.paragraph_format.space_after, p.paragraph_format.space_before = Pt(after), Pt(before)
    if centre:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return p


def _table(doc, rows, widths, header=False):
    t = doc.add_table(rows=0, cols=len(widths), style="Table Grid")
    t.autofit = False
    for i, row in enumerate(rows):
        cells = t.add_row().cells
        for j, (cell, text) in enumerate(zip(cells, row)):
            cell.width = Cm(widths[j])
            r = cell.paragraphs[0].add_run(_safe(text))
            r.bold = i == 0 if header else j == 0
            cell.paragraphs[0].paragraph_format.space_after = Pt(1)
        props = t.rows[-1]._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if header and i == 0:
            props.append(OxmlElement("w:tblHeader"))


def render(summary, approval=None, code="", uncleared=False):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(2)
    font = doc.styles["Normal"].font
    font.name, font.size = "Calibri", Pt(11)
    doc.styles["Normal"].element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    notice = " | ".join(x for x in ("" if approval else "DRAFT, not approved by a consultant",
                                    "NOT CLEARED FOR PATIENT USE" if uncleared else "") if x)
    if notice:
        for p in (s.header.paragraphs[0],):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run(notice).bold = True
    if summary["hospital"]:
        _para(doc, summary["hospital"], True, 15, True, 0)
    _para(doc, "DISCHARGE SUMMARY", True, 14, True, 8)
    _table(doc, summary["head"], (5, 12))
    for sec in summary["sections"]:
        h = _para(doc, sec["title"], True, 12, before=10)
        h.paragraph_format.keep_with_next = True
        if "table" in sec:
            _table(doc, sec["table"], (6, 7.5, 3.5), True)
        else:
            for line in sec["lines"]:
                _para(doc, line)
    if approval:
        _para(doc, f"Approved electronically by {approval['name']} on {approval['at']}", True, before=18)
    _para(doc, "Signature: ______________________     Date: ______________", before=14)
    s.footer.paragraphs[0].add_run(f"Summary code {code[:12]}" if code else "").font.size = Pt(9)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
