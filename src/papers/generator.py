"""Select questions for a paper.

Three modes (each for one class, 9 or 10):
  standard      Blueprint-driven: chosen units, question counts and difficulty mix,
                spread across as many skills as possible.
  board         Follows the official board pairing scheme for that class (MCQs per unit,
                short questions per group of units).
  personalized  Uses a student's mastery profile: most questions target weak skills,
                some target developing skills, and a few re-check strong skills so we
                don't overfit to one bad attempt.

Every selected question stores *why* it was picked (PRD: explainability), and MCQ
options are shuffled per paper so neighbours can't copy letters.
"""
from __future__ import annotations

import random
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from src.common.config import pipeline_cfg
from src.papers.question_bank import class_of_skill, default_class, load_bank, load_curriculum

PERSONALIZED_SPLIT = {"weak": 0.6, "developing": 0.25, "retention": 0.15}


def _new_paper_id() -> str:
    return "P" + datetime.now(UTC).strftime("%y%m%d") + "-" + uuid.uuid4().hex[:6].upper()


def _spread_pick(pool: list[dict], n: int, rng: random.Random, diff_mix: dict | None = None) -> list[dict]:
    """Pick n questions, round-robin over skills so coverage is as wide as possible."""
    by_skill = defaultdict(list)
    for q in pool:
        by_skill[q["skill_ids"][0]].append(q)
    for qs in by_skill.values():
        rng.shuffle(qs)
        if diff_mix:  # prefer difficulties that are under-represented so far
            qs.sort(key=lambda q: -diff_mix.get(q["difficulty"], diff_mix.get(str(q["difficulty"]), 0)))
    skills = list(by_skill)
    rng.shuffle(skills)
    picked = []
    while len(picked) < n and any(by_skill.values()):
        for s in skills:
            if by_skill[s] and len(picked) < n:
                picked.append(by_skill[s].pop(0))
    return picked


def _shuffle_options(q: dict, rng: random.Random) -> dict:
    letters = ["A", "B", "C", "D"]
    order = letters[:]
    rng.shuffle(order)
    shown = {new: q["options"][old] for new, old in zip(letters, order)}
    answer = letters[order.index(q["answer"])]
    return {**q, "display_options": shown, "display_answer": answer, "option_map": dict(zip(letters, order))}


def _finalize(questions: list[dict], rng: random.Random, reasons: dict) -> list[dict]:
    mcqs = [q for q in questions if q["type"] == "mcq"]
    shorts = [q for q in questions if q["type"] == "short"]
    out = []
    for i, q in enumerate(mcqs, 1):
        out.append({**_shuffle_options(q, rng), "number": i, "reason": reasons.get(q["question_id"], "coverage")})
    for i, q in enumerate(shorts, 1):
        out.append({**q, "number": i, "reason": reasons.get(q["question_id"], "coverage")})
    return out


def generate_standard(units: list[str] | None = None, n_mcq: int | None = None, n_short: int | None = None,
                      seed: int | None = None, student_id: str | None = None, exclude: set | None = None,
                      class_level: int | None = None) -> dict:
    class_level = class_level or default_class()
    bp = pipeline_cfg()["papers"]["default_blueprint"]
    n_mcq = bp["n_mcq"] if n_mcq is None else n_mcq
    n_short = bp["n_short"] if n_short is None else n_short
    rng = random.Random(seed)
    bank = [q for q in load_bank(class_level)
            if (not units or q["unit_id"] in units) and q["question_id"] not in (exclude or set())]
    mcq = _spread_pick([q for q in bank if q["type"] == "mcq"], n_mcq, rng, bp.get("difficulty_mix"))
    short = _spread_pick([q for q in bank if q["type"] == "short"], n_short, rng)
    return _paper("standard", student_id, _finalize(mcq + short, rng, {}), {"units": units or "all"}, class_level)


def board_blueprint(class_level: int) -> dict | None:
    return (pipeline_cfg()["papers"].get("board_blueprints") or {}).get(class_level)


