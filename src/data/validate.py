"""Data validation: schema, types, ranges, IDs and curriculum mapping.

Runs as its own pipeline stage so bad data stops the pipeline before training.
  python -m src.data.validate            # validates the configured source, writes reports/data_validation.json
"""
from __future__ import annotations

import json
import sys

import pandas as pd

from src.common.config import ROOT, path, pipeline_cfg
from src.data.simulate import COLUMNS, load_assistments
from src.papers.question_bank import load_curriculum


def load_raw() -> pd.DataFrame:
    cfg = pipeline_cfg()["data"]
    if cfg["source"] == "assistments":
        return load_assistments(str(ROOT / cfg["assistments_path"]))
    return pd.read_csv(ROOT / cfg["simulated_path"], parse_dates=["timestamp"])


def validate(df: pd.DataFrame, check_curriculum: bool = True) -> dict:
    errors, warnings = [], []
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        return {"passed": False, "errors": [f"missing columns {missing}"], "warnings": [], "rows": len(df)}
    if df.empty:
        errors.append("no rows")
    nulls = df[COLUMNS].isna().sum()
    for c, n in nulls[nulls > 0].items():
        errors.append(f"{n} null values in {c}")
    if not df["correct"].isin([0, 1]).all():
        errors.append("correct must be 0 or 1")
    if not df["difficulty"].isin([1, 2, 3]).all():
        errors.append("difficulty must be 1, 2 or 3")
    if not pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
        errors.append("timestamp is not a datetime")
    dupes = df.duplicated(["student_id", "paper_id", "question_id"]).sum()
    if dupes:
        warnings.append(f"{dupes} repeated (student, paper, question) rows")
    if check_curriculum and pipeline_cfg()["data"]["source"] != "assistments":
        known = set(load_curriculum().skills)
        unknown = sorted(set(df["skill_id"]) - known)
        if unknown:
            errors.append(f"{len(unknown)} skill ids not in curriculum {load_curriculum().version}: {unknown[:5]}")
    acc = float(df["correct"].mean()) if len(df) else 0.0
    if not 0.2 <= acc <= 0.95:
        warnings.append(f"overall accuracy {acc:.3f} looks unusual")
    per_student = df.groupby("student_id").size()
    return {
        "passed": not errors, "errors": errors, "warnings": warnings, "rows": int(len(df)),
        "students": int(df["student_id"].nunique()), "skills": int(df["skill_id"].nunique()),
        "accuracy": round(acc, 4), "attempts_per_student_median": float(per_student.median()) if len(df) else 0,
    }


def main() -> None:
    report = validate(load_raw())
    with open(path("reports/data_validation.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        sys.exit("Data validation failed; pipeline stopped.")


if __name__ == "__main__":
    main()
