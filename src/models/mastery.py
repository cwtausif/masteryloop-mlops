"""Mastery models (model #2 of MasteryLoop).

Task: given a student's earlier attempts, predict P(correct) on the next question for a
skill. All four models share one interface so training, evaluation, the API and the
paper generator never care which one is in production:

  fit(df)                     df = feature table from src.features.build (time-ordered)
  predict(df)                 P(correct) for every row, using only earlier rows
  predict_next(history, skills, difficulty)   {skill: P(correct on the next question)}

  FrequencyBaseline  smoothed per-skill correct rate (what every model must beat)
  BKT                Bayesian Knowledge Tracing, per-skill parameters fit by grid search
  PFA                Performance Factors Analysis (logistic regression on skill x successes/failures)
  XGBMastery         gradient boosting on the causal features + per-skill rate
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import LogisticRegression

from src.features.build import FEATURES, StudentState


def _sorted(df: pd.DataFrame) -> pd.DataFrame:
    keys = [c for c in ("student_id", "timestamp") if c in df.columns]
    return df.sort_values(keys, kind="stable") if keys else df


class MasteryModel:
    name = "base"

    def fit(self, df: pd.DataFrame) -> MasteryModel:
        raise NotImplementedError

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        raise NotImplementedError

    def predict_next(self, history: pd.DataFrame, skills: list[str], difficulty: int = 2,
                     units: dict | None = None) -> dict[str, float]:
        """Default: build next-attempt features from the history, then predict."""
        state = StudentState()
        ts = pd.Timestamp.now(tz=None)
        for r in _sorted(history).itertuples(index=False):
            state.update(r.skill_id, r.unit_id, r.timestamp, int(r.correct))
            ts = max(ts, r.timestamp) if hasattr(r, "timestamp") else ts
        rows = [dict(zip(FEATURES, state.features(s, (units or {}).get(s, ""), difficulty, ts)), skill_id=s)
                for s in skills]
        frame = pd.DataFrame(rows)
        return dict(zip(skills, self._predict_rows(frame)))

    def _predict_rows(self, frame: pd.DataFrame) -> np.ndarray:
        return self.predict(frame)


class FrequencyBaseline(MasteryModel):
    name = "baseline"

    def fit(self, df):
        self.global_rate = float(df["correct"].mean())
        g = df.groupby("skill_id")["correct"].agg(["sum", "count"])
        self.rates = ((g["sum"] + 2 * self.global_rate) / (g["count"] + 2)).to_dict()
        return self

    def predict(self, df):
        return df["skill_id"].map(self.rates).fillna(self.global_rate).to_numpy()


class BKT(MasteryModel):
    name = "bkt"

    def __init__(self, max_guess: float = 0.3, max_slip: float = 0.3):
        self.grid = np.array(list(itertools.product(
            np.linspace(0.05, 0.9, 10), np.linspace(0.02, 0.4, 8),
            np.linspace(0.05, max_guess, 6), np.linspace(0.03, max_slip, 6))))
        self.params: dict[str, tuple] = {}
        self.default = (0.4, 0.1, 0.2, 0.1)

    @staticmethod
    def _sequences(df):
        return [g["correct"].to_numpy() for _, g in _sorted(df).groupby("student_id", sort=False)]

    def _fit_skill(self, seqs):
        T = max(len(s) for s in seqs)
        Y = np.full((len(seqs), T), -1, dtype=np.int8)
        for i, s in enumerate(seqs):
            Y[i, :len(s)] = s
        L0, lr, g, sl = (self.grid[:, k][:, None] for k in range(4))
        pL = np.repeat(L0, len(seqs), axis=1)  # (combos, students)
        ll = np.zeros(len(self.grid))
        for t in range(T):
            y = Y[:, t]
            m = y >= 0
            if not m.any():
                break
            pc = pL * (1 - sl) + (1 - pL) * g
            obs = np.where(y[None, :] == 1, pc, 1 - pc)
            ll += np.log(np.clip(obs, 1e-9, 1))[:, m].sum(axis=1)
            post = np.where(y[None, :] == 1, pL * (1 - sl) / np.clip(pc, 1e-9, 1),
                            pL * sl / np.clip(1 - pc, 1e-9, 1))
            nxt = post + (1 - post) * lr
            pL = np.where(m[None, :], nxt, pL)
        return tuple(self.grid[int(np.argmax(ll))])

    def fit(self, df):
        for skill, g in df.groupby("skill_id"):
            self.params[skill] = self._fit_skill(self._sequences(g))
        self.default = tuple(np.median(np.array(list(self.params.values())), axis=0)) if self.params else self.default
        return self

    def _trace(self, ys, skill):
        L, lr, g, sl = self.params.get(skill, self.default)
        out = []
        for y in ys:
            pc = L * (1 - sl) + (1 - L) * g
            out.append(pc)
            post = L * (1 - sl) / pc if y == 1 else L * sl / (1 - pc)
            L = post + (1 - post) * lr
        return out, L

    def predict(self, df):
        d = _sorted(df)
        pred = pd.Series(0.0, index=d.index)
        for (_, skill), g in d.groupby(["student_id", "skill_id"], sort=False):
            pred.loc[g.index] = self._trace(g["correct"].to_numpy(), skill)[0]
        return pred.reindex(df.index).to_numpy()

    def predict_next(self, history, skills, difficulty=2, units=None):
        out = {}
        h = _sorted(history)
        for s in skills:
            _, L = self._trace(h.loc[h["skill_id"] == s, "correct"].to_numpy(), s)
            _, _, g, sl = self.params.get(s, self.default)
            out[s] = float(L * (1 - sl) + (1 - L) * g)
        return out

    def mastery(self, history, skills):
        """P(skill is learned), the classic BKT output, for the profile."""
        h = _sorted(history)
        return {s: float(self._trace(h.loc[h["skill_id"] == s, "correct"].to_numpy(), s)[1]) for s in skills}


class PFA(MasteryModel):
    name = "pfa"

    def __init__(self, C: float = 1.0):
        self.C = C

    def _X(self, df):
        idx = df["skill_id"].map(self.skill_index).fillna(-1).astype(int).to_numpy()
        known = idx >= 0
        rows = np.arange(len(df))[known]
        k = len(self.skill_index)
        cols_list, vals_list, rows_list = [], [], []
        # skill intercept, then log(1 + successes) and log(1 + failures) per skill
        blocks = ((0, np.ones(len(df))),
                  (k, np.log1p(df["skill_correct"].to_numpy(dtype=float))),
                  (2 * k, np.log1p(df["skill_wrong"].to_numpy(dtype=float))))
        for offset, values in blocks:
            rows_list.append(rows)
            cols_list.append(idx[known] + offset)
            vals_list.append(values[known])
        X = sparse.csr_matrix((np.concatenate(vals_list), (np.concatenate(rows_list), np.concatenate(cols_list))),
                              shape=(len(df), 3 * k))
        extra = sparse.csr_matrix(np.column_stack([df["difficulty"].to_numpy(dtype=float),
                                                   np.log1p(df["skill_correct"].to_numpy()),
                                                   np.log1p(df["skill_wrong"].to_numpy())]))
        return sparse.hstack([X, extra]).tocsr()

    def fit(self, df):
        self.skill_index = {s: i for i, s in enumerate(sorted(df["skill_id"].unique()))}
        self.model = LogisticRegression(C=self.C, max_iter=3000).fit(self._X(df), df["correct"])
        return self

    def predict(self, df):
        return self.model.predict_proba(self._X(df))[:, 1]


class XGBMastery(MasteryModel):
    name = "xgboost"

    def __init__(self, **params):
        self.params = params

    def _X(self, df):
        rate = df["skill_id"].map(self.skill_rate).fillna(self.global_rate)
        return np.column_stack([df[FEATURES].to_numpy(dtype=float), rate.to_numpy()])

    def fit(self, df):
        from xgboost import XGBClassifier

        self.global_rate = float(df["correct"].mean())
        g = df.groupby("skill_id")["correct"].agg(["sum", "count"])
        self.skill_rate = ((g["sum"] + 2 * self.global_rate) / (g["count"] + 2)).to_dict()
        self.model = XGBClassifier(eval_metric="logloss", n_jobs=2, **self.params).fit(self._X(df), df["correct"])
        return self

    def predict(self, df):
        return self.model.predict_proba(self._X(df))[:, 1]


def build(name: str, params: dict | None = None) -> MasteryModel:
    params = params or {}
    return {"baseline": FrequencyBaseline, "bkt": BKT, "pfa": PFA, "xgboost": XGBMastery}[name](**params)


def band(p: float, attempts: int, cfg: dict) -> str:
    if attempts < cfg["min_attempts_for_evidence"]:
        return "insufficient_evidence"
    if p < cfg["weak"]:
        return "weak"
    if p >= cfg["strong"]:
        return "strong"
    return "developing"


def mastery_profile(model: MasteryModel, history: pd.DataFrame, skills: list[str], cfg: dict,
                    skill_names: dict | None = None, units: dict | None = None) -> dict:
    """Per-skill profile used by the API and the personalized paper generator."""
    p = model.predict_next(history, skills, units=units) if skills else {}
    counts = history.groupby("skill_id")["correct"].agg(["size", "sum"]) if len(history) else None
    out = {}
    for s in skills:
        n = int(counts.loc[s, "size"]) if counts is not None and s in counts.index else 0
        c = int(counts.loc[s, "sum"]) if n else 0
        pc = float(p[s])
        out[s] = {"p_correct": round(pc, 4), "band": band(pc, n, cfg), "attempts": n, "correct": c,
                  **({"skill_name": skill_names[s]} if skill_names and s in skill_names else {})}
    return out
