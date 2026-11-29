"""Model and data monitoring: data quality, input drift, and live model performance.

  python -m src.monitoring.monitor                     # live log vs training data
  python -m src.monitoring.monitor --live some.csv     # any attempts file (e.g. a simulated drifted cohort)

Reference = the attempts the production model was trained on. Live = graded attempts
from the API (data/live/attempts_live.csv). The report goes to reports/monitoring.json;
the API exposes it to Prometheus as gauges, and Prometheus alert rules fire on it.

Checks
  data quality     the same schema/range/curriculum validation the pipeline uses
  correctness      two-proportion z-test on the share of correct answers
  skill mix        PSI over (class, unit) of the questions answered
  difficulty mix   PSI over question difficulty
  performance      AUC and accuracy of the production model on live attempts, now that
                   their real outcomes are known (each prediction uses only earlier answers)
A retrain is recommended when drift is detected or live AUC falls below the gate floor.
This is a lightweight custom detector (the course allows Evidently "or an equivalent").
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, roc_auc_score

from src.common.config import ROOT, model_cfg, path, pipeline_cfg
from src.data.simulate import ID_DTYPES
from src.data.validate import validate
from src.features.build import build_features

LIVE_PATH = "data/live/attempts_live.csv"
REPORT_PATH = "reports/monitoring.json"
THRESHOLDS = {"min_rows": 100, "psi": 0.2, "z": 3.0, "min_rate_change": 0.05, "auc_drop": 0.05}


def psi(reference: pd.Series, live: pd.Series, eps: float = 1e-4) -> float:
    """Population Stability Index over categories. Above 0.2 is usually read as a real shift."""
    cats = sorted(set(reference) | set(live))
    r = reference.value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy() + eps
    lv = live.value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy() + eps
    return float(np.sum((lv - r) * np.log(lv / r)))


def two_proportion_z(p1: float, n1: int, p2: float, n2: int) -> float:
    pooled = (p1 * n1 + p2 * n2) / (n1 + n2)
    se = math.sqrt(max(pooled * (1 - pooled) * (1 / n1 + 1 / n2), 1e-12))
    return (p2 - p1) / se


def _unit_key(df: pd.DataFrame) -> pd.Series:
    return df["skill_id"].str.split("-").str[:2].str.join("-")  # e.g. C10-U02


def live_performance(live: pd.DataFrame) -> dict:
    bundle_path = ROOT / "models/production/mastery_model.joblib"
    if not bundle_path.exists():
        return {"status": "no_production_model"}
    bundle = joblib.load(bundle_path)
    feats = build_features(live)
    if feats["correct"].nunique() < 2:
        return {"status": "single_class_outcomes", "model": bundle["name"]}
    p = np.clip(bundle["model"].predict(feats), 1e-6, 1 - 1e-6)
    auc = float(roc_auc_score(feats["correct"], p))
    return {"status": "ok", "model": bundle["name"], "live_auc": round(auc, 4),
            "live_accuracy": round(float(accuracy_score(feats["correct"], p >= 0.5)), 4),
            "training_auc": round(float(bundle["metrics"]["auc"]), 4),
            "predicted_rate": round(float(p.mean()), 4), "observed_rate": round(float(feats["correct"].mean()), 4)}


def monitor(reference: pd.DataFrame, live: pd.DataFrame, thresholds: dict | None = None) -> dict:
    t = {**THRESHOLDS, **(thresholds or {})}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    quality = validate(live) if len(live) else {"passed": True, "errors": [], "warnings": [], "rows": 0}
    report = {"generated_at": now, "rows_reference": int(len(reference)), "rows_live": int(len(live)),
              "thresholds": t, "data_quality": {"passed": quality["passed"], "errors": quality["errors"],
                                                "warnings": quality["warnings"]}}
    if len(live) < t["min_rows"]:
        report.update(status="insufficient_data", drift_detected=False, drift_score=0.0,
                      performance_drop=False, retrain_recommended=False)
        return report

    ok_rows = live["correct"].isin([0, 1])
    p_ref, p_live = float(reference["correct"].mean()), float(live.loc[ok_rows, "correct"].mean())
    z = two_proportion_z(p_ref, len(reference), p_live, int(ok_rows.sum()))
    checks = {
        "correctness": {"reference": round(p_ref, 4), "live": round(p_live, 4), "z": round(z, 2),
                        "drift": abs(z) > t["z"] and abs(p_live - p_ref) > t["min_rate_change"]},
        "skill_mix": {"psi": round(psi(_unit_key(reference), _unit_key(live)), 4)},
        "difficulty_mix": {"psi": round(psi(reference["difficulty"], live["difficulty"]), 4)},
    }
    for k in ("skill_mix", "difficulty_mix"):
        checks[k]["drift"] = checks[k]["psi"] > t["psi"]
    valid = live[live["correct"].isin([0, 1])]  # bad rows are reported above, never scored
    perf = live_performance(valid) if len(valid) >= t["min_rows"] else {"status": "insufficient_valid_rows"}
    floor = model_cfg()["quality_gate"]["min_auc"]
    drop = perf.get("status") == "ok" and (perf["live_auc"] < floor or
                                           perf["live_auc"] < perf["training_auc"] - t["auc_drop"])
    drift = any(c["drift"] for c in checks.values())
    report.update(status="ok", checks=checks, performance=perf, drift_detected=drift,
                  drift_score=round(max(checks["skill_mix"]["psi"], checks["difficulty_mix"]["psi"],
                                        abs(z) / 10), 4),
                  performance_drop=bool(drop), retrain_recommended=bool(drift or drop or not quality["passed"]))
    return report


def main() -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", default=LIVE_PATH)
    ap.add_argument("--reference", default=pipeline_cfg()["data"]["training_path"])
    a = ap.parse_args()
    reference = pd.read_csv(ROOT / a.reference, parse_dates=["timestamp"], dtype=ID_DTYPES)
    live_file = ROOT / a.live
    live = pd.read_csv(live_file, parse_dates=["timestamp"], dtype=ID_DTYPES) if live_file.exists() else reference.head(0)
    report = monitor(reference, live)
    with open(path(REPORT_PATH), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=2)
    print(json.dumps({k: report[k] for k in ("status", "rows_live", "drift_detected", "drift_score",
                                             "performance_drop", "retrain_recommended")}, indent=2))
    return report


if __name__ == "__main__":
    main()
