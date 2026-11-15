"""MasteryLoop prediction API (Flask).

  GET  /health                       liveness + whether both models are loaded
  GET  /model-info                   versions, metrics, data version and git commit of both models
  POST /predict                      P(correct on next question) per skill from a given history
  GET  /students/<id>/profile        mastery profile from stored attempts (?class=9|10, else inferred)
  GET  /students/<id>/features       latest features from the Feast online store (?class=, ?skills=a,b)
  POST /papers                       generate + render a standard, board or personalized paper (class 9 or 10)
  GET  /papers/<id>/<paper|answer_key>.pdf
  POST /grade                        upload a photo of the answer sheet -> marks + stored evidence
  GET  /metrics                      Prometheus metrics

The loop: /papers -> student writes -> /grade stores evidence -> /profile -> /papers (personalized).

Run locally:  python -m src.serving.app      (or gunicorn "src.serving.app:create_app()")
Optional auth: set MASTERYLOOP_API_KEY and send it as the X-API-Key header on POST requests.
"""
from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import cv2
import joblib
import numpy as np
import pandas as pd
from flask import Flask, abort, jsonify, request, send_file
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from src.common.config import ROOT, model_cfg, path, pipeline_cfg
from src.data.simulate import COLUMNS
from src.grading.omr import AlignmentError, MarkDetector, grade, read_sheet
from src.models.mastery import mastery_profile
from src.papers.generator import board_blueprint, generate_board, generate_personalized, generate_standard
from src.papers.question_bank import class_of_skill, classes, default_class, load_curriculum
from src.papers.render import render_paper

REQUESTS = Counter("masteryloop_requests_total", "HTTP requests", ["endpoint", "status"])
LATENCY = Histogram("masteryloop_request_seconds", "Request latency", ["endpoint"])
GRADED = Counter("masteryloop_graded_questions_total", "MCQ questions read from scans", ["status"])
PREDICTIONS = Counter("masteryloop_predictions_total", "Skill-level mastery predictions")
SCAN_FAILURES = Counter("masteryloop_scan_failures_total", "Scans that could not be read", ["reason"])

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
LIVE_ATTEMPTS = "data/live/attempts_live.csv"


