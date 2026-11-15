"""Render a selected paper to PDF: answer sheet + question pages, and a separate answer key.

Every page carries four ArUco markers (for straightening phone photos) and a QR code
(paper id + page). The exact position of every bubble and answer box is saved in the
paper's JSON so the grader knows where to look.

Coordinates in the layout JSON are in PDF points measured from the TOP-LEFT corner.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import cv2
import qrcode
from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from src.common.config import ROOT, pipeline_cfg

PAGE_W, PAGE_H = A4
MARGIN, MARKER = 24.0, 36.0
ARUCO_DICT = cv2.aruco.DICT_4X4_50
GRAY = Color(0.55, 0.55, 0.55)
LIGHT = Color(0.75, 0.75, 0.75)

# Answer-sheet grid
GRID_TOP, ROW_H, ROWS_PER_COL = 215.0, 34.0, 15
COL_X = [80.0, 330.0]
BUBBLE_DX, BUBBLE_FIRST, BUBBLE_R = 42.0, 48.0, 9.5


def _fonts() -> tuple[str, str]:
    for regular, bold in [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
                          (str(ROOT / "assets/fonts/DejaVuSans.ttf"), str(ROOT / "assets/fonts/DejaVuSans-Bold.ttf"))]:
        if Path(regular).exists():
            pdfmetrics.registerFont(TTFont("ML", regular))
            pdfmetrics.registerFont(TTFont("ML-B", bold))
            return "ML", "ML-B"
    return "Helvetica", "Helvetica-Bold"  # fallback: math symbols may not render


FONT, BOLD = _fonts()


def marker_centers(page: int) -> dict[int, tuple[float, float]]:
    """Marker id -> centre (top-left coordinates). Order: TL, TR, BR, BL."""
    c = MARGIN + MARKER / 2
    base = 4 * page
    return {base: (c, c), base + 1: (PAGE_W - c, c), base + 2: (PAGE_W - c, PAGE_H - c), base + 3: (c, PAGE_H - c)}


def _marker_img(marker_id: int) -> ImageReader:
    img = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(ARUCO_DICT), marker_id, 200)
    ok, buf = cv2.imencode(".png", img)
    return ImageReader(io.BytesIO(buf.tobytes()))


def _qr_img(payload: dict) -> ImageReader:
    img = qrcode.make(json.dumps(payload, separators=(",", ":")), box_size=6, border=1)
    b = io.BytesIO()
    img.save(b, format="PNG")
    b.seek(0)
    return ImageReader(b)


def _y(top: float) -> float:
    """Convert top-left y to reportlab's bottom-left y."""
    return PAGE_H - top


def _page_frame(c: canvas.Canvas, paper: dict, page: int, title: str) -> dict:
    for mid, (cx, cy) in marker_centers(page).items():
        c.drawImage(_marker_img(mid), cx - MARKER / 2, _y(cy + MARKER / 2), MARKER, MARKER)
    qr = 64.0
    qx, qy = PAGE_W - MARGIN - MARKER - 12 - qr, MARGIN + 4
    c.drawImage(_qr_img({"p": paper["paper_id"], "pg": page}), qx, _y(qy + qr), qr, qr)
    c.setFont(BOLD, 13)
    c.drawString(MARGIN + MARKER + 14, _y(MARGIN + 18), f"MasteryLoop  |  Class {paper.get('class', 9)} Mathematics")
    c.setFont(FONT, 9)
    c.drawString(MARGIN + MARKER + 14, _y(MARGIN + 33), f"{title}   Paper {paper['paper_id']}   Page {page + 1}")
    return {"page": page, "markers": {str(k): v for k, v in marker_centers(page).items()},
            "qr": [qx, qy, qr], "bubbles": {}, "answer_boxes": {}}


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if pdfmetrics.stringWidth(trial, font, size) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines or [""]


def _answer_sheet(c: canvas.Canvas, paper: dict) -> dict:
    layout = _page_frame(c, paper, 0, "MCQ Answer Sheet")
    c.setFont(FONT, 10)
    c.drawString(80, _y(118), "Name: ________________________________")
    c.drawString(330, _y(118), f"Student ID: {paper.get('student_id') or '______________'}")
    c.setFont(FONT, 8.5)
    c.setFillColor(GRAY)
    for i, t in enumerate(["Mark ONE option for each question: circle it, tick it, cross it or fill the bubble.",
                           "Two marked options on one question will be sent to your teacher to check.",
                           "Do not write on the black squares or the QR code."]):
        c.drawString(80, _y(148 + i * 12), t)
    c.setFillColor(black)
    mcqs = [q for q in paper["questions"] if q["type"] == "mcq"]
    if len(mcqs) > ROWS_PER_COL * len(COL_X):
        raise ValueError("Answer sheet holds at most 30 MCQs")
    for idx, q in enumerate(mcqs):
        col, row = divmod(idx, ROWS_PER_COL)
        x0, cy = COL_X[col], GRID_TOP + row * ROW_H
        c.setFont(BOLD, 10)
        c.drawRightString(x0 + 28, _y(cy + 3.5), f"{q['number']}.")
        layout["bubbles"][f"Q{q['number']}"] = {}
        for k, letter in enumerate("ABCD"):
            cx = x0 + BUBBLE_FIRST + k * BUBBLE_DX
            c.setStrokeColor(LIGHT)
            c.setLineWidth(0.8)
            c.circle(cx, _y(cy), BUBBLE_R)
            c.setFillColor(LIGHT)
            c.setFont(FONT, 8)
            c.drawCentredString(cx, _y(cy + 3), letter)
            c.setFillColor(black)
            layout["bubbles"][f"Q{q['number']}"][letter] = [cx, cy, BUBBLE_R]
    return layout


