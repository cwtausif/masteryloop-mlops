"""Paper generator tests: blueprint, answer key correctness, personalization."""
from src.papers.generator import generate_personalized, generate_standard
from src.papers.question_bank import load_bank


def test_standard_paper_follows_blueprint():
    p = generate_standard(seed=1)
    mcq = [q for q in p["questions"] if q["type"] == "mcq"]
    assert len(mcq) == 15
    assert len({q["question_id"] for q in p["questions"]}) == len(p["questions"])
    assert len(p["answer_key"]) == 15


def test_shuffled_options_keep_the_right_answer():
    bank = {q["question_id"]: q for q in load_bank()}
    p = generate_standard(seed=2)
    for q in p["questions"]:
        if q["type"] != "mcq":
            continue
        original = bank[q["question_id"]]
        assert q["display_options"][q["display_answer"]] == original["options"][original["answer"]]


def test_unit_filter():
    p = generate_standard(units=["U05"], n_mcq=5, n_short=0, seed=3)
    assert p["questions"] and all(q["unit_id"] == "U05" for q in p["questions"])


def test_personalized_paper_targets_weak_skills():
    bank = load_bank()
    skills = sorted({q["skill_ids"][0] for q in bank})
    weak = skills[:3]
    profile = {s: {"p_correct": 0.2 if s in weak else 0.9, "band": "weak" if s in weak else "strong"} for s in skills}
    p = generate_personalized(profile, n_mcq=10, n_short=0, seed=4, student_id="S1")
    gap = [q for q in p["questions"] if q["reason"] == "skill_gap"]
    assert gap and all(q["skill_ids"][0] in weak for q in gap)
    assert any(q["reason"] == "retention_check" for q in p["questions"])
