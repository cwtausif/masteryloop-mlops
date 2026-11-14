"""Data tests: schema validation, curriculum mapping, question bank integrity."""

from src.data.validate import validate
from src.papers.question_bank import load_bank, load_curriculum, validate_bank


def test_question_bank_is_valid():
    errors = validate_bank(load_bank(usable_only=False), load_curriculum())
    assert errors == [], errors[:10]


def test_bank_excludes_out_of_syllabus_from_papers():
    assert all(q["status"] != "out_of_syllabus" for q in load_bank())


def test_every_curriculum_skill_has_a_unit():
    cur = load_curriculum()
    assert len(cur.skills) >= 40
    assert all(row["unit_id"].startswith("U") for row in cur.skills.values())


def test_simulated_data_passes_validation(small_attempts):
    report = validate(small_attempts)
    assert report["passed"], report["errors"]


def test_validation_catches_bad_rows(small_attempts):
    bad = small_attempts.head(50).copy()
    bad.loc[bad.index[0], "correct"] = 3
    bad.loc[bad.index[1], "skill_id"] = "NOT-A-SKILL"
    report = validate(bad)
    assert not report["passed"]
    assert any("correct" in e for e in report["errors"])
    assert any("skill ids" in e for e in report["errors"])


def test_validation_catches_missing_columns(small_attempts):
    assert not validate(small_attempts.drop(columns=["correct"]))["passed"]
