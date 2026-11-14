"""Shared fixtures. Model tests expect the pipeline to have run (dvc repro, or `make pipeline-quick` in CI)."""
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def small_attempts():
    from src.data.simulate import simulate

    return simulate(n_students=120, attempts=(30, 60), seed=3)


@pytest.fixture(scope="session")
def small_features(small_attempts):
    from src.features.build import build_features

    return build_features(small_attempts)


@pytest.fixture(scope="session")
def production_bundle():
    import joblib

    p = ROOT / "models/production/mastery_model.joblib"
    if not p.exists():
        pytest.fail("No production mastery model. Run the pipeline first (dvc repro or make pipeline-quick).")
    return joblib.load(p)


@pytest.fixture()
def filled_sheet(tmp_path):
    """A rendered paper plus a synthetic phone photo of a filled answer sheet with known truth."""
    from src.grading.synth import fill_sheet, photograph, render_sheet_bgr
    from src.papers.generator import generate_standard
    from src.papers.render import render_paper

    paper = generate_standard(seed=11, student_id="TEST-001")
    info = render_paper(paper, tmp_path)
    sheet = render_sheet_bgr(info["paper_pdf"], 150)
    rng = random.Random(21)
    img, truth = fill_sheet(sheet, paper["layout"]["pages"][0], 150 / 72, rng, p_double=0.0)
    return paper, info, photograph(img, rng, 1.0), truth
