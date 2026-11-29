"""Paper generator tests: blueprint, answer key correctness, personalization."""
from collections import Counter

from src.common.config import pipeline_cfg
from src.papers.generator import generate_board, generate_personalized, generate_standard
from src.papers.question_bank import load_bank, load_curriculum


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
    bank = load_bank(9)
    skills = sorted({q["skill_ids"][0] for q in bank})
    weak = skills[:3]
    profile = {s: {"p_correct": 0.2 if s in weak else 0.9, "band": "weak" if s in weak else "strong"} for s in skills}
    p = generate_personalized(profile, n_mcq=10, n_short=0, seed=4, student_id="S1")
    gap = [q for q in p["questions"] if q["reason"] == "skill_gap"]
    assert gap and all(q["skill_ids"][0] in weak for q in gap)
    assert any(q["reason"] == "retention_check" for q in p["questions"])


def test_class10_standard_paper_uses_only_class10_questions():
    p = generate_standard(seed=5, class_level=10)
    assert p["class"] == 10
    assert p["curriculum_version"] == load_curriculum(10).version
    assert all(q["skill_ids"][0].startswith("C10-") for q in p["questions"])


def test_class10_board_paper_follows_pairing_scheme():
    bp = pipeline_cfg()["papers"]["board_blueprints"][10]
    p = generate_board(10, seed=6)
    assert p["meta"]["shortfalls"] == []
    mcq_units = Counter(q["unit_id"] for q in p["questions"] if q["type"] == "mcq")
    assert dict(mcq_units) == bp["mcq_unit_quota"]
    assert sum(mcq_units.values()) == 15
    shorts = [q for q in p["questions"] if q["type"] == "short"]
    for group in bp["short_unit_groups"]:
        assert sum(q["unit_id"] in group for q in shorts) == bp["short_per_group"]


def test_personalized_infers_class_from_profile():
    skills = sorted({q["skill_ids"][0] for q in load_bank(10)})
    profile = {s: {"p_correct": 0.2, "band": "weak"} for s in skills}
    p = generate_personalized(profile, n_mcq=8, n_short=0, seed=7)
    assert p["class"] == 10 and all(q["skill_ids"][0].startswith("C10-") for q in p["questions"])


def test_personalized_revisits_started_skills_first():
    """Skills with one answer get another question before brand-new skills, so they reach a level sooner."""
    from src.papers.generator import generate_personalized
    from src.papers.question_bank import load_bank

    skills = sorted({q["skill_ids"][0] for q in load_bank(9) if q["type"] == "mcq"})
    started = set(skills[:5])
    profile = {s: {"p_correct": 0.5, "band": "insufficient_evidence", "attempts": 1 if s in started else 0} for s in skills}
    paper = generate_personalized(profile, n_mcq=5, n_short=0, seed=1, class_level=9)
    assert {q["skill_ids"][0] for q in paper["questions"]} == started
