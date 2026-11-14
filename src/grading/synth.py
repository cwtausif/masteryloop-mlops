"""Synthetic filled answer sheets for training and testing the mark detector.

We render the real answer sheet, draw student-like marks on it (circles, ticks,
crosses, filled bubbles, scribbles, stray dots), then make it look like a phone photo
(perspective, rotation, shadows, blur, noise, JPEG). Ground truth is known exactly.

Real scans from pilot schools should later be added as a separate, versioned dataset
and used as the final test set, because synthetic data can't capture everything.
"""
from __future__ import annotations

import random

import cv2
import numpy as np

MARK_TYPES = ["circle", "tick", "cross", "fill", "scribble", "slash"]
PENS = [(25, 25, 25), (140, 50, 20), (160, 40, 40), (30, 30, 120)]  # BGR: black, blue, blue-ish, red-ish


def _pt(cx, cy, s, dx, dy):
    return int(round((cx + dx) * s)), int(round((cy + dy) * s))


def draw_mark(img: np.ndarray, cx: float, cy: float, r: float, s: float, kind: str, rng: random.Random) -> None:
    pen = rng.choice(PENS)
    t = max(1, int(round(rng.uniform(0.9, 2.2) * s)))
    jx, jy = rng.uniform(-2, 2), rng.uniform(-2, 2)
    if kind == "circle":
        rad = r * rng.uniform(1.1, 1.6)
        pts = [_pt(cx + jx, cy + jy, s, rad * np.cos(a) * rng.uniform(0.92, 1.08), rad * 0.85 * np.sin(a) * rng.uniform(0.92, 1.08))
               for a in np.linspace(rng.uniform(0, 1), 2 * np.pi * rng.uniform(0.85, 1.05), 28)]
        cv2.polylines(img, [np.array(pts, np.int32)], False, pen, t, cv2.LINE_AA)
    elif kind == "tick":
        a = _pt(cx + jx, cy + jy, s, -r * 0.9, 0)
        b = _pt(cx + jx, cy + jy, s, -r * 0.2, r * 0.8)
        c = _pt(cx + jx, cy + jy, s, r * 1.1, -r * 1.2)
        cv2.polylines(img, [np.array([a, b, c], np.int32)], False, pen, t, cv2.LINE_AA)
    elif kind == "cross":
        k = r * rng.uniform(0.7, 1.2)
        cv2.line(img, _pt(cx + jx, cy + jy, s, -k, -k), _pt(cx + jx, cy + jy, s, k, k), pen, t, cv2.LINE_AA)
        cv2.line(img, _pt(cx + jx, cy + jy, s, -k, k), _pt(cx + jx, cy + jy, s, k, -k), pen, t, cv2.LINE_AA)
    elif kind == "fill":
        cv2.circle(img, _pt(cx, cy, s, jx * 0.3, jy * 0.3), int(r * s * rng.uniform(0.75, 1.0)), pen, -1, cv2.LINE_AA)
    elif kind == "scribble":
        pts = [_pt(cx, cy, s, rng.uniform(-r, r), rng.uniform(-r * 0.8, r * 0.8)) for _ in range(9)]
        cv2.polylines(img, [np.array(pts, np.int32)], False, pen, t, cv2.LINE_AA)
    elif kind == "slash":
        cv2.line(img, _pt(cx, cy, s, -r * 0.9, r * 0.9), _pt(cx, cy, s, r * 0.9, -r * 0.9), pen, t + 1, cv2.LINE_AA)


def draw_noise(img, cx, cy, r, s, rng):
    """Things that are NOT answers: a tiny dot or a short stroke outside the bubble."""
    pen = rng.choice(PENS)
    ang = rng.uniform(0, 2 * np.pi)
    d = r * rng.uniform(1.6, 2.0)
    p = _pt(cx, cy, s, d * np.cos(ang), d * np.sin(ang))
    if rng.random() < 0.5:
        cv2.circle(img, p, max(1, int(s * 0.8)), pen, -1)
    else:
        q = (p[0] + int(rng.uniform(-4, 4) * s), p[1] + int(rng.uniform(-4, 4) * s))
        cv2.line(img, p, q, pen, 1, cv2.LINE_AA)


def fill_sheet(sheet_bgr: np.ndarray, layout_page: dict, s: float, rng: random.Random,
               p_blank=0.06, p_double=0.05, p_noise=0.15):
    """Return (marked image, truth) where truth = {"Q1": set of marked letters}."""
    img = sheet_bgr.copy()
    truth = {}
    style = rng.choice(MARK_TYPES[:4])  # a student mostly sticks to one style
    for q, opts in layout_page["bubbles"].items():
        letters = list(opts)
        roll = rng.random()
        if roll < p_blank:
            chosen = []
        elif roll < p_blank + p_double:
            chosen = rng.sample(letters, 2)
        else:
            chosen = [rng.choice(letters)]
        for L in chosen:
            kind = style if rng.random() < 0.8 else rng.choice(MARK_TYPES)
            draw_mark(img, *opts[L], s, kind, rng)
        for L in letters:
            if L not in chosen and rng.random() < p_noise / 4:
                draw_noise(img, *opts[L], s, rng)
        truth[q] = set(chosen)
    return img, truth


def photograph(img: np.ndarray, rng: random.Random, strength: float = 1.0) -> np.ndarray:
    """Make a clean render look like a phone photo of paper on a desk."""
    h, w = img.shape[:2]
    pad = int(0.08 * max(h, w))
    bg_color = [rng.randint(60, 140)] * 3
    canvas = np.full((h + 2 * pad, w + 2 * pad, 3), bg_color, np.uint8)
    canvas[pad:pad + h, pad:pad + w] = img
    j = 0.035 * strength
    src = np.float32([[pad, pad], [pad + w, pad], [pad + w, pad + h], [pad, pad + h]])
    dst = src + np.float32([[rng.uniform(-j, j) * w, rng.uniform(-j, j) * h] for _ in range(4)])
    M = cv2.getPerspectiveTransform(src, dst)
    out = cv2.warpPerspective(canvas, M, (canvas.shape[1], canvas.shape[0]), borderValue=bg_color)
    ang = rng.uniform(-4, 4) * strength
    R = cv2.getRotationMatrix2D((out.shape[1] / 2, out.shape[0] / 2), ang, 1.0)
    out = cv2.warpAffine(out, R, (out.shape[1], out.shape[0]), borderValue=bg_color)
    # lighting gradient / shadow
    gy, gx = np.mgrid[0:out.shape[0], 0:out.shape[1]].astype(np.float32)
    gx /= out.shape[1]
    gy /= out.shape[0]
    a, b = rng.uniform(-0.35, 0.35) * strength, rng.uniform(-0.35, 0.35) * strength
    light = np.clip(1 + a * (gx - 0.5) + b * (gy - 0.5), 0.55, 1.2)
    out = np.clip(out.astype(np.float32) * light[..., None], 0, 255)
    out = cv2.GaussianBlur(out, (0, 0), rng.uniform(0.3, 1.2) * strength + 0.01)
    out = out + np.random.default_rng(rng.randint(0, 10**6)).normal(0, 4 * strength, out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(55, 92)])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def render_sheet_bgr(pdf_path: str, dpi: int) -> np.ndarray:
    import pymupdf

    with pymupdf.open(pdf_path) as doc:
        pix = doc[0].get_pixmap(dpi=dpi)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., :3]
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
