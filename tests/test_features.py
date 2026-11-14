"""Feature tests: features must only use the past (no leakage)."""

from src.features.build import FEATURES, build_features


def test_first_attempt_has_no_history(small_features):
    first = small_features.groupby("student_id").head(1)
    assert (first["student_attempts"] == 0).all()
    assert (first["skill_attempts"] == 0).all()


def test_counts_match_previous_attempts(small_features):
    df = small_features
    sid = df["student_id"].iloc[0]
    one = df[df["student_id"] == sid].reset_index(drop=True)
    for i in range(1, len(one)):
        prev = one.iloc[:i]
        same = prev[prev["skill_id"] == one.loc[i, "skill_id"]]
        assert one.loc[i, "skill_attempts"] == len(same)
        assert one.loc[i, "skill_correct"] == same["correct"].sum()


def test_current_answer_does_not_leak(small_attempts):
    flipped = small_attempts.copy()
    flipped["correct"] = 1 - flipped["correct"]
    a, b = build_features(small_attempts), build_features(flipped)
    first_rows = a.groupby("student_id").head(1).index
    cols = [c for c in FEATURES if c != "difficulty"]
    assert (a.loc[first_rows, cols].values == b.loc[first_rows, cols].values).all()