def _question_pages(c: canvas.Canvas, paper: dict, first_page: int) -> list[dict]:
    layouts, page = [], first_page
    left, right, bottom = MARGIN + 20, PAGE_W - MARGIN - 20, PAGE_H - MARGIN - MARKER - 14
    layout = _page_frame(c, paper, page, "Questions")
    y = 120.0

    def new_page():
        nonlocal page, layout, y
        layouts.append(layout)
        c.showPage()
        page += 1
        layout = _page_frame(c, paper, page, "Questions")
        y = 120.0

    def heading(t):
        nonlocal y
        c.setFont(BOLD, 11.5)
        c.drawString(left, _y(y), t)
        y += 20

    mcqs = [q for q in paper["questions"] if q["type"] == "mcq"]
    shorts = [q for q in paper["questions"] if q["type"] == "short"]
    if mcqs:
        heading(f"Section A: Multiple choice ({len(mcqs)} marks). Mark answers on the answer sheet.")
    for q in mcqs:
        stem = _wrap(f"{q['number']}. {q['stem']}", FONT, 10, right - left)
        opts = [f"({k}) {v}" for k, v in q["display_options"].items()]
        two_cols = all(pdfmetrics.stringWidth(o, FONT, 9.5) < (right - left) / 2 - 20 for o in opts)
        need = 13 * len(stem) + (2 if two_cols else 4) * 13 + 8
        if y + need > bottom:
            new_page()
        c.setFont(FONT, 10)
        for ln in stem:
            c.drawString(left, _y(y), ln)
            y += 13
        c.setFont(FONT, 9.5)
        if two_cols:
            half = (right - left) / 2
            for i, o in enumerate(opts):
                c.drawString(left + 16 + (i % 2) * half, _y(y + (i // 2) * 13), o)
            y += 26
        else:
            for o in opts:
                c.drawString(left + 16, _y(y), o)
                y += 13
        y += 8
    if shorts:
        if y + 60 > bottom:
            new_page()
        y += 6
        heading(f"Section B: Short questions ({sum(q['marks'] for q in shorts)} marks). Show your working in the box.")
    for q in shorts:
        stem = _wrap(f"{q['number']}. {q['stem']}  [{q['marks']} marks]", FONT, 10, right - left)
        box_h = 70 + 25 * q["marks"]
        if y + 13 * len(stem) + box_h + 12 > bottom:
            new_page()
        c.setFont(FONT, 10)
        for ln in stem:
            c.drawString(left, _y(y), ln)
            y += 13
        c.setStrokeColor(LIGHT)
        c.rect(left, _y(y + box_h), right - left, box_h)
        layout["answer_boxes"][f"S{q['number']}"] = [left, y, right - left, box_h]
        y += box_h + 16
    layouts.append(layout)
    return layouts


def render_paper(paper: dict, out_dir: str | Path | None = None) -> dict:
    out = Path(out_dir or ROOT / pipeline_cfg()["papers"]["output_dir"]) / paper["paper_id"]
    out.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(out / "paper.pdf"), pagesize=A4)
    c.setTitle(f"MasteryLoop paper {paper['paper_id']}")
    layouts = [_answer_sheet(c, paper)]
    c.showPage()
    layouts += _question_pages(c, paper, 1)
    c.save()
    paper["layout"] = {"page_size": [PAGE_W, PAGE_H], "aruco_dict": "DICT_4X4_50", "pages": layouts}
    render_answer_key(paper, out / "answer_key.pdf")
    with open(out / "paper.json", "w", encoding="utf-8") as f:
        json.dump(paper, f, ensure_ascii=False, indent=1)
    return {"paper_id": paper["paper_id"], "dir": str(out), "paper_pdf": str(out / "paper.pdf"),
            "answer_key_pdf": str(out / "answer_key.pdf"), "paper_json": str(out / "paper.json")}


def render_answer_key(paper: dict, path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(f"Answer key {paper['paper_id']}")
    left, right, y = 50.0, PAGE_W - 50, 60.0

    def line(text, font=FONT, size=10, indent=0.0, gap=14):
        nonlocal y
        for ln in _wrap(text, font, size, right - left - indent):
            if y > PAGE_H - 50:
                c.showPage()
                y = 60.0
            c.setFont(font, size)
            c.drawString(left + indent, _y(y), ln)
            y += gap

    line(f"MasteryLoop answer key  |  Paper {paper['paper_id']}  |  {paper['mode']}", BOLD, 13, gap=18)
    line(f"Curriculum {paper['curriculum_version']}  |  Generated {paper['created_at']}", size=9, gap=20)
    line("Section A: Multiple choice", BOLD, 11.5, gap=18)
    for q in [q for q in paper["questions"] if q["type"] == "mcq"]:
        line(f"Q{q['number']}.  {q['display_answer']}   {q['display_options'][q['display_answer']]}", BOLD, 10)
        line(f"Skill: {', '.join(q['skill_names'])}  |  Why selected: {q['reason'].replace('_', ' ')}", size=8.5, indent=22, gap=11)
        if q.get("worked_solution"):
            line(f"Working: {q['worked_solution']}", size=8.5, indent=22, gap=11)
        y += 4
    shorts = [q for q in paper["questions"] if q["type"] == "short"]
    if shorts:
        y += 8
        line("Section B: Short questions", BOLD, 11.5, gap=18)
    for q in shorts:
        line(f"Q{q['number']}.  {q['stem']}", BOLD, 10)
        line(f"Answer: {q['answer']}", indent=22)
        line(f"Working: {q['worked_solution']}", size=9, indent=22, gap=12)
        for r in q.get("rubric", []):
            line(f"[{r['marks']}] {r['step']}", size=9, indent=34, gap=12)
        y += 6
    c.save()
