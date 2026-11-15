"""Hyperparameter tuning for the XGBoost mastery model (Optuna + MLflow).

  python -m src.models.tune        # DVC stage: tune -> reports/tuned_params.json

Tuning only ever sees the TRAINING students: they are split again, by student, into
fit and validation parts. The held-out test students used by the quality gate are
never touched here, so the gate stays an honest check.

Every trial is a nested MLflow run under one parent run, so the whole search is
visible and comparable in the MLflow UI. The best parameters are written to
reports/tuned_params.json; src.models.train then trains "xgboost_tuned" as an
extra candidate that must pass the same quality gate as everything else.
"""
from __future__ import annotations

import json

import mlflow
import optuna
import pandas as pd

from src.common.config import ROOT, model_cfg, path, pipeline_cfg, tracking_uri
from src.models.mastery import build
from src.models.train import evaluate, split

TUNED_PATH = "reports/tuned_params.json"


def search_space(trial: optuna.Trial, space: dict) -> dict:
    params = {}
    for name, spec in space.items():
        kind, low, high = spec["type"], spec["low"], spec["high"]
        if kind == "int":
            params[name] = trial.suggest_int(name, low, high)
        else:
            params[name] = trial.suggest_float(name, low, high, log=spec.get("log", False))
    return params


def main() -> dict:
    cfg, tcfg = pipeline_cfg(), model_cfg()["tuning"]
    df = pd.read_parquet(ROOT / cfg["data"]["processed_path"])
    train, _test = split(df, cfg["split"]["test_size"], cfg["split"]["seed"])  # test is never used here
    fit_part, val_part = split(train, tcfg["val_size"], tcfg["seed"])

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(cfg["tracking"]["experiment_name"])
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    with mlflow.start_run(run_name="xgboost-tuning") as parent:
        mlflow.log_params({"n_trials": tcfg["n_trials"], "val_size": tcfg["val_size"], "sampler": "TPE",
                           "objective": "validation AUC (students split from training set)"})

        def objective(trial: optuna.Trial) -> float:
            params = search_space(trial, tcfg["xgboost_space"])
            with mlflow.start_run(run_name=f"trial-{trial.number:02d}", nested=True):
                model = build("xgboost", params).fit(fit_part)
                auc = evaluate(val_part["correct"], model.predict(val_part))["auc"]
                mlflow.log_params(params)
                mlflow.log_metric("val_auc", auc)
            return auc

        study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=tcfg["seed"]))
        study.optimize(objective, n_trials=tcfg["n_trials"])

        default_auc = evaluate(val_part["correct"],
                               build("xgboost", model_cfg()["models"]["xgboost"]).fit(fit_part).predict(val_part))["auc"]
        mlflow.log_params({f"best_{k}": v for k, v in study.best_params.items()})
        mlflow.log_metrics({"best_val_auc": study.best_value, "default_val_auc": default_auc})
        result = {"model": "xgboost", "best_params": study.best_params, "best_val_auc": round(study.best_value, 5),
                  "default_val_auc": round(default_auc, 5), "n_trials": tcfg["n_trials"],
                  "mlflow_parent_run": parent.info.run_id}

    with open(path(TUNED_PATH), "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=2)
    print(f"best val AUC {study.best_value:.4f} (defaults {default_auc:.4f}) with {study.best_params}")
    return result


if __name__ == "__main__":
    main()
