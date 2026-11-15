"""Feast feature store tests: definitions, source quality, no training-serving skew, online retrieval."""
import sys

import numpy as np
import pandas as pd
import pytest

from src.common.config import ROOT
from src.features.build import FEATURES, StudentState, build_features, feature_store_tables

REPO = ROOT / "feature_store" / "feature_repo"


@pytest.fixture(scope="module")
def store():
    if not (ROOT / "data" / "feast" / "registry.db").exists():
        pytest.fail("Feature store not materialized. Run: python -m feature_store.materialize")
    from feature_store.materialize import get_store

    return get_store()


@pytest.fixture(scope="module")
def defs():
    sys.path.insert(0, str(REPO))
    import entities
    import features

    return entities, features


def test_entities_and_views_are_consistent(defs):
    entities, features = defs
    assert entities.student.join_key == "student_id"
    assert entities.skill.join_key == "skill_id"
    views = {v.name: v for v in (features.student_skill_stats, features.student_stats, features.student_unit_stats)}
    for name, view in views.items():
        source = pd.read_parquet(view.batch_source.path)
        assert {f.name for f in view.schema} <= set(source.columns), name
        assert view.batch_source.timestamp_field == "event_timestamp"
        assert view.ttl.days >= 300


def test_source_tables_are_clean(small_attempts):
    tables = feature_store_tables(small_attempts)
    for name, t in tables.items():
        assert not t.isna().any().any(), name
        assert t["event_timestamp"].notna().all()
    ss = tables["student_skill"]
    assert (ss["skill_attempts"] >= 1).all() and (ss["skill_correct"] <= ss["skill_attempts"]).all()
    for col in ("skill_acc", "skill_recent_acc"):
        assert ss[col].between(0, 1, inclusive="neither").all()
    assert tables["student"]["student_acc"].between(0, 1, inclusive="neither").all()
    # one row per attempt, timestamps non-decreasing within each student
    assert len(ss) == len(small_attempts)
    assert ss.groupby("student_id")["event_timestamp"].apply(lambda s: s.is_monotonic_increasing).all()


def test_offline_store_reproduces_training_features(store):
    """Point-in-time features from Feast equal the features the model was trained on."""
    from src.features.online import historical_features

    feats = pd.read_parquet(ROOT / "data/processed/attempts_features.parquet")
    sample = feats.sample(1500, random_state=1)
    hist = historical_features(store, sample)
    np.testing.assert_allclose(hist[FEATURES].to_numpy(), sample[FEATURES].to_numpy(dtype=float), atol=1e-4)


def test_online_store_matches_full_history(store):
    """Latest online values equal what StudentState computes from the student's whole history."""
    from src.features.online import online_features

    raw = pd.read_csv(ROOT / "data/raw/attempts_simulated.csv", parse_dates=["timestamp"])
    sid = raw["student_id"].iloc[0]
    hist = raw[raw["student_id"] == sid].sort_values("timestamp")
    skills = list(hist["skill_id"].unique()[:5])
    units = dict(zip(hist["skill_id"], hist["unit_id"]))
    now = pd.Timestamp("2027-01-01", tz="UTC")
    online = online_features(store, sid, skills, units, difficulty=2, now=now)
    state = StudentState()
    for r in hist.itertuples(index=False):
        state.update(r.skill_id, r.unit_id, r.timestamp, int(r.correct))
    expected = np.array([state.features(s, units[s], 2, now.tz_localize(None)) for s in skills], dtype=float)
    np.testing.assert_allclose(online[FEATURES].to_numpy(), expected, atol=1e-4)


def test_unknown_student_gets_neutral_defaults(store):
    from src.features.online import online_features

    rows = online_features(store, "NOBODY", ["C9-U01-S01"], {"C9-U01-S01": "U01"})
    r = rows.iloc[0]
    assert r["skill_attempts"] == 0 and r["skill_acc"] == 0.5 and r["student_acc"] == 0.5
    assert r["days_since_skill"] == 60


def test_training_features_match_build_features(small_attempts):
    """The Feast sources use the same running state as the training features."""
    feats = build_features(small_attempts)
    ss = feature_store_tables(small_attempts)["student_skill"]
    # the state after attempt k equals the features of the next attempt on that skill
    nxt = feats.groupby(["student_id", "skill_id"]).nth(1)
    first_after = ss.groupby(["student_id", "skill_id"]).nth(0)
    merged = nxt.merge(first_after, on=["student_id", "skill_id"], suffixes=("", "_state"))
    assert (merged["skill_attempts"] == merged["skill_attempts_state"]).all()
    np.testing.assert_allclose(merged["skill_acc"], merged["skill_acc_state"], atol=1e-6)
