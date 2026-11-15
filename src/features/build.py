"""Causal per-attempt features for the mastery model.

Every feature for an attempt uses ONLY that student's earlier attempts, so training
matches serving exactly (no leakage). The same `StudentState` class builds training
features in batch and the "what happens on the next question" features at serving
time. The per-attempt state tables in data/processed/feast/ are the offline sources of
the Feast feature store (feature_store/feature_repo).

  python -m src.features.build     # attempts_features.parquet + data/processed/feast/*.parquet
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


FEAST_DIR = "data/processed/feast"


def feature_store_tables(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Feast sources: the student's running stats right AFTER each attempt, stamped with that attempt's time.

    The offline store can then answer "what did we know about this student just before time t"
    (point-in-time join), and materializing the latest rows gives the online store. The numbers
    use exactly the same formulas as StudentState, so training and serving cannot drift apart.
    """
    df = df.sort_values(["student_id", "timestamp"], kind="stable")
    ss, st, su = [], [], []
    state, current = None, None
    for sid, skill, unit, ts, correct in df[["student_id", "skill_id", "unit_id", "timestamp", "correct"]].itertuples(
            index=False):
        if sid != current:
            state, current = StudentState(), sid
        state.update(skill, unit, ts, int(correct))
        n, c, recent = state.skill_n[skill], state.skill_c[skill], state.skill_recent[skill]
        ss.append((sid, skill, ts, n, c, (c + 1) / (n + 2), (sum(recent) + 1) / (len(recent) + 2), ts.timestamp()))
        st.append((sid, ts, state.n, (state.c + 1) / (state.n + 2)))
        su.append((sid, unit, ts, state.unit_n[unit], (state.unit_c[unit] + 1) / (state.unit_n[unit] + 2)))
    return {
        "student_skill": pd.DataFrame(ss, columns=["student_id", "skill_id", "event_timestamp", "skill_attempts",
                                                   "skill_correct", "skill_acc", "skill_recent_acc",
                                                   "last_attempt_epoch"]),
        "student": pd.DataFrame(st, columns=["student_id", "event_timestamp", "student_attempts", "student_acc"]),
        "student_unit": pd.DataFrame(su, columns=["student_id", "unit_id", "event_timestamp", "unit_attempts",
                                                  "unit_acc"]),
    }


def main() -> None:
    from src.data.validate import load_raw

    cfg = pipeline_cfg()["data"]
    raw = load_raw()
    feats = build_features(raw)
    feats.to_parquet(path(cfg["processed_path"]), index=False)
    for name, table in feature_store_tables(raw).items():
        table["event_timestamp"] = pd.to_datetime(table["event_timestamp"]).dt.tz_localize("UTC")
        table.to_parquet(path(f"{FEAST_DIR}/{name}.parquet"), index=False)
    print(f"{len(feats)} rows x {len(FEATURES)} features -> {cfg['processed_path']}")


if __name__ == "__main__":
    main()
