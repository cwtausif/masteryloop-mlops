"""Load the production mastery model for serving.

MODEL_SOURCE=local  (default)  models/production/mastery_model.joblib, the file the quality gate promoted
MODEL_SOURCE=mlflow            the MLflow Model Registry version with alias MODEL_ALIAS (default "champion")
                               from MLFLOW_TRACKING_URI; the alias is moved only when a model is promoted,
                               so serving always picks a known, approved version.
"""
from __future__ import annotations

import os

import joblib

from src.common.config import ROOT

REGISTRY_NAME = "masteryloop-mastery"


def load_production_model() -> tuple[dict, str]:
    source = os.environ.get("MODEL_SOURCE", "local")
    if source == "mlflow":
        import mlflow

        alias = os.environ.get("MODEL_ALIAS", "champion")
        uri = f"models:/{REGISTRY_NAME}@{alias}"
        version = mlflow.MlflowClient().get_model_version_by_alias(REGISTRY_NAME, alias)
        model = mlflow.pyfunc.load_model(uri).unwrap_python_model().model
        return {"model": model, "name": getattr(model, "name", "unknown"), "version": version.version,
                "metrics": {"auc": float(version.tags.get("auc", "nan"))}}, uri
    path = ROOT / "models" / "production" / "mastery_model.joblib"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run the training pipeline first")
    return joblib.load(path), str(path.relative_to(ROOT))
