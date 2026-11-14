"""Scan checker tests on synthetic phone photos with known ground truth."""
import numpy as np
import pytest

from src.common.config import ROOT
from src.grading.omr import AlignmentError, MarkDetector, decide, grade, read_sheet


def _detector():
    return MarkDetector.load(ROOT / "models/production/mark_detector.joblib")


def test_reads_a_filled_sheet(filled_sheet):
    paper, info, photo, truth = filled_sheet
    res = read_sheet(photo, paper, info["paper_pdf"], _detector())
    assert res.paper_id == paper["paper_id"]
    right = sum(({a["selected"]} if a["selected"] else set()) == truth[q] for q, a in res.answers.items())
    assert right >= 14, f"read {right}/15 correctly"


def test_grade_matches_answer_key(filled_sheet):
    paper, info, photo, truth = filled_sheet
    out = grade(read_sheet(photo, paper, info["paper_pdf"], _detector()), paper)
    assert out["total"] == 15
    for r in out["results"]:
        if r["status"] == "ok":
            assert r["correct"] == (r["selected"] == r["answer"])


def test_photo_without_markers_is_rejected(filled_sheet):
    paper, info, _, _ = filled_sheet
    blank = np.full((1200, 900, 3), 255, np.uint8)
    with pytest.raises(AlignmentError):
        read_sheet(blank, paper, info["paper_pdf"], _detector())


@pytest.mark.parametrize("scores,expected", [
    ({"A": 0.9, "B": 0.1, "C": 0.0, "D": 0.0}, ("A", "ok")),
    ({"A": 0.1, "B": 0.1, "C": 0.0, "D": 0.0}, (None, "blank")),
    ({"A": 0.9, "B": 0.85, "C": 0.0, "D": 0.0}, (None, "multiple_marks")),
    ({"A": 0.99, "B": 0.55, "C": 0.0, "D": 0.0}, ("A", "low_confidence")),
])
def test_decision_rules(scores, expected):
    assert decide(scores) == expected
