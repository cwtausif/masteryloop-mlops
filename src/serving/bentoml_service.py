"""BentoML serving path for the mastery model (the Flask API in app.py is the main service).

    bentoml serve src.serving.bentoml_service:MasteryService      # http://localhost:3000
    bentoml build && bentoml containerize masteryloop_mastery:latest

Endpoints: POST /predict, POST /model_info, plus BentoML's built-in /healthz, /livez and /readyz.
Requests are validated by pydantic (types, 0/1 answers, difficulty 1-3); unknown skills return 400.
"""
from __future__ import annotations

from typing import Annotated

import bentoml
import pandas as pd
from pydantic import BaseModel, Field

from src.models.mastery import MasteryModel
from src.papers.question_bank import load_curriculum
from src.serving.model_loader import load_production_model


class Attempt(BaseModel):
    skill_id: str
    correct: Annotated[int, Field(ge=0, le=1)]
    timestamp: str | None = None


@bentoml.service(name="masteryloop_mastery", resources={"cpu": "1"}, traffic={"timeout": 30},
                 labels={"project": "masteryloop", "model": "mastery"})
class MasteryService:
    def __init__(self) -> None:
        self.bundle, self.source = load_production_model()
        self.model: MasteryModel = self.bundle["model"]
        cur = load_curriculum()
        self.known = set(cur.skills)
        self.units = {s: cur.unit_of(s) for s in cur.skills}

    @bentoml.api
    def predict(self, skills: list[str], history: list[Attempt] | None = None,
                difficulty: Annotated[int, Field(ge=1, le=3)] = 2) -> dict:
        unknown = [s for s in skills if s not in self.known]
        if unknown or not skills:
            raise bentoml.exceptions.InvalidArgument(f"unknown or missing skill ids: {unknown[:5]}")
        rows = [a.model_dump() for a in history or []]
        hist = pd.DataFrame(rows, columns=["skill_id", "correct", "timestamp"])
        hist["timestamp"] = pd.to_datetime(hist["timestamp"].fillna(pd.Timestamp.now().isoformat()), utc=True)
        hist["timestamp"] = hist["timestamp"].dt.tz_localize(None)
        hist["unit_id"] = hist["skill_id"].map(self.units)
        p = self.model.predict_next(hist, skills, difficulty=difficulty, units=self.units)
        return {"predictions": {s: round(float(v), 4) for s, v in p.items()},
                "model": self.bundle.get("name"), "model_source": self.source}

    @bentoml.api
    def model_info(self) -> dict:
        return {k: self.bundle.get(k) for k in ("name", "version", "trained_at", "data_version", "git_commit",
                                                "curriculum_version")} | {"source": self.source,
                                                                          "metrics": self.bundle.get("metrics")}
