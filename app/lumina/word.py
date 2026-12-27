"""The Word file, set out like the hospital's own summary: Letter page, Times New Roman 9 pt, close lines."""
import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


def _safe(text):
    return "".join(c for c in str(text or "") if c in "\n\t" or (ord(c) >= 32 and c not in "\ufffe\uffff"))


def _write(p, runs, align=None):
    """runs are [text, weight]: 0 plain, 1 bold, 2 bold and underlined."""
    for text, weight in runs:
        r = p.add_run(_safe(text))
        r.bold, r.underline = weight > 0, weight == 2 or None
    if align is not None:
        p.alignment = align
    return p


def _table(doc, rows, widths):
    t = doc.add_table(rows=0, cols=len(widths), style="Table Grid")
    t.autofit, t.alignment = False, WD_TABLE_ALIGNMENT.LEFT
    for row in rows:
        cells = t.add_row().cells
        t.rows[-1]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, text, w in zip(cells, row, widths):
            cell.width = Cm(w)
            _write(cell.paragraphs[0], [[text, 1]], WD_ALIGN_PARAGRAPH.LEFT)
    return t


def render(summary, approval=None, code="", uncleared=False):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21.59), Cm(27.94)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(1.27)
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Times New Roman", Pt(9)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    style.paragraph_format.space_after, style.paragraph_format.line_spacing = Pt(0), 1
    style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    centre = WD_ALIGN_PARAGRAPH.CENTER
    notice = " | ".join(x for x in ("" if approval else "DRAFT, not approved by a consultant",
                                    "NOT CLEARED FOR PATIENT USE" if uncleared else "") if x)
    _write(s.header.paragraphs[0], [[notice, 1]], centre)
    for _ in range(3):                                          # room for the hospital's letterhead
        doc.add_paragraph()
    for b, after in zip(summary["blocks"], [*summary["blocks"][1:], {}]):
        if "title" in b:
            _write(doc.add_paragraph(), [[b["title"], 2]], centre)
        elif "id" in b:
            left, middle, right, guardian = b["id"]
            t = _table(doc, [[left[0], "", right[0]], [left[1], "", right[1]], [left[2], "", right[2]]], (5.03, 6.1, 5.56))
            m = t.cell(0, 1).merge(t.cell(2, 1))
            for p in m.paragraphs[1:]:
                p._p.getparent().remove(p._p)
            _write(m.paragraphs[0], [[middle[0], 1]], WD_ALIGN_PARAGRAPH.LEFT)
            _write(m.add_paragraph(), [[middle[1], 1]], WD_ALIGN_PARAGRAPH.LEFT)
            if guardian:
                r = t.add_row().cells
                _write(r[0].merge(r[2]).paragraphs[0], [[guardian, 1]], WD_ALIGN_PARAGRAPH.LEFT)
        elif "table" in b:
            n = len(b["table"][0])
            _table(doc, b["table"], [min(19 / n, 3.2)] * n)
        elif "gap" in b:
            doc.add_paragraph()
        else:
            _write(doc.add_paragraph(), b["line"]).paragraph_format.keep_with_next = "table" in after or None      # a heading stays with its table
    if approval:
        doc.add_paragraph()
        _write(doc.add_paragraph(), [[f"Approved electronically by {approval['name']} on {approval['at']}", 1]])
    if code:
        s.footer.paragraphs[0].add_run(f"Summary code {code[:12]}")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
