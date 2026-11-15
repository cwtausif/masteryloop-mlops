"""Train and evaluate the bubble mark detector (model #1 of MasteryLoop).

  python -m src.grading.train_marks --make-data   # synthesize crops (DVC stage: mark_data)
  python -m src.grading.train_marks               # train, compare, gate, register (DVC stage: train_marks)

Models compared in MLflow:
  ink_threshold   single learned threshold on ink ratio (baseline)
  logreg          logistic regression on the 16x16 ink patch + ratios
  mlp             small neural network on the same features
The best one by question-level accuracy is registered if it clears the quality gate.
"""
from __future__ import annotations

import argparse
import json
import random
import time

import joblib
import mlflow
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.common.config import ROOT, model_cfg, path, pipeline_cfg, tracking_uri
from src.grading.omr import MarkDetector, _template, align, bubble_crops, decide, features, ink_map
from src.grading.synth import fill_sheet, photograph, render_sheet_bgr
from src.papers.generator import generate_standard
from src.papers.render import render_paper

DATA = "data/processed/mark_crops.npz"


def make_data(n_train: int = 160, n_test: int = 60, seed: int = 0) -> None:
    dpi = pipeline_cfg()["grading"]["render_dpi"]
    s = dpi / 72
    tmp = ROOT / "artifacts" / "synthetic_sheets"
    papers = []
    for k in range(3):  # a few different papers so QR/header content varies
        p = generate_standard(seed=seed + k, student_id=f"SYN-{k:03d}")
        info = render_paper(p, tmp)
        papers.append((p, info["paper_pdf"], render_sheet_bgr(info["paper_pdf"], dpi)))
    out = {}
    for split, n, base in (("train", n_train, 1000), ("test", n_test, 9000)):
        X, y, sheet_id, q_id = [], [], [], []
        for i in range(n):
            rng = random.Random(seed + base + i)
            paper, pdf, sheet = papers[i % len(papers)]
            img, truth = fill_sheet(sheet, paper["layout"]["pages"][0], s, rng)
            photo = photograph(img, rng, strength=rng.uniform(0.5, 1.4))
            ink = ink_map(align(photo, paper["layout"], 0, s), _template(pdf, 0, dpi))
            for q, opts in bubble_crops(ink, paper["layout"]["pages"][0], s).items():
                for L, patch in opts.items():
                    X.append(features(patch))
                    y.append(int(L in truth[q]))
                    sheet_id.append(i)
                    q_id.append(int(q[1:]))
        out[f"X_{split}"], out[f"y_{split}"] = np.stack(X), np.array(y)
        out[f"sheet_{split}"], out[f"q_{split}"] = np.array(sheet_id), np.array(q_id)
        print(f"{split}: {n} sheets, {len(y)} bubbles, {int(np.sum(y))} marked")
    np.savez_compressed(path(DATA), **out)


def _question_accuracy(scores: np.ndarray, y: np.ndarray, sheet: np.ndarray, q: np.ndarray) -> dict:
    """Accuracy at the level that matters: did we read each question correctly?"""
    correct = total = flagged = 0
    for key in sorted(set(zip(sheet.tolist(), q.tolist()))):
        m = (sheet == key[0]) & (q == key[1])
        sc = dict(zip("ABCD", scores[m]))
        truth = {L for L, t in zip("ABCD", y[m]) if t}
        sel, status = decide(sc)
        if len(truth) > 1:
            ok = status == "multiple_marks"
        elif status == "multiple_marks":
            ok = False
            flagged += 1
        else:
            ok = ({sel} if sel else set()) == truth
        correct += ok
        total += 1
    return {"question_accuracy": correct / total, "false_flags": flagged}


def train() -> None:
    cfg, mcfg = pipeline_cfg(), model_cfg()["mark_detector"]
    d = np.load(path(DATA))
    Xtr, ytr, Xte, yte = d["X_train"], d["y_train"], d["X_test"], d["y_test"]
    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(cfg["tracking"]["mark_experiment_name"])

    # baseline: pick the ink-ratio threshold that maximizes training accuracy
    ratio_tr = Xtr[:, -3]
    grid = np.linspace(0.002, 0.06, 117)
    thr = float(grid[np.argmax([np.mean((ratio_tr >= t) == ytr) for t in grid])])
    candidates = {
        "ink_threshold": MarkDetector(None, ink_threshold=thr),
        "logreg": make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000)),
        "mlp": make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(64, 32), max_iter=400,
                                                            early_stopping=True, random_state=0)),
    }
    results = {}
    for name, model in candidates.items():
        with mlflow.start_run(run_name=name):
            t0 = time.time()
            if name == "ink_threshold":
                det = model
                mlflow.log_param("ink_threshold", thr)
            else:
                model.fit(Xtr, ytr)
                det = MarkDetector(model)
            sc = np.clip(Xte[:, -3] / (2 * thr), 0, 1) if name == "ink_threshold" else model.predict_proba(Xte)[:, 1]
            bubble_acc = float(np.mean((sc >= 0.5) == yte))
            qm = _question_accuracy(sc, yte, d["sheet_test"], d["q_test"])
            metrics = {"bubble_accuracy": bubble_acc, **qm, "train_seconds": time.time() - t0}
            mlflow.log_params({"model": name, "n_train_bubbles": len(ytr), "n_test_bubbles": len(yte)})
            mlflow.log_metrics(metrics)
            results[name] = (det, metrics)
            print(f"{name:14s} bubble_acc={bubble_acc:.4f} question_acc={qm['question_accuracy']:.4f} false_flags={qm['false_flags']}")

    best = max(results, key=lambda k: results[k][1]["question_accuracy"])
    det, metrics = results[best]
    passed = metrics["question_accuracy"] >= mcfg["min_accuracy"]
    report = {"selected": best, "passed_gate": passed, "min_accuracy": mcfg["min_accuracy"],
              "ink_threshold": thr, "results": {k: v[1] for k, v in results.items()}}
    with open(path("reports/mark_detector_evaluation.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=2)
    if not passed:
        raise SystemExit(f"Quality gate failed: {best} question accuracy {metrics['question_accuracy']:.4f} "
                         f"< {mcfg['min_accuracy']}. Model NOT promoted.")
    joblib.dump({"model": det.model, "ink_threshold": thr, "name": best, "metrics": metrics},
                path(cfg["grading"]["mark_model_path"]))
    print(f"Promoted {best} to {cfg['grading']['mark_model_path']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--make-data", action="store_true")
    ap.add_argument("--n-train", type=int, default=160)
    ap.add_argument("--n-test", type=int, default=60)
    a = ap.parse_args()
    if a.make_data:
        make_data(a.n_train, a.n_test)
    else:
        train()
