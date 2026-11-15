"""Build the mastery model's feature rows from the Feast feature store.

Two paths, one mapping:
  historical_features(store, attempts)   offline store, point-in-time correct (training)
  online_features(store, student, skills) online store, latest values (serving)

Both return the same columns as src.features.build.FEATURES, computed with the same
formulas, so a model trained on one path can be served from the other. The tests check
that the Feast path reproduces build_features exactly (no training-serving skew).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.features.build import FEATURES

SKILL_COLS = ["skill_attempts", "skill_correct", "skill_acc", "skill_recent_acc", "last_attempt_epoch"]
FEATURE_REFS = ([f"student_skill_stats:{c}" for c in SKILL_COLS] +
                ["student_stats:student_attempts", "student_stats:student_acc", "student_unit_stats:unit_acc"])
DEFAULTS = {"skill_attempts": 0, "skill_correct": 0, "skill_acc": 0.5, "skill_recent_acc": 0.5,
            "student_attempts": 0, "student_acc": 0.5, "unit_acc": 0.5}
MAX_DAYS = 60.0


def _to_model_rows(raw: pd.DataFrame, now_epoch: np.ndarray, difficulty) -> pd.DataFrame:
    raw = raw.copy()
    for col, val in DEFAULTS.items():  # never-seen student/skill/unit: same values StudentState starts from
        raw[col] = raw[col].fillna(val)
    days = (now_epoch - raw["last_attempt_epoch"].to_numpy(dtype=float)) / 86400
    days = np.where(np.isnan(days), MAX_DAYS, np.minimum(days, MAX_DAYS))
    out = pd.DataFrame({
        "skill_attempts": raw["skill_attempts"].astype(float),
        "skill_correct": raw["skill_correct"].astype(float),
        "skill_wrong": (raw["skill_attempts"] - raw["skill_correct"]).astype(float),
        "skill_acc": raw["skill_acc"].astype(float),
        "skill_recent_acc": raw["skill_recent_acc"].astype(float),
        "unit_acc": raw["unit_acc"].astype(float),
        "student_attempts": raw["student_attempts"].astype(float),
        "student_acc": raw["student_acc"].astype(float),
        "days_since_skill": days,
        "difficulty": np.asarray(difficulty, dtype=float) * np.ones(len(raw)),
    })
    return out[FEATURES]


def historical_features(store, attempts: pd.DataFrame) -> pd.DataFrame:
    """Point-in-time features for each attempt: the state just BEFORE it (offline store)."""
    ts = pd.to_datetime(attempts["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize("UTC")
    ts = ts.reset_index(drop=True)
    entity_df = pd.DataFrame({
        "row": np.arange(len(attempts)),
        "student_id": attempts["student_id"].to_numpy(),
        "skill_id": attempts["skill_id"].to_numpy(),
        "unit_id": attempts["unit_id"].to_numpy(),
        # one microsecond earlier, so the attempt itself is never part of its own features
        "event_timestamp": ts - pd.to_timedelta(1, unit="us"),
    })
    raw = store.get_historical_features(entity_df=entity_df, features=FEATURE_REFS).to_df()
    raw = raw.sort_values("row").reset_index(drop=True)
    now = (ts - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().to_numpy()
    rows = _to_model_rows(raw, now, attempts["difficulty"].to_numpy())
    rows.index = attempts.index
    return rows


def online_features(store, student_id: str, skills: list[str], units: dict[str, str], difficulty: int = 2,
                    now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Latest features for a student's next question on each skill (online store)."""
    now = now or pd.Timestamp.now(tz="UTC")
    entity_rows = [{"student_id": student_id, "skill_id": s, "unit_id": units.get(s, "")} for s in skills]
    raw = pd.DataFrame(store.get_online_features(features=FEATURE_REFS, entity_rows=entity_rows).to_dict())
    rows = _to_model_rows(raw, np.full(len(skills), now.timestamp()), difficulty)
    rows.insert(0, "skill_id", skills)
    return rows
