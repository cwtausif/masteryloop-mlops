"""Tuning tests: search space bounds, output schema, and no use of test students."""
import json

import optuna

from src.common.config import ROOT, model_cfg
from src.models.tune import search_space


def test_search_space_respects_bounds():
    space = model_cfg()["tuning"]["xgboost_space"]
    study = optuna.create_study(sampler=optuna.samplers.RandomSampler(seed=0))
    for _ in range(20):
        params = search_space(study.ask(), space)
        for name, spec in space.items():
            assert spec["low"] <= params[name] <= spec["high"], name
        assert isinstance(params["max_depth"], int)


def test_tuned_params_report():
    report = json.loads((ROOT / "reports/tuned_params.json").read_text(encoding="utf-8"))
    assert set(report["best_params"]) == set(model_cfg()["tuning"]["xgboost_space"])
    assert 0.5 < report["best_val_auc"] <= 1


def test_tuning_never_sees_test_students(monkeypatch, small_features):
    import src.models.tune as tune

    seen = []
    real_build = tune.build

    def spy_build(name, params=None):
        model = real_build(name, params)
        fit = model.fit
        model.fit = lambda df: (seen.append(set(df["student_id"])), fit(df))[1]
        return model

    from src.common.config import pipeline_cfg
    from src.models.train import split

    cfg = pipeline_cfg()
    _, test = split(small_features, cfg["split"]["test_size"], cfg["split"]["seed"])
    monkeypatch.setattr(tune, "build", spy_build)
    monkeypatch.setattr(tune.pd, "read_parquet", lambda *_a, **_k: small_features)
    monkeypatch.setattr(tune, "TUNED_PATH", "artifacts/test_tuned.json")
    monkeypatch.setitem(tune.model_cfg()["tuning"], "n_trials", 2)
    tune.main()
    assert seen and all(not (s & set(test["student_id"])) for s in seen)
