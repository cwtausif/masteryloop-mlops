"""Load and validate the curriculum map and question bank."""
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
    skills: dict  # skill_id -> row

    def unit_of(self, skill_id: str) -> str:
        return self.skills[skill_id]["unit_id"]

    def name_of(self, skill_id: str) -> str:
        return self.skills[skill_id]["skill_name"]


def load_curriculum(path: str | None = None) -> Curriculum:
    cfg = pipeline_cfg()["curriculum"]
    with open(ROOT / (path or cfg["path"]), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return Curriculum(version=cfg["version"], skills={r["skill_id"]: r for r in rows})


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
        if q.get("curriculum_version") != curriculum.version:
            errors.append(f"{qid}: curriculum_version mismatch")
        if not q.get("skill_ids"):
            errors.append(f"{qid}: no skill tags")
        for s in q.get("skill_ids", []):
            if s not in curriculum.skills:
                errors.append(f"{qid}: unknown skill {s}")
        if q.get("type") == "mcq":
            opts = q.get("options") or {}
            if sorted(opts) != ["A", "B", "C", "D"]:
                errors.append(f"{qid}: MCQ needs options A-D")
            if q.get("status") != "needs_review" and q.get("answer") not in opts:
                errors.append(f"{qid}: answer not one of the options")
        if q.get("difficulty") not in (1, 2, 3):
            errors.append(f"{qid}: difficulty must be 1, 2 or 3")
    return errors


def load_bank(path: str | None = None, usable_only: bool = True) -> list[dict]:
    cfg = pipeline_cfg()["question_bank"]
    with open(ROOT / (path or cfg["path"]), encoding="utf-8") as f:
        bank = json.load(f)
    if usable_only:
        allowed = set(cfg["allowed_statuses"])
        bank = [q for q in bank if q["status"] in allowed]
    return bank
