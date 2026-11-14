"""Causal per-attempt features for the mastery model.

Every feature for an attempt uses ONLY that student's earlier attempts, so training
matches serving exactly (no leakage). The same `StudentState` class builds training
features in batch and the "what happens on the next question" features at serving
time. The (student_id, skill_id) feature table written here is also the offline
source for the Feast feature store.

  python -m src.features.build     # data/processed/attempts_features.parquet + student_skill_features.parquet
"""
from __future__ import annotations

from collections import defaultdict, deque

import numpy as np
import pandas as pd

from src.common.config import path, pipeline_cfg

FEATURES = ["skill_attempts", "skill_correct", "skill_wrong", "skill_acc", "skill_recent_acc",
            "unit_acc", "student_attempts", "student_acc", "days_since_skill", "difficulty"]


class StudentState:
    """Running counts for one student. Feed attempts in time order."""

    def __init__(self):
        self.skill_n = defaultdict(int)
        self.skill_c = defaultdict(int)
        self.skill_recent = defaultdict(lambda: deque(maxlen=3))
        self.skill_last = {}
        self.unit_n = defaultdict(int)
        self.unit_c = defaultdict(int)
        self.n = 0
        self.c = 0

    def features(self, skill: str, unit: str, difficulty: int, ts: pd.Timestamp) -> list[float]:
        n, c = self.skill_n[skill], self.skill_c[skill]
        recent = self.skill_recent[skill]
        last = self.skill_last.get(skill)
        days = (ts - last).total_seconds() / 86400 if last is not None else 60.0
        return [n, c, n - c, (c + 1) / (n + 2), (sum(recent) + 1) / (len(recent) + 2),
                (self.unit_c[unit] + 1) / (self.unit_n[unit] + 2), self.n, (self.c + 1) / (self.n + 2),
                min(days, 60.0), difficulty]

    def update(self, skill: str, unit: str, ts: pd.Timestamp, correct: int) -> None:
        self.skill_n[skill] += 1
        self.skill_c[skill] += correct
        self.skill_recent[skill].append(correct)
        self.skill_last[skill] = ts
        self.unit_n[unit] += 1
        self.unit_c[unit] += correct
        self.n += 1
        self.c += correct


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["student_id", "timestamp"], kind="stable").reset_index(drop=True)
    feats = np.zeros((len(df), len(FEATURES)), dtype=np.float32)
    state, current = None, None
    cols = df[["student_id", "skill_id", "unit_id", "difficulty", "timestamp", "correct"]].itertuples(index=False)
    for i, (sid, skill, unit, diff, ts, correct) in enumerate(cols):
        if sid != current:
            state, current = StudentState(), sid
        feats[i] = state.features(skill, unit, int(diff), ts)
        state.update(skill, unit, ts, int(correct))
    new = pd.DataFrame(feats, columns=FEATURES).drop(columns=["difficulty"])  # already a raw column
    return pd.concat([df, new], axis=1)


def student_skill_table(df: pd.DataFrame) -> pd.DataFrame:
    """Latest per (student, skill) aggregates: the Feast entity table."""
    g = df.groupby(["student_id", "skill_id"])
    out = g.agg(attempts=("correct", "size"), correct=("correct", "sum"),
                last_attempt=("timestamp", "max")).reset_index()
    out["accuracy"] = (out["correct"] + 1) / (out["attempts"] + 2)
    recent = (df.sort_values("timestamp").groupby(["student_id", "skill_id"])["correct"]
              .apply(lambda s: (s.tail(3).sum() + 1) / (min(len(s), 3) + 2)).rename("recent_accuracy"))
    out = out.merge(recent.reset_index(), on=["student_id", "skill_id"])
    out["event_timestamp"] = out["last_attempt"]
    return out


def main() -> None:
    from src.data.validate import load_raw

    cfg = pipeline_cfg()["data"]
    raw = load_raw()
    feats = build_features(raw)
    feats.to_parquet(path(cfg["processed_path"]), index=False)
    student_skill_table(raw).to_parquet(path("data/processed/student_skill_features.parquet"), index=False)
    print(f"{len(feats)} rows x {len(FEATURES)} features -> {cfg['processed_path']}")


if __name__ == "__main__":
    main()
