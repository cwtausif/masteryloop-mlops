"""Load and validate the curriculum maps and question banks (one per class)."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass

from src.common.config import ROOT, pipeline_cfg

VALID_STATUSES = {"draft", "approved", "needs_review", "out_of_syllabus"}
REQUIRED = ["question_id", "curriculum_version", "unit_id", "skill_ids", "type", "stem",
            "answer", "difficulty", "marks", "status"]


@dataclass
class Curriculum:
    version: str
    skills: dict  # skill_id -> row (each row carries its own curriculum_version and class)

    def unit_of(self, skill_id: str) -> str:
        return self.skills[skill_id]["unit_id"]

    def name_of(self, skill_id: str) -> str:
        return self.skills[skill_id]["skill_name"]


def classes() -> list[int]:
    return sorted(int(c) for c in pipeline_cfg()["classes"])


def default_class() -> int:
    return int(pipeline_cfg().get("default_class", classes()[0]))


def class_of_skill(skill_id: str) -> int:
    """Skill ids look like C9-U01-S01 or C10-U03-S02."""
    return int(skill_id.split("-")[0][1:])


def _class_cfg(class_level: int) -> dict:
    cfg = pipeline_cfg()["classes"]
    if class_level not in cfg:
        raise ValueError(f"unknown class {class_level}; configured classes are {classes()}")
    return cfg[class_level]


def load_curriculum(class_level: int | None = None) -> Curriculum:
    """One class, or all configured classes combined when class_level is None."""
    levels = [class_level] if class_level is not None else classes()
    skills, versions = {}, []
    for lv in levels:
        c = _class_cfg(lv)
        with open(ROOT / c["curriculum_path"], encoding="utf-8") as f:
            skills.update({r["skill_id"]: r for r in csv.DictReader(f)})
        versions.append(c["curriculum_version"])
    return Curriculum(version="+".join(versions), skills=skills)


def validate_bank(bank: list[dict], curriculum: Curriculum) -> list[str]:
    """Return a list of human-readable problems. Empty list means the bank is valid."""
    errors, seen = [], set()
    for q in bank:
        qid = q.get("question_id", "<missing id>")
        for k in REQUIRED:
            if k not in q:
                errors.append(f"{qid}: missing field '{k}'")
        if qid in seen:
            errors.append(f"{qid}: duplicate question_id")
        seen.add(qid)
        if q.get("status") not in VALID_STATUSES:
            errors.append(f"{qid}: invalid status {q.get('status')}")
        if q.get("status") == "out_of_syllabus":
            continue
        if not q.get("skill_ids"):
            errors.append(f"{qid}: no skill tags")
        for s in q.get("skill_ids", []):
            if s not in curriculum.skills:
                errors.append(f"{qid}: unknown skill {s}")
            elif q.get("curriculum_version") != curriculum.skills[s]["curriculum_version"]:
                errors.append(f"{qid}: curriculum_version mismatch for skill {s}")
        if q.get("type") == "mcq":
            opts = q.get("options") or {}
            if sorted(opts) != ["A", "B", "C", "D"]:
                errors.append(f"{qid}: MCQ needs options A-D")
            if q.get("status") != "needs_review" and q.get("answer") not in opts:
                errors.append(f"{qid}: answer not one of the options")
        if q.get("difficulty") not in (1, 2, 3):
            errors.append(f"{qid}: difficulty must be 1, 2 or 3")
    return errors


def load_bank(class_level: int | None = None, usable_only: bool = True) -> list[dict]:
    """Questions for one class, or every class when class_level is None."""
    levels = [class_level] if class_level is not None else classes()
    bank = []
    for lv in levels:
        with open(ROOT / _class_cfg(lv)["question_bank_path"], encoding="utf-8") as f:
            bank += json.load(f)
    if usable_only:
        allowed = set(pipeline_cfg()["question_bank"]["allowed_statuses"])
        bank = [q for q in bank if q["status"] in allowed]
    return bank
