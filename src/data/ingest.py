"""Ingestion: base dataset + graded live answers -> the training dataset.

  python -m src.data.ingest        # DVC stage: ingest -> data/raw/attempts_training.csv

Base data is the simulated cohort (or ASSISTments, see data.source). Graded answers that the API
stored in data/live/attempts_live.csv are appended after their own validation; rows that fail
(unknown skills, bad values) are dropped and counted, never trained on. This is what makes
retraining learn from new labels.
"""
from __future__ import annotations

import json

import pandas as pd

from src.common.config import ROOT, path, pipeline_cfg
from src.data.simulate import COLUMNS, ID_DTYPES, load_assistments
from src.papers.question_bank import load_curriculum

LIVE_PATH = "data/live/attempts_live.csv"


def load_base() -> pd.DataFrame:
    cfg = pipeline_cfg()["data"]
    if cfg["source"] == "assistments":
        return load_assistments(str(ROOT / cfg["assistments_path"]))
    return pd.read_csv(ROOT / cfg["simulated_path"], parse_dates=["timestamp"], dtype=ID_DTYPES)


def clean_live(live: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    known = set(load_curriculum().skills)
    ok = (live["correct"].isin([0, 1]) & live["skill_id"].isin(known) & live["difficulty"].isin([1, 2, 3])
          & live[COLUMNS].notna().all(axis=1))
    return live[ok][COLUMNS], {"live_rows": int(len(live)), "live_used": int(ok.sum()),
                               "live_dropped": int((~ok).sum())}


def ingest() -> tuple[pd.DataFrame, dict]:
    base = load_base()
    live_file = ROOT / LIVE_PATH
    summary = {"base_rows": int(len(base)), "live_rows": 0, "live_used": 0, "live_dropped": 0}
    if live_file.exists():
        live = pd.read_csv(live_file, parse_dates=["timestamp"], dtype=ID_DTYPES)
        live, info = clean_live(live)
        summary.update(info)
        base = pd.concat([base, live], ignore_index=True)
    base = base.drop_duplicates(["student_id", "paper_id", "question_id"], keep="last")
    base = base.sort_values(["student_id", "timestamp"], kind="stable").reset_index(drop=True)
    summary["training_rows"] = int(len(base))
    return base, summary


def main() -> dict:
    df, summary = ingest()
    df.to_csv(path(pipeline_cfg()["data"]["training_path"]), index=False, lineterminator="\n")
    with open(path("reports/ingest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary))
    return summary


if __name__ == "__main__":
    main()
