"""Read a photo or scan of a MasteryLoop answer sheet.

Pipeline:
  1. Find the 4 ArUco markers and straighten the page (homography).
  2. Read the QR code to know which paper this is.
  3. Subtract the blank printed template, so only the student's ink remains.
  4. For every bubble, crop the ink around it and decide marked / not marked
     (trained classifier if available, otherwise an ink-threshold baseline).
  5. Per question: one mark -> answer, none -> blank, several -> flagged for a teacher.

Any kind of mark works (circle, tick, cross, fill) because we look for *new ink*
near the bubble rather than a filled shape.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

CROP_HALF = 1.9  # crop half-size in bubble radii (captures circles drawn around a bubble)
FEAT = 16        # side of the downsampled ink patch used as classifier features


@dataclass
class SheetResult:
    paper_id: str | None
    page: int | None
    aligned: bool
    answers: dict = field(default_factory=dict)  # "Q1" -> {"selected", "status", "scores"}
    warnings: list = field(default_factory=list)


class AlignmentError(RuntimeError):
    pass


def _detect_markers(gray: np.ndarray) -> dict[int, np.ndarray]:
    det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50),
                                  cv2.aruco.DetectorParameters())
    corners, ids, _ = det.detectMarkers(gray)
    if ids is None:
        return {}
    return {int(i): c.reshape(4, 2).mean(axis=0) for i, c in zip(ids.flatten(), corners)}


def align(image: np.ndarray, layout: dict, page: int, scale: float) -> np.ndarray:
    """Warp the photo so it matches the PDF page at `scale` pixels per point."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    found = _detect_markers(gray)
    expected = layout["pages"][page]["markers"]
    pairs = [(found[int(k)], v) for k, v in expected.items() if int(k) in found]
    if len(pairs) < 4:
        raise AlignmentError(f"found {len(pairs)} of 4 corner markers; retake the photo with all four corners visible")
    src = np.float32([p[0] for p in pairs])
    dst = np.float32([[x * scale, y * scale] for _, (x, y) in pairs])
    H, _ = cv2.findHomography(src, dst)
    w, h = (int(round(d * scale)) for d in layout["page_size"])
    return cv2.warpPerspective(gray, H, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)


def read_qr(gray: np.ndarray) -> dict | None:
    data, _, _ = cv2.QRCodeDetector().detectAndDecode(gray)
    if not data:
        return None
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        return None


