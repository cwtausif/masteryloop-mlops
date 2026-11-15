"""BentoML serving path: predictions, validation errors and model metadata."""
import pytest

bentoml = pytest.importorskip("bentoml")

from pydantic import ValidationError  # noqa: E402

from src.serving.bentoml_service import Attempt, MasteryService  # noqa: E402


@pytest.fixture(scope="module")
def svc(production_bundle):
    return MasteryService.inner()


def test_predict_returns_probabilities(svc):
    out = svc.predict(skills=["C9-U05-S01", "C10-U01-S01"], history=[Attempt(skill_id="C9-U05-S01", correct=1)])
    assert set(out["predictions"]) == {"C9-U05-S01", "C10-U01-S01"}
    assert all(0 <= v <= 1 for v in out["predictions"].values())
    assert out["model"] and out["model_source"]


def test_unknown_skill_is_rejected(svc):
    with pytest.raises(bentoml.exceptions.InvalidArgument):
        svc.predict(skills=["NOT-A-SKILL"])


def test_answers_must_be_zero_or_one():
    with pytest.raises(ValidationError):
        Attempt(skill_id="C9-U05-S01", correct=3)


def test_model_info_reports_version_metadata(svc, production_bundle):
    info = svc.model_info()
    assert info["name"] == production_bundle["name"] and info["metrics"]["auc"] > 0.5
