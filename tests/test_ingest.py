"""Ingestion tests: live answers are merged, bad live rows never reach training."""
import pandas as pd

import src.data.ingest as ingest_mod
from src.data.simulate import simulate


def test_live_answers_are_merged_and_bad_rows_dropped(tmp_path, monkeypatch):
    base = simulate(n_students=40, attempts=(30, 40), seed=21)
    live = simulate(n_students=10, attempts=(30, 40), seed=22, id_prefix="LIVE")
    live.loc[live.index[0], "correct"] = 5            # bad value
    live.loc[live.index[1], "skill_id"] = "C9-U99-S99"  # unknown skill
    live_file = tmp_path / "live.csv"
    live.to_csv(live_file, index=False)
    monkeypatch.setattr(ingest_mod, "load_base", lambda: base)
    monkeypatch.setattr(ingest_mod, "ROOT", tmp_path)
    monkeypatch.setattr(ingest_mod, "LIVE_PATH", "live.csv")
    df, summary = ingest_mod.ingest()
    assert summary["live_rows"] == len(live) and summary["live_dropped"] == 2
    assert summary["training_rows"] == len(base) + len(live) - 2
    assert df["correct"].isin([0, 1]).all() and "C9-U99-S99" not in set(df["skill_id"])
    assert df.groupby("student_id")["timestamp"].apply(lambda s: s.is_monotonic_increasing).all()


def test_no_live_file_means_base_only(tmp_path, monkeypatch):
    base = simulate(n_students=20, attempts=(30, 40), seed=23)
    monkeypatch.setattr(ingest_mod, "load_base", lambda: base)
    monkeypatch.setattr(ingest_mod, "ROOT", tmp_path)
    df, summary = ingest_mod.ingest()
    assert summary["live_rows"] == 0 and len(df) == len(base)
    pd.testing.assert_frame_equal(df.reset_index(drop=True), base.sort_values(["student_id", "timestamp"],
                                  kind="stable").reset_index(drop=True), check_dtype=False)
