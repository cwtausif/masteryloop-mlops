"""Model tests: interface, probability ranges, and that real models beat the baseline."""
import numpy as np
import pytest
from sklearn.metrics import roc_auc_score

from src.common.config import model_cfg
from src.models.mastery import band, build
from src.models.train import split


@pytest.mark.parametrize("name", ["baseline", "bkt", "pfa", "xgboost"])
def test_model_outputs_probabilities(name, small_features):
    train, test = split(small_features, 0.25, 0)
    model = build(name, model_cfg()["models"][name]).fit(train)
    p = model.predict(test)
    assert len(p) == len(test)
    assert np.all((p >= 0) & (p <= 1))
    hist = test[test["student_id"] == test["student_id"].iloc[0]]
    nxt = model.predict_next(hist, ["C9-U01-S01", "C9-U05-S01"])
    assert set(nxt) == {"C9-U01-S01", "C9-U05-S01"}
    assert all(0 <= v <= 1 for v in nxt.values())


def test_bkt_beats_baseline(small_features):
    train, test = split(small_features, 0.25, 0)
    base = roc_auc_score(test["correct"], build("baseline").fit(train).predict(test))
    bkt = roc_auc_score(test["correct"], build("bkt", model_cfg()["models"]["bkt"]).fit(train).predict(test))
    assert bkt > base + 0.03


def test_bkt_mastery_rises_after_correct_answers(small_features):
    m = build("bkt").fit(small_features)
    import pandas as pd

    skill = "C9-U05-S01"
    hist = pd.DataFrame({"skill_id": [skill] * 4, "correct": [1, 1, 1, 1], "unit_id": ["U05"] * 4,
                         "timestamp": pd.date_range("2026-10-01", periods=4)})
    low = m.mastery(hist.head(0), [skill])[skill]
    high = m.mastery(hist, [skill])[skill]
    assert high > low


def test_banding_rules():
    cfg = model_cfg()["mastery_bands"]
    assert band(0.9, 10, cfg) == "strong"
    assert band(0.3, 10, cfg) == "weak"
    assert band(0.7, 10, cfg) == "developing"
    assert band(0.1, 1, cfg) == "insufficient_evidence"


def test_production_model_passed_quality_gate(production_bundle):
    gate = model_cfg()["quality_gate"]
    assert production_bundle["metrics"]["auc"] >= gate["min_auc"]
    assert production_bundle["curriculum_version"]