def _load_models():
    cfg = pipeline_cfg()
    bundle_path = ROOT / "models/production/mastery_model.joblib"
    mastery = joblib.load(bundle_path) if bundle_path.exists() else None
    mark_path = ROOT / cfg["grading"]["mark_model_path"]
    mark_meta = joblib.load(mark_path) if mark_path.exists() else {}
    detector = MarkDetector.load(mark_path, model_cfg()["mark_detector"]["ink_threshold"])
    return mastery, detector, mark_meta


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024  # 12 MB photos
    cfg = pipeline_cfg()
    bands_cfg = model_cfg()["mastery_bands"]
    curriculum = load_curriculum()  # all classes
    levels = classes()
    skills_by_class = {c: sorted(load_curriculum(c).skills) for c in levels}
    units = {s: curriculum.unit_of(s) for s in curriculum.skills}
    names = {s: curriculum.name_of(s) for s in curriculum.skills}
    state = {}
    state["mastery"], state["detector"], state["mark_meta"] = _load_models()
    papers_dir = ROOT / cfg["papers"]["output_dir"]
    api_key = os.environ.get("MASTERYLOOP_API_KEY")

    # ---------------------------------------------------------------- helpers
    @app.before_request
    def _start():
        request._t0 = time.time()
        if api_key and request.method == "POST" and request.headers.get("X-API-Key") != api_key:
            abort(401, "missing or wrong X-API-Key")

    @app.after_request
    def _record(resp):
        ep = request.url_rule.rule if request.url_rule else "unknown"
        REQUESTS.labels(ep, resp.status_code).inc()
        LATENCY.labels(ep).observe(time.time() - getattr(request, "_t0", time.time()))
        return resp

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(422)
    @app.errorhandler(503)
    def _err(e):
        return jsonify(error=getattr(e, "description", str(e))), getattr(e, "code", 500)

    def _model():
        if state["mastery"] is None:
            abort(503, "no production mastery model; run the training pipeline first")
        return state["mastery"]["model"]

    def _history_frame(rows: list[dict]) -> pd.DataFrame:
        if not isinstance(rows, list):
            abort(400, "history must be a list of attempts")
        df = pd.DataFrame(rows, columns=["skill_id", "correct", "timestamp", "unit_id"])
        if df.empty:
            return pd.DataFrame(columns=["skill_id", "correct", "timestamp", "unit_id"])
        if df["skill_id"].isna().any() or not df["correct"].isin([0, 1, True, False]).all():
            abort(422, "each attempt needs skill_id and correct (0/1)")
        df["timestamp"] = pd.to_datetime(df["timestamp"].fillna(pd.Timestamp.now().isoformat()), utc=True).dt.tz_localize(None)
        df["unit_id"] = df["unit_id"].fillna(df["skill_id"].map(units)).fillna("")
        df["correct"] = df["correct"].astype(int)
        return df

    def _stored_history(student_id: str) -> pd.DataFrame:
        p = ROOT / LIVE_ATTEMPTS
        if not p.exists():
            return _history_frame([])
        df = pd.read_csv(p, parse_dates=["timestamp"])
        return df[df["student_id"] == student_id][["skill_id", "correct", "timestamp", "unit_id"]]

    def _paper(paper_id: str) -> tuple[dict, Path]:
        if not paper_id or not paper_id.replace("-", "").isalnum():
            abort(400, "invalid paper_id")
        d = papers_dir / paper_id
        if not (d / "paper.json").exists():
            abort(404, f"paper {paper_id} not found")
        return json.loads((d / "paper.json").read_text(encoding="utf-8")), d

    def _class_param(value, history: pd.DataFrame | None = None) -> int:
        """Explicit class if given; otherwise the class of the student's attempts; else the default."""
        if value not in (None, ""):
            try:
                lv = int(value)
            except (TypeError, ValueError):
                abort(400, "class must be a number")
            if lv not in levels:
                abort(422, f"class must be one of {levels}")
            return lv
        if history is not None and len(history):
            return class_of_skill(history["skill_id"].iloc[-1])
        return default_class()

    # ---------------------------------------------------------------- endpoints
    @app.get("/health")
    def health():
        return jsonify(status="ok", mastery_model_loaded=state["mastery"] is not None,
                       mark_detector=state["mark_meta"].get("name", state["detector"].name),
                       classes=levels, curriculum_version=curriculum.version)

    @app.get("/model-info")
    def model_info():
        m = state["mastery"] or {}
        return jsonify(
            mastery_model={k: m.get(k) for k in ("name", "metrics", "data_version", "git_commit",
                                                 "curriculum_version", "trained_at")},
            mark_detector={"name": state["mark_meta"].get("name", state["detector"].name),
                           "metrics": state["mark_meta"].get("metrics")},
            bands=bands_cfg)

    def _feature_store():
        """Feast online store, loaded on first use. 503 if Feast or the materialized store is missing."""
        if state.get("feast") is None:
            if not (ROOT / "data" / "feast" / "registry.db").exists():
                abort(503, "feature store not materialized; run python -m feature_store.materialize")
            try:
                from feature_store.materialize import get_store
            except ImportError:
                abort(503, "feast is not installed in this environment")
            state["feast"] = get_store()
        return state["feast"]

    def _skill_list(value, lv: int) -> list[str]:
        want = [s for s in (value.split(",") if isinstance(value, str) else value or []) if s] or skills_by_class[lv]
        unknown = [s for s in want if s not in curriculum.skills]
        if unknown:
            abort(422, f"unknown skill ids: {unknown[:5]}")
        return want

    @app.post("/predict")
    def predict():
        body = request.get_json(silent=True) or {}
        if body.get("student_id") and "history" not in body:  # online path: features come from Feast
            from src.features.online import online_features

            sid = str(body["student_id"])
            want = _skill_list(body.get("skills"), _class_param(body.get("class")))
            if state["mastery"]["name"].startswith("bkt"):
                abort(422, "the production model (BKT) needs a history, not stored features")
            rows = online_features(_feature_store(), sid, want, units, difficulty=int(body.get("difficulty", 2)))
            p = dict(zip(want, _model().predict(rows)))
            source = "feature_store"
        else:
            hist = _history_frame(body.get("history", []))
            want = body.get("skills") or sorted(set(hist["skill_id"])) or skills_by_class[_class_param(body.get("class"))]
            unknown = [s for s in want if s not in curriculum.skills]
            if unknown:
                abort(422, f"unknown skill ids: {unknown[:5]}")
            p = _model().predict_next(hist, want, difficulty=int(body.get("difficulty", 2)), units=units)
            source = "history"
        PREDICTIONS.inc(len(want))
        return jsonify(predictions={s: round(float(v), 4) for s, v in p.items()},
                       model=state["mastery"]["name"], source=source)

    @app.get("/students/<student_id>/features")
    def student_features(student_id):
        from src.features.online import online_features

        lv = _class_param(request.args.get("class"))
        want = _skill_list(request.args.get("skills"), lv)
        rows = online_features(_feature_store(), student_id, want, units)
        return jsonify(student_id=student_id, **{"class": lv}, source="feast online store",
                       features=rows.round(4).to_dict(orient="records"))

    @app.get("/students/<student_id>/profile")
    def profile(student_id):
        hist = _stored_history(student_id)
        lv = _class_param(request.args.get("class"), hist)
        hist = hist[hist["skill_id"].map(class_of_skill) == lv] if len(hist) else hist
        skills = skills_by_class[lv]
        prof = mastery_profile(_model(), hist, skills, bands_cfg, names, units)
        PREDICTIONS.inc(len(skills))
        summary = {b: sum(v["band"] == b for v in prof.values())
                   for b in ("weak", "developing", "strong", "insufficient_evidence")}
        weakest = sorted((s for s in prof if prof[s]["band"] == "weak"), key=lambda s: prof[s]["p_correct"])
        return jsonify(student_id=student_id, **{"class": lv}, attempts=int(len(hist)), summary=summary,
                       weakest_skills=[{"skill_id": s, **prof[s]} for s in weakest[:10]], profile=prof)

    @app.post("/papers")
    def papers():
        body = request.get_json(silent=True) or {}
        mode = body.get("mode", "standard")
        sid = body.get("student_id")
        n_mcq, n_short = body.get("n_mcq"), body.get("n_short")
        if mode == "personalized":
            if not sid:
                abort(400, "personalized papers need a student_id")
            hist = _stored_history(sid)
            lv = _class_param(body.get("class"), hist)
            hist = hist[hist["skill_id"].map(class_of_skill) == lv] if len(hist) else hist
            prof = mastery_profile(_model(), hist, skills_by_class[lv], bands_cfg, None, units)
            paper = generate_personalized(prof, n_mcq, n_short, body.get("seed"), sid, class_level=lv)
        elif mode == "standard":
            lv = _class_param(body.get("class"))
            paper = generate_standard(body.get("units"), n_mcq, n_short, body.get("seed"), sid, class_level=lv)
        elif mode == "board":
            lv = _class_param(body.get("class"))
            if board_blueprint(lv) is None:
                abort(422, f"no board blueprint configured for class {lv}")
            paper = generate_board(lv, body.get("seed"), sid)
        else:
            abort(400, "mode must be 'standard', 'board' or 'personalized'")
        if not paper["questions"]:
            abort(422, "no questions match that request")
        info = render_paper(paper, papers_dir)
        base = f"/papers/{info['paper_id']}"
        return jsonify(paper_id=info["paper_id"], mode=mode, student_id=sid, **{"class": lv},
                       questions=[{"number": q["number"], "type": q["type"], "question_id": q["question_id"],
                                   "skills": q["skill_ids"], "reason": q["reason"]} for q in paper["questions"]],
                       paper_pdf=f"{base}/paper.pdf", answer_key_pdf=f"{base}/answer_key.pdf"), 201

    @app.get("/papers/<paper_id>/layout")
    def paper_layout(paper_id):
        """Bubble and answer-box positions only (no answers), for scanning clients."""
        paper, _ = _paper(paper_id)
        return jsonify(paper_id=paper_id, **paper["layout"])

    @app.get("/papers/<paper_id>/<kind>.pdf")
    def paper_pdf(paper_id, kind):
        if kind not in ("paper", "answer_key"):
            abort(404)
        _, d = _paper(paper_id)
        return send_file(d / f"{kind}.pdf", mimetype="application/pdf")

    @app.post("/grade")
    def grade_sheet():
        f = request.files.get("image")
        paper_id = request.form.get("paper_id")
        if f is None or not paper_id:
            abort(400, "send multipart form with 'image' file and 'paper_id'")
        if Path(f.filename or "").suffix.lower() not in ALLOWED_IMAGE_EXT:
            abort(422, f"image must be one of {sorted(ALLOWED_IMAGE_EXT)}")
        img = cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            abort(422, "file is not a readable image")
        paper, d = _paper(paper_id)
        try:
            res = read_sheet(img, paper, d / "paper.pdf", state["detector"], pipeline_cfg()["grading"]["render_dpi"])
        except AlignmentError as e:
            SCAN_FAILURES.labels("alignment").inc()
            abort(422, str(e))
        out = grade(res, paper)
        for r in out["results"]:
            GRADED.labels(r["status"]).inc()
        student = request.form.get("student_id") or paper.get("student_id")
        stored = _store_evidence(student, paper, out) if student else 0
        return jsonify(**out, stored_attempts=stored)

    def _store_evidence(student_id: str, paper: dict, out: dict) -> int:
        """Append graded MCQs to the live attempts log (feeds profiles, monitoring and retraining)."""
        diff = {q["question_id"]: q["difficulty"] for q in paper["questions"]}
        now = datetime.now(UTC).replace(tzinfo=None)
        rows = [{"student_id": student_id, "school_id": request.form.get("school_id", "UNKNOWN"),
                 "paper_id": paper["paper_id"], "question_id": r["question_id"], "skill_id": r["skill_ids"][0],
                 "unit_id": units.get(r["skill_ids"][0], ""), "difficulty": diff.get(r["question_id"], 2),
                 "timestamp": now.isoformat(timespec="seconds"), "correct": int(r["correct"])}
                for r in out["results"] if r["correct"] is not None and r["skill_ids"]]
        if rows:
            p = path(LIVE_ATTEMPTS)
            pd.DataFrame(rows, columns=COLUMNS).to_csv(p, mode="a", header=not p.exists(), index=False,
                                                      lineterminator="\n")
        return len(rows)

    @app.get("/metrics")
    def metrics():
        return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