def find_page_and_paper(image: np.ndarray) -> dict | None:
    """Read the QR straight from the raw photo (before we know the layout)."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    info = read_qr(gray)
    if info is None:  # try harder on a sharpened, upscaled copy
        big = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        info = read_qr(big)
    if info is None:  # fall back to marker ids: page = min id // 4
        ids = _detect_markers(gray)
        if ids:
            return {"p": None, "pg": min(ids) // 4}
    return info


@lru_cache(maxsize=32)
def _template(pdf_path: str, page: int, dpi: int) -> np.ndarray:
    import pymupdf  # imported lazily so the API starts fast

    with pymupdf.open(pdf_path) as doc:
        pix = doc[page].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()


def ink_map(aligned: np.ndarray, template: np.ndarray) -> np.ndarray:
    """Binary map (1 = student ink) after removing what was printed on the sheet."""
    if template.shape != aligned.shape:
        template = cv2.resize(template, (aligned.shape[1], aligned.shape[0]))
    norm = cv2.divide(aligned, cv2.GaussianBlur(aligned, (0, 0), 25), scale=255)  # flatten lighting
    dark = cv2.adaptiveThreshold(norm, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 18)
    printed = (template < 200).astype(np.uint8) * 255
    printed = cv2.dilate(printed, np.ones((7, 7), np.uint8))  # tolerate 1-3 px alignment error
    ink = cv2.bitwise_and(dark, cv2.bitwise_not(printed))
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    # drop tiny fragments (edge residue, paper texture); real pen strokes are much larger
    n, labels, stats, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
    min_area = max(6, int(14 * (aligned.shape[0] / 1754) ** 2))  # ~14 px at 150 dpi
    keep = np.zeros(n, dtype=bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_area
    return keep[labels].astype(np.uint8)


def bubble_crops(ink: np.ndarray, layout_page: dict, scale: float) -> dict:
    """Return {"Q1": {"A": patch, ...}} with ink patches around every bubble."""
    out = {}
    for q, opts in layout_page["bubbles"].items():
        out[q] = {}
        for letter, (cx, cy, r) in opts.items():
            h = int(round(CROP_HALF * r * scale))
            x, y = int(round(cx * scale)), int(round(cy * scale))
            patch = ink[max(0, y - h):y + h, max(0, x - h):x + h]
            out[q][letter] = patch
    return out


def features(patch: np.ndarray) -> np.ndarray:
    """Fixed-length features: downsampled ink patch + global ink ratios."""
    if patch.size == 0:
        return np.zeros(FEAT * FEAT + 3, dtype=np.float32)
    small = cv2.resize(patch.astype(np.float32), (FEAT, FEAT), interpolation=cv2.INTER_AREA)
    h, w = patch.shape
    inner = patch[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    return np.concatenate([small.ravel(), [patch.mean(), inner.mean() if inner.size else 0.0,
                                           float(cv2.connectedComponents(patch)[0] - 1) / 10]]).astype(np.float32)


class MarkDetector:
    """Wraps either a trained sklearn model or the ink-threshold baseline."""

    def __init__(self, model=None, ink_threshold: float = 0.06):
        self.model = model
        self.ink_threshold = ink_threshold

    @classmethod
    def load(cls, path: str | Path | None, ink_threshold: float = 0.06) -> MarkDetector:
        if path and Path(path).exists():
            import joblib

            bundle = joblib.load(path)
            return cls(bundle["model"], bundle.get("ink_threshold", ink_threshold))
        return cls(None, ink_threshold)

    @property
    def name(self) -> str:
        return type(self.model).__name__ if self.model is not None else "ink_threshold_baseline"

    def scores(self, patches: list[np.ndarray]) -> np.ndarray:
        X = np.stack([features(p) for p in patches])
        if self.model is None:
            return np.clip(X[:, -3] / (2 * self.ink_threshold), 0, 1)  # 0.5 == threshold
        return self.model.predict_proba(X)[:, 1]


def decide(scores: dict[str, float], hi: float = 0.5, dominance: float = 0.35) -> tuple[str | None, str]:
    """Turn per-option scores into an answer and a status."""
    marked = [k for k, s in scores.items() if s >= hi]
    if not marked:
        return None, "blank"
    if len(marked) == 1:
        return marked[0], "ok"
    ordered = sorted(scores.items(), key=lambda kv: -kv[1])
    if ordered[0][1] - ordered[1][1] >= dominance:
        return ordered[0][0], "low_confidence"
    return None, "multiple_marks"


def read_sheet(image: np.ndarray, paper: dict, paper_pdf: str, detector: MarkDetector, dpi: int = 150) -> SheetResult:
    scale = dpi / 72.0
    layout = paper["layout"]
    res = SheetResult(paper_id=None, page=None, aligned=False)
    aligned = align(image, layout, 0, scale)
    res.aligned = True
    qx, qy, qs = layout["pages"][0]["qr"]
    pad = 10
    qr = read_qr(aligned[int((qy - pad) * scale):int((qy + qs + pad) * scale), int((qx - pad) * scale):int((qx + qs + pad) * scale)])
    if qr:
        res.paper_id, res.page = qr.get("p"), qr.get("pg")
        if res.paper_id != paper["paper_id"]:
            res.warnings.append(f"QR says paper {res.paper_id}, expected {paper['paper_id']}")
    else:
        res.warnings.append("QR code not readable; trusted the paper id from the request")
    ink = ink_map(aligned, _template(str(paper_pdf), 0, dpi))
    crops = bubble_crops(ink, layout["pages"][0], scale)
    for q, opts in crops.items():
        sc = detector.scores(list(opts.values()))
        scores = {k: round(float(s), 3) for k, s in zip(opts, sc)}
        sel, status = decide(scores)
        res.answers[q] = {"selected": sel, "status": status, "scores": scores}
    return res


def grade(result: SheetResult, paper: dict) -> dict:
    """Compare detected answers to the key and emit one evidence row per question."""
    rows, score = [], 0
    by_num = {f"Q{q['number']}": q for q in paper["questions"] if q["type"] == "mcq"}
    for qkey, det in result.answers.items():
        q = by_num[qkey]
        if det["status"] in ("ok", "low_confidence"):
            correct = det["selected"] == q["display_answer"]
        elif det["status"] == "blank":
            correct = False  # an unanswered question counts as evidence of not knowing
        else:
            correct = None   # multiple marks: wait for the teacher's decision
        score += int(bool(correct))
        rows.append({
            "question": qkey, "question_id": q["question_id"], "skill_ids": q["skill_ids"],
            "selected": det["selected"], "original_option": q["option_map"].get(det["selected"]) if det["selected"] else None,
            "answer": q["display_answer"], "correct": correct, "status": det["status"],
            "needs_teacher_review": det["status"] in ("multiple_marks", "low_confidence"),
        })
    return {"paper_id": paper["paper_id"], "student_id": paper.get("student_id"), "score": score,
            "total": len(by_num), "needs_review": sum(r["needs_teacher_review"] for r in rows),
            "blank": sum(r["status"] == "blank" for r in rows), "results": rows, "warnings": result.warnings}
