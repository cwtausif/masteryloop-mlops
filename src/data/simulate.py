"""Simulate student attempts on the real Class 9 question bank.

Why: there is no real Class 9 attempt data yet. The simulator lets the whole pipeline
run end to end today, and it lets us create *controlled drift* (a weaker cohort,
harder questions) to test monitoring and retraining. Once ASSISTments or pilot-school
data is available, set `data.source` in configs/pipeline_config.yaml and nothing else
changes.

Generative model (hidden from the learners):
  * each student has an ability theta ~ N(0, 1)
  * each skill has true BKT parameters (initial knowledge, learn rate, guess, slip)
  * theta shifts initial knowledge and learning speed
  * harder questions increase the chance of a slip
Each student belongs to one class (9 or 10, alternating) and sits "papers" of 10-15
questions drawn from 1-3 units of that class, days apart.

  python -m src.data.simulate                      # default cohort -> data/raw/attempts_simulated.csv
  python -m src.data.simulate --cohort-shift -0.8 --out data/raw/cohort_weak.csv   # drifted cohort
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from src.common.config import path, pipeline_cfg
from src.papers.question_bank import load_bank

# IDs are text even when they look like numbers (roll numbers "1", "2"...), so pandas must not read them as ints.
ID_DTYPES = {"student_id": str, "school_id": str, "paper_id": str, "question_id": str, "skill_id": str, "unit_id": str}

COLUMNS = ["student_id", "school_id", "paper_id", "question_id", "skill_id", "unit_id", "difficulty",
           "timestamp", "correct"]


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def simulate(n_students: int = 600, attempts: tuple[int, int] = (30, 90), seed: int = 42,
             cohort_shift: float = 0.0, id_prefix: str = "S", start: str = "2026-09-01") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    bank = [q for q in load_bank(usable_only=False) if q["skill_ids"] and q["status"] != "out_of_syllabus"]
    skills = sorted({q["skill_ids"][0] for q in bank})
    by_unit: dict[int, dict[str, list[dict]]] = {}  # class -> unit -> questions
    for q in bank:
        by_unit.setdefault(int(q["class"]), {}).setdefault(q["unit_id"], []).append(q)
    levels = sorted(by_unit)

    # true per-skill parameters (fixed per skill so the dataset has learnable structure)
    srng = np.random.default_rng(7)  # same skill parameters for every cohort
    true = {s: {"init": srng.uniform(-1.2, 0.6), "learn": srng.uniform(0.06, 0.25),
                "guess": srng.uniform(0.12, 0.27), "slip": srng.uniform(0.04, 0.14)} for s in skills}

    rows = []
    t0 = datetime.fromisoformat(start)
    for i in range(n_students):
        sid = f"{id_prefix}{i:04d}"
        level = levels[i % len(levels)]  # students alternate between classes
        units = sorted(by_unit[level])
        school = f"SCH{int(rng.integers(0, 12)):02d}"
        theta = rng.normal(cohort_shift, 1.0)
        known = {s: rng.random() < _sigmoid(true[s]["init"] + 0.9 * theta) for s in skills}
        n_target = int(rng.integers(attempts[0], attempts[1] + 1))
        t = t0 + timedelta(days=int(rng.integers(0, 20)))
        done, p_no = 0, 0
        while done < n_target:
            p_no += 1
            paper_units = rng.choice(units, size=min(len(units), int(rng.integers(1, 4))), replace=False)
            pool = [q for u in paper_units for q in by_unit[level][u]]
            k = min(len(pool), int(rng.integers(10, 16)), n_target - done)
            for j in rng.choice(len(pool), size=k, replace=False):
                q = pool[j]
                s = q["skill_ids"][0]
                p = true[s]
                slip = min(0.45, p["slip"] * (1 + 0.6 * (q["difficulty"] - 1)))
                guess = p["guess"] if q["type"] == "mcq" else p["guess"] * 0.3
                p_correct = (1 - slip) if known[s] else guess
                correct = int(rng.random() < p_correct)
                rows.append((sid, school, f"{sid}-P{p_no:02d}", q["question_id"], s, q["unit_id"], q["difficulty"],
                             t + timedelta(minutes=int(done % 15) * 2), correct))
                # learning happens after practice (faster for stronger students)
                if not known[s] and rng.random() < min(0.6, p["learn"] * (1 + 0.4 * theta)):
                    known[s] = True
                done += 1
            t += timedelta(days=int(rng.integers(2, 10)))
    return pd.DataFrame(rows, columns=COLUMNS).sort_values(["student_id", "timestamp"]).reset_index(drop=True)


def load_assistments(csv_path: str) -> pd.DataFrame:
    """Map ASSISTments 2009-10 Skill Builder columns onto our schema."""
    df = pd.read_csv(csv_path, encoding="latin-1", low_memory=False)
    df = df.dropna(subset=["skill_id"]).drop_duplicates("order_id")
    out = pd.DataFrame({
        "student_id": "A" + df["user_id"].astype(str),
        "school_id": "AS" + df.get("school_id", pd.Series(0, index=df.index)).astype(str),
        "paper_id": "A" + df["assignment_id"].astype(str),
        "question_id": "A" + df["problem_id"].astype(str),
        "skill_id": "A" + df["skill_id"].astype(int).astype(str),
        "unit_id": "A" + df["skill_id"].astype(int).astype(str),
        "difficulty": 2,
        "timestamp": pd.Timestamp("2009-09-01") + pd.to_timedelta(df["order_id"].rank(method="first"), unit="min"),
        "correct": df["correct"].astype(int),
    })
    return out.sort_values(["student_id", "timestamp"]).reset_index(drop=True)


def main() -> None:
    cfg = pipeline_cfg()["data"]
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort-shift", type=float, default=0.0)
    ap.add_argument("--n-students", type=int, default=cfg["simulation"]["n_students"])
    ap.add_argument("--seed", type=int, default=cfg["simulation"]["seed"])
    ap.add_argument("--prefix", default="S")
    ap.add_argument("--out", default=cfg["simulated_path"])
    a = ap.parse_args()
    df = simulate(a.n_students, tuple(cfg["simulation"]["attempts_per_student"]), a.seed, a.cohort_shift, a.prefix)
    df.to_csv(path(a.out), index=False, lineterminator="\n")
    print(f"{len(df)} attempts, {df.student_id.nunique()} students, {df.skill_id.nunique()} skills, "
          f"accuracy {df.correct.mean():.3f} -> {a.out}")


if __name__ == "__main__":
    main()
