"""Convert docs/report/MasteryLoop_Report.html to a Word document.

    pip install python-docx beautifulsoup4
    python docs/report/build_report.py
    python docs/report/to_docx.py        # writes docs/report/MasteryLoop_Report.docx
"""
from __future__ import annotations

from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
NAVY = RGBColor(0x14, 0x21, 0x3D)
BLUE = RGBColor(0x24, 0x57, 0xC5)
GREY = RGBColor(0x5A, 0x66, 0x77)


def shade(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def add_link(par, url: str, text: str) -> None:
    r_id = par.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                              is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "2457C5")
    rpr.append(color)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    par._p.append(link)


def inline(par, node, bold=False, italic=False, code=False, size=None, color=None) -> None:
    """Add the text inside an HTML node to a paragraph, keeping bold, italic, code and links."""
    for child in node.children:
        if isinstance(child, NavigableString):
            text = " ".join(str(child).split("\n"))
            if not text:
                continue
            run = par.add_run(text)
            run.bold, run.italic = bold or None, italic or None
            if code:
                run.font.name = "Consolas"
                run.font.size = Pt(8.5)
            elif size:
                run.font.size = size
            if color:
                run.font.color.rgb = color
        elif isinstance(child, Tag):
            if child.name == "br":
                par.add_run().add_break()
            elif child.name == "a":
                add_link(par, child["href"], child.get_text())
            else:
                inline(par, child, bold or child.name in ("b", "strong", "th"), italic or child.name in ("i", "em"),
                       code or child.name == "code", size, color)


def add_table(doc, tbl: Tag) -> None:
    rows = tbl.find_all("tr")
    ncols = max(len(r.find_all(["td", "th"])) for r in rows)
    t = doc.add_table(rows=0, cols=ncols)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, r in enumerate(rows):
        cells = t.add_row().cells
        for j, c in enumerate(r.find_all(["td", "th"])):
            p = cells[j].paragraphs[0]
            header = c.name == "th"
            inline(p, c, bold=header, size=Pt(9), color=RGBColor(0xFF, 0xFF, 0xFF) if header else None)
            if header:
                shade(cells[j], "14213D")
            elif i % 2 == 0:
                shade(cells[j], "F6F8FC")
    doc.add_paragraph()


def add_diagram(doc, div: Tag) -> None:
    lanes = div.select(".lane")
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for lane in lanes:
        cells = t.add_row().cells
        r = cells[0].paragraphs[0].add_run(lane.select_one(".lane-t").get_text().upper())
        r.bold, r.font.size, r.font.color.rgb = True, Pt(8.5), BLUE
        shade(cells[0], "EEF2FA")
        boxes = [b for b in lane.select(".box")]
        p = cells[1].paragraphs[0]
        for k, b in enumerate(boxes):
            if k:
                arrow = p.add_run("  →  ")
                arrow.bold, arrow.font.color.rgb = True, BLUE
            inline(p, b, size=Pt(8.5))
    for row in t.rows:
        row.cells[0].width, row.cells[1].width = Cm(3.2), Cm(13.8)
    doc.add_paragraph()


def add_figure(doc, fig: Tag) -> None:
    img = fig.find("img")
    path = (HERE / img["src"]).resolve()
    width = Cm(16) if "wide" in fig.get("class", []) else Cm(12)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(path), width=width)
    cap = doc.add_paragraph()
    inline(cap, fig.find("figcaption"), italic=True, size=Pt(8.5), color=GREY)
    cap.paragraph_format.space_after = Pt(10)


def block(doc, el: Tag) -> None:
    cls = el.get("class", [])
    if el.name == "h1":
        p = doc.add_paragraph()
        r = p.add_run(el.get_text())
        r.bold, r.font.size, r.font.color.rgb = True, Pt(30), NAVY
    elif el.name in ("h2", "h3"):
        h = doc.add_heading(level=1 if el.name == "h2" else 2)
        inline(h, el)
    elif el.name == "p":
        p = doc.add_paragraph()
        small = "small" in cls
        inline(p, el, size=Pt(8.5) if small else None, color=GREY if small else None)
    elif el.name in ("ol", "ul"):
        style = "List Number" if el.name == "ol" else "List Bullet"
        for li in el.find_all("li", recursive=False):
            inline(doc.add_paragraph(style=style), li)
    elif el.name == "table":
        add_table(doc, el)
    elif el.name == "figure":
        add_figure(doc, el)
    elif el.name == "div" and "diagram" in cls:
        add_diagram(doc, el)
    elif el.name == "div" and "kicker" in cls:
        r = doc.add_paragraph().add_run(el.get_text())
        r.bold, r.font.size, r.font.color.rgb = True, Pt(10), BLUE
    elif el.name == "div" and "sub" in cls:
        p = doc.add_paragraph()
        inline(p, el, size=Pt(13), color=GREY)
    elif el.name == "div" and "cover" in cls:
        for _ in range(6):
            doc.add_paragraph()
        for child in el.find_all(recursive=False):
            block(doc, child)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def main() -> None:
    soup = BeautifulSoup((HERE / "MasteryLoop_Report.html").read_text(encoding="utf-8"), "html.parser")
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(1.8)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(10.5)
    for name, size in (("Heading 1", 15), ("Heading 2", 12)):
        st = doc.styles[name]
        st.font.size, st.font.color.rgb, st.font.name = Pt(size), BLUE if name == "Heading 2" else NAVY, "Calibri"
    doc.core_properties.title = "MasteryLoop Project Report"
    doc.core_properties.author = doc.core_properties.last_modified_by = "Muhammad Touseef, Tausif Ul Rahman, Abdul Rehman"
    doc.core_properties.comments = ""

    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = footer.add_run("MasteryLoop · MLOps course project")
    r.font.size, r.font.color.rgb = Pt(8), GREY

    for el in soup.body.find_all(recursive=False):
        block(doc, el)
    out = HERE / "MasteryLoop_Report.docx"
    doc.save(out)
    print(out)


if __name__ == "__main__":
    main()