def generate_board(class_level: int, seed: int | None = None, student_id: str | None = None,
                   exclude: set | None = None) -> dict:
    """Follow the official pairing scheme: MCQs per unit, short questions per group of units."""
    bp = board_blueprint(class_level)
    if bp is None:
        raise ValueError(f"no board blueprint configured for class {class_level}")
    rng = random.Random(seed)
    bank = [q for q in load_bank(class_level) if q["question_id"] not in (exclude or set())]
    picked, missing = [], []
    for unit, k in bp["mcq_unit_quota"].items():
        got = _spread_pick([q for q in bank if q["type"] == "mcq" and q["unit_id"] == unit], k, rng)
        if len(got) < k:
            missing.append(f"{unit}: {len(got)}/{k} MCQs")
        picked += got
    for group in bp.get("short_unit_groups", []):
        k = bp.get("short_per_group", 2)
        got = _spread_pick([q for q in bank if q["type"] == "short" and q["unit_id"] in group], k, rng)
        if len(got) < k:
            missing.append(f"{'-'.join(group)}: {len(got)}/{k} short")
        picked += got
    reasons = {q["question_id"]: "board_blueprint" for q in picked}
    return _paper("board", student_id, _finalize(picked, rng, reasons),
                  {"blueprint": bp.get("source"), "shortfalls": missing}, class_level)


def _band_skills(profile: dict, cfg_bands: dict) -> dict:
    """profile: skill_id -> {"p_correct": float, "band": str}. Returns band -> [skill ids], weakest first."""
    groups = defaultdict(list)
    for s, v in sorted(profile.items(), key=lambda kv: kv[1]["p_correct"]):
        groups[v["band"]].append(s)
    return groups


def generate_personalized(profile: dict, n_mcq: int | None = None, n_short: int | None = None,
                          seed: int | None = None, student_id: str | None = None, exclude: set | None = None,
                          class_level: int | None = None) -> dict:
    """profile comes from the mastery model: skill_id -> {"p_correct", "band"}.
    The class is taken from the profile's skill ids unless given."""
    if class_level is None:
        found = {class_of_skill(s) for s in profile}
        class_level = found.pop() if len(found) == 1 else default_class()
    profile = {s: v for s, v in profile.items() if class_of_skill(s) == class_level}
    bp = pipeline_cfg()["papers"]["default_blueprint"]
    n_mcq = bp["n_mcq"] if n_mcq is None else n_mcq
    n_short = bp["n_short"] if n_short is None else n_short
    rng = random.Random(seed)
    bank = [q for q in load_bank(class_level) if q["question_id"] not in (exclude or set())]
    groups = _band_skills(profile, {})
    weak, developing, strong = groups.get("weak", []), groups.get("developing", []), groups.get("strong", [])
    unknown = groups.get("insufficient_evidence", [])

    def pool(skills, qtype):
        s = set(skills)
        return [q for q in bank if q["type"] == qtype and q["skill_ids"][0] in s]

    picked, reasons = [], {}
    for qtype, n in (("mcq", n_mcq), ("short", n_short)):
        quota = {k: round(v * n) for k, v in PERSONALIZED_SPLIT.items()}
        quota["weak"] = n - quota["developing"] - quota["retention"]
        chosen: list[dict] = []
        for band, skills, reason in (("weak", weak, "skill_gap"), ("developing", developing, "practice"),
                                     ("retention", strong, "retention_check")):
            got = _spread_pick([q for q in pool(skills, qtype) if q not in chosen], quota[band], rng)
            for q in got:
                reasons[q["question_id"]] = reason
            chosen += got
        # gather evidence on skills we know little about: first the skills already started (one more answer
        # can give them a level), then skills the student has never been asked about
        started = [s for s in unknown if profile[s].get("attempts", 0) > 0]
        fresh = [s for s in unknown if profile[s].get("attempts", 0) == 0]
        for group in (started, fresh):
            if len(chosen) < n:
                got = _spread_pick([q for q in pool(group, qtype) if q not in chosen], n - len(chosen), rng)
                for q in got:
                    reasons[q["question_id"]] = "diagnostic"
                chosen += got
        if len(chosen) < n:  # still short: fill for coverage
            rest = [q for q in bank if q["type"] == qtype and q not in chosen]
            chosen += _spread_pick(rest, n - len(chosen), rng)
        picked += chosen
    return _paper("personalized", student_id, _finalize(picked, rng, reasons),
                  {"weak_skills": weak, "developing_skills": developing}, class_level)


def _paper(mode: str, student_id: str | None, questions: list[dict], meta: dict, class_level: int) -> dict:
    cur = load_curriculum(class_level)
    for q in questions:
        q["skill_names"] = [cur.name_of(s) for s in q["skill_ids"]]
    return {
        "paper_id": _new_paper_id(),
        "student_id": student_id,
        "mode": mode,
        "class": class_level,
        "curriculum_version": cur.version,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "meta": meta,
        "questions": questions,
        "answer_key": {f"Q{q['number']}": q["display_answer"] for q in questions if q["type"] == "mcq"},
    }
