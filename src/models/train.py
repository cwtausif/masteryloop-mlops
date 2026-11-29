"""Train, compare, gate and register the mastery model.

  python -m src.models.train

Steps:
  1. Split students (not rows) into train/test, so the test set is truly unseen students.
  2. Fit baseline, BKT, PFA and XGBoost; log params, metrics and the model to MLflow.
  3. Pick the best test AUC. It is promoted only if it clears the floor AND beats the
     baseline by the configured margin AND (if a production model exists) is not worse
     than production on the same test set. Otherwise production stays as it is.
  4. Keep the previous production model as `previous.joblib` for rollback.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import joblib
import mlflow
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, log_loss, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit

from src.common.config import ROOT, model_cfg, path, pipeline_cfg, tracking_uri
from src.models.mastery import build
from src.models.pyfunc import MasteryPyfunc
from src.papers.question_bank import load_curriculum

REGISTRY_NAME = "masteryloop-mastery"
PROD = "models/production/mastery_model.joblib"
PREV = "models/production/previous.joblib"
TUNED_PATH = "reports/tuned_params.json"


def split(df: pd.DataFrame, test_size: float, seed: int):
    gss = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    tr, te = next(gss.split(df, groups=df["student_id"]))
    return df.iloc[tr].reset_index(drop=True), df.iloc[te].reset_index(drop=True)


def evaluate(y, p) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return {"auc": float(roc_auc_score(y, p)), "logloss": float(log_loss(y, p)),
            "accuracy": float(accuracy_score(y, p >= 0.5))}


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                       stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return "unknown"


def data_version() -> str:
    """DVC hash of the processed features if tracked, else file size + mtime."""
    lock = ROOT / "dvc.lock"
    if lock.exists():
        import yaml

        stages = yaml.safe_load(lock.read_text(encoding="utf-8")).get("stages", {})
        for out in stages.get("features", {}).get("outs", []):
            if out["path"].endswith("attempts_features.parquet"):
                return out.get("md5", "unknown")
    p = ROOT / pipeline_cfg()["data"]["processed_path"]
    return f"size{p.stat().st_size}" if p.exists() else "unknown"


def feature_repo_version() -> str:
    """Short hash of the Feast feature definitions, logged with every run."""
    import hashlib

    h = hashlib.md5(usedforsecurity=False)  # a version fingerprint, not security
    for f in sorted((ROOT / "feature_store" / "feature_repo").glob("*")):
        if f.is_file() and f.suffix in {".py", ".yaml"}:
            h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:10]


def main() -> dict:
    cfg, mcfg = pipeline_cfg(), model_cfg()
    df = pd.read_parquet(ROOT / cfg["data"]["processed_path"])
    train, test = split(df, cfg["split"]["test_size"], cfg["split"]["seed"])
    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(cfg["tracking"]["experiment_name"])
    commit, dversion = git_commit(), data_version()

    candidates = dict(mcfg["models"])
    tuned_file = ROOT / TUNED_PATH
    if tuned_file.exists():  # best params from src.models.tune become one more candidate
        candidates["xgboost_tuned"] = json.loads(tuned_file.read_text(encoding="utf-8"))["best_params"]

    results, fitted = {}, {}
    for name, params in candidates.items():
        model_type = "xgboost" if name.startswith("xgboost") else name
        with mlflow.start_run(run_name=name) as run:
            t0 = time.time()
            model = build(model_type, params).fit(train)
            metrics = evaluate(test["correct"], model.predict(test))
            metrics["train_seconds"] = round(time.time() - t0, 2)
            mlflow.log_params({"model": name, **{k: v for k, v in (params or {}).items()},
                               "n_train_rows": len(train), "n_test_rows": len(test),
                               "n_train_students": train.student_id.nunique(),
                               "data_source": cfg["data"]["source"], "data_version": dversion,
                               "feature_repo_version": feature_repo_version(),
                               "git_commit": commit, "curriculum_version": load_curriculum().version})
            mlflow.log_metrics(metrics)
            tmp = path(f"artifacts/models/{name}.joblib")
            joblib.dump(model, tmp)
            mlflow.pyfunc.log_model(name=name, python_model=MasteryPyfunc(), artifacts={"model": str(tmp)},
                                    code_paths=[str(ROOT / "src")])
            ensure_run_artifacts(run.info.run_id, name, tmp)
            results[name] = {**metrics, "run_id": run.info.run_id}
            fitted[name] = model
            print(f"{name:9s} auc={metrics['auc']:.4f} logloss={metrics['logloss']:.4f} "
                  f"acc={metrics['accuracy']:.4f} ({metrics['train_seconds']}s)")

    gate = mcfg["quality_gate"]
    best = max((k for k in results if k != "baseline"), key=lambda k: results[k]["auc"])
    b_auc, base_auc = results[best]["auc"], results["baseline"]["auc"]
    checks = {"min_auc": b_auc >= gate["min_auc"],
              "beats_baseline": b_auc - base_auc >= gate["min_gain_over_baseline"]}

    prod_path = ROOT / PROD
    prod_auc = None
    if prod_path.exists():
        prod = joblib.load(prod_path)
        prod_auc = evaluate(test["correct"], prod["model"].predict(test))["auc"]
        checks["not_worse_than_production"] = b_auc >= prod_auc - 0.002
    promoted = all(checks.values())

    report = {"selected": best, "promoted": promoted, "checks": checks, "candidate_auc": b_auc,
              "baseline_auc": base_auc, "production_auc_before": prod_auc, "results": results,
              "data_version": dversion, "git_commit": commit,
              "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds")}
    with open(path(cfg["registry"]["report_path"]), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=2)

    if promoted:
        if prod_path.exists():
            shutil.copy(prod_path, path(PREV))
        joblib.dump({"model": fitted[best], "name": best, "metrics": results[best], "data_version": dversion,
                     "git_commit": commit, "curriculum_version": load_curriculum().version,
                     "trained_at": report["evaluated_at"]}, path(PROD))
        try:  # MLflow Model Registry: new version, alias "champion" points at production
            mv = register_champion(results[best]["run_id"], best, b_auc)
            print(f"Registered {REGISTRY_NAME} v{mv.version} as 'champion'")
        except Exception as e:
            print(f"(model registry skipped: {e})")
        print(f"Promoted {best} (AUC {b_auc:.4f}, baseline {base_auc:.4f}) -> {PROD}")
    else:
        failed = [k for k, v in checks.items() if not v]
        print(f"NOT promoted: {best} failed {failed}. Production model unchanged.")
    return report


def ensure_run_artifacts(run_id: str, name: str, model_file: Path) -> None:
    """MLflow 3 stores logged models outside the run. Tracking servers without the logged-model API
    (e.g. DagsHub) then show no model under the run, so also save the pyfunc model as plain run artifacts."""
    import tempfile

    client = mlflow.MlflowClient()
    if client.list_artifacts(run_id, name):
        return
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / name
        mlflow.pyfunc.save_model(str(out), python_model=MasteryPyfunc(), artifacts={"model": str(model_file)},
                                 code_paths=[str(ROOT / "src")])
        client.log_artifacts(run_id, str(out), artifact_path=name)


def register_champion(run_id: str, name: str, auc: float):
    """Register the run's model and point the alias 'champion' at it. Falls back to the classic
    create_model_version call on servers that cannot resolve MLflow 3 logged models (e.g. DagsHub)."""
    client = mlflow.MlflowClient()
    try:
        mv = mlflow.register_model(f"runs:/{run_id}/{name}", REGISTRY_NAME)
    except Exception:
        try:
            client.get_registered_model(REGISTRY_NAME)
        except Exception:
            client.create_registered_model(REGISTRY_NAME)
        source = f"{client.get_run(run_id).info.artifact_uri}/{name}"
        mv = client.create_model_version(REGISTRY_NAME, source=source, run_id=run_id)
    client.set_model_version_tag(REGISTRY_NAME, mv.version, "auc", f"{auc:.4f}")
    client.set_registered_model_alias(REGISTRY_NAME, "champion", mv.version)
    return mv


def rollback() -> None:
    """Restore the previous production model."""
    prev = ROOT / PREV
    if not prev.exists():
        raise SystemExit("No previous model to roll back to.")
    shutil.copy(prev, ROOT / PROD)
    print(f"Rolled back production to {joblib.load(prev)['name']} from {PREV}")


if __name__ == "__main__":
    import sys

    rollback() if "--rollback" in sys.argv else main()
