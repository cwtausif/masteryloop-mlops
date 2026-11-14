"""Demo the full MasteryLoop cycle against a running API (local, Docker or AWS).

  python scripts/demo_loop.py --url http://localhost:5000 --student DEMO-01

1. Generate a standard paper for the student and download the PDF + answer key.
2. "Photograph" a filled answer sheet (synthetic marks, phone-photo effects).
3. Upload the photo to /grade -> marks are read, graded and stored as evidence.
4. Fetch the student's mastery profile.
5. Generate a personalized paper that targets the weak / untested skills.
Pass --photo to grade a real photo of a printed paper instead of a synthetic one.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import cv2
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.grading.synth import fill_sheet, photograph, render_sheet_bgr  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:5000")
    ap.add_argument("--student", default="DEMO-01")
    ap.add_argument("--photo", help="path to a real photo of the answer sheet (skips the synthetic one)")
    ap.add_argument("--paper-id", help="paper id that matches --photo")
    ap.add_argument("--out", default="artifacts/demo")
    ap.add_argument("--api-key")
    ap.add_argument("--units", default="U04,U05", help="units for the standard papers (focus gives faster evidence)")
    ap.add_argument("--papers", type=int, default=3, help="how many standard papers the student sits before the profile")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    h = {"X-API-Key": a.api_key} if a.api_key else {}

    print("1) health:", requests.get(f"{a.url}/health", timeout=10).json())

    if a.photo:
        _grade(a, h, a.paper_id, Path(a.photo))
    else:
        for k in range(a.papers):
            r = requests.post(f"{a.url}/papers", json={"mode": "standard", "student_id": a.student, "seed": k,
                                                         "units": a.units.split(","), "n_short": 0},
                              headers=h, timeout=60)
            r.raise_for_status()
            paper_id = r.json()["paper_id"]
            for kind in ("paper", "answer_key"):
                (out / f"{paper_id}_{kind}.pdf").write_bytes(
                    requests.get(f"{a.url}/papers/{paper_id}/{kind}.pdf", timeout=30).content)
            # simulate the student filling the sheet and taking a phone photo
            layout = requests.get(f"{a.url}/papers/{paper_id}/layout", timeout=30).json()["pages"][0]
            rng = random.Random(7 + k)
            img, _ = fill_sheet(render_sheet_bgr(str(out / f"{paper_id}_paper.pdf"), 150), layout, 150 / 72, rng)
            photo_path = out / f"{paper_id}_photo.jpg"
            cv2.imwrite(str(photo_path), photograph(img, rng))
            print(f"2) paper {paper_id} ({len(r.json()['questions'])} questions) -> {out}")
            _grade(a, h, paper_id, photo_path)

    prof = requests.get(f"{a.url}/students/{a.student}/profile", timeout=30).json()
    print(f"5) profile: {prof['summary']}")
    for s in prof["weakest_skills"][:5]:
        print(f"     weak  {s['skill_id']}  p={s['p_correct']:.2f}  {s.get('skill_name', '')}")

    p2 = requests.post(f"{a.url}/papers", json={"mode": "personalized", "student_id": a.student}, headers=h, timeout=60)
    p2.raise_for_status()
    reasons = {}
    for q in p2.json()["questions"]:
        reasons[q["reason"]] = reasons.get(q["reason"], 0) + 1
    print(f"6) personalized paper {p2.json()['paper_id']}: {reasons}")


def _grade(a, h, paper_id, photo_path: Path) -> None:
    with open(photo_path, "rb") as f:
        g = requests.post(f"{a.url}/grade", data={"paper_id": paper_id, "student_id": a.student},
                          files={"image": (photo_path.name, f, "image/jpeg")}, headers=h, timeout=120)
    g.raise_for_status()
    gj = g.json()
    print(f"   graded {paper_id}: {gj['score']}/{gj['total']}  blank={gj['blank']}  "
          f"needs_review={gj['needs_review']}  stored={gj['stored_attempts']}")


if __name__ == "__main__":
    main()
