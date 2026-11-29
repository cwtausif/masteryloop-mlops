"""MasteryLoop prediction API (Flask).

  GET  /health                       liveness + whether both models are loaded
  GET  /model-info                   versions, metrics, data version and git commit of both models
  POST /predict                      P(correct on next question) per skill from a given history
  GET  /students/<id>/profile        mastery profile from stored attempts (?class=9|10, else inferred)
  GET  /students/<id>/features       latest features from the Feast online store (?class=, ?skills=a,b)
  POST /papers                       generate + render a standard, board or personalized paper (class 9 or 10)
  GET  /papers/<id>/<paper|answer_key>.pdf
  POST /grade                        upload a photo of the answer sheet -> marks + stored evidence
                                     (paper_id optional: it is read from the QR code, which also gives the roll number)
  POST /papers/batch                 a class set: one paper per roll number, one combined PDF to print
  GET  /batches, /batches/<id>/papers.pdf, /answer_keys.pdf
  GET  /                            public landing page
  GET  /login, POST /login, /logout  static sign-in for the dashboard (MASTERYLOOP_USER / MASTERYLOOP_PASSWORD)
  GET  /ui                           dashboard: papers, tests, history, students (needs sign-in)
  GET  /docs                         API documentation; /docs/postman.json and /docs/openapi.json to download
  GET/POST /api-keys, DELETE /api-keys/<id>   manage API keys (signed-in users only)
  GET  /curriculum                   units and skills per class (?class=9|10)
  GET  /papers                       recently generated papers (?student_id=, ?limit=)
  GET  /papers/<id>/questions        questions and options without answers, for taking a test on screen
  GET  /students                     roster + every student with papers or graded answers, by roll number (?class=)
  POST /students                     add or rename a student in the roster ({"student_id": "1", "name", "class"})
  DELETE /students/<class>/<id>      remove a student from the roster (graded answers are kept)
  GET  /history                      graded tests, newest first (?student_id=, ?class=, ?limit=)
  GET  /analytics                    accuracy per unit for a class or one student (?class=, ?student_id=)
  POST /papers/<id>/submit           answers chosen on screen ({"answers": {"Q1": "A"}}) -> graded + stored
  GET  /metrics                      Prometheus metrics (requests, latency, model version, drift, live AUC)
  POST /admin/reload-models          reload production models after a promotion (needs MASTERYLOOP_API_KEY)
  POST /hooks/alertmanager           Alertmanager webhook: firing retrain alerts trigger the Airflow retraining DAG

The loop: /papers -> student writes -> /grade stores evidence -> /profile -> /papers (personalized).

Run locally:  python -m src.serving.app      (or gunicorn "src.serving.app:create_app()")
Auth: requests that change data (POST, DELETE) need an X-API-Key header once any key exists: either
MASTERYLOOP_API_KEY or a key created on the dashboard (stored hashed in data/live/api_keys.json).
Signed-in dashboard users never need a key. Reads (GET) are open.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import cv2
import joblib
import numpy as np
import pandas as pd
from flask import Flask, abort, jsonify, redirect, request, send_file, send_from_directory, session
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, Info, generate_latest

from src.common.config import ROOT, model_cfg, path, pipeline_cfg
from src.data.simulate import COLUMNS, ID_DTYPES
from src.grading.omr import (
    AlignmentError,
    MarkDetector,
    SheetResult,
    align,
    find_page_and_paper,
    grade,
    read_qr,
    read_sheet,
)
from src.models.mastery import mastery_profile
from src.papers.generator import board_blueprint, generate_board, generate_personalized, generate_standard
from src.papers.question_bank import class_of_skill, classes, default_class, load_curriculum
from src.papers.render import MARGIN, MARKER, PAGE_H, PAGE_W, marker_centers, render_paper
from src.serving.api_docs import ENDPOINTS, openapi_spec, postman_collection

REQUESTS = Counter("masteryloop_requests_total", "HTTP requests", ["endpoint", "status"])
LATENCY = Histogram("masteryloop_request_seconds", "Request latency", ["endpoint"])
GRADED = Counter("masteryloop_graded_questions_total", "MCQ questions read from scans", ["status"])
PREDICTIONS = Counter("masteryloop_predictions_total", "Skill-level mastery predictions", ["model", "source"])
SCAN_FAILURES = Counter("masteryloop_scan_failures_total", "Scans that could not be read", ["reason"])
REJECTED = Counter("masteryloop_rejected_requests_total", "Requests rejected by input validation", ["endpoint", "code"])
MODEL_INFO = Info("masteryloop_model", "Production mastery model in this process")
UP = Gauge("masteryloop_model_loaded", "1 if the production mastery model is loaded")
DRIFT = Gauge("masteryloop_drift_detected", "1 if the last monitoring run found input drift")
DRIFT_SCORE = Gauge("masteryloop_drift_score", "Largest drift statistic from the last monitoring run")
LIVE_AUC = Gauge("masteryloop_live_auc", "AUC of the production model on graded live attempts")
LIVE_ROWS = Gauge("masteryloop_monitor_live_rows", "Live attempts covered by the last monitoring run")
DQ_FAIL = Gauge("masteryloop_data_quality_failed", "1 if live data failed validation in the last monitoring run")
RETRAIN_REQ = Counter("masteryloop_retrain_requests_total", "Retraining requests received from alerts", ["result"])

log = logging.getLogger("masteryloop.api")
if not log.handlers:  # plain message lines on stdout -> docker logs / CloudWatch
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_handler)
    log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
    log.propagate = False

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
LIVE_ATTEMPTS = "data/live/attempts_live.csv"
ROSTER = "data/live/students.json"  # roll number -> name, per class (small local JSON file, gitignored)
API_KEYS = "data/live/api_keys.json"  # dashboard-created API keys; only their SHA-256 is stored
UI_DIR = Path(__file__).parent / "ui"
DEFAULT_USER, DEFAULT_PASSWORD = "teacher", "masteryloop"  # demo sign-in; override with env vars


def _load_models():
    cfg = pipeline_cfg()
    bundle_path = ROOT / "models/production/mastery_model.joblib"
    mastery = joblib.load(bundle_path) if bundle_path.exists() else None
    mark_path = ROOT / cfg["grading"]["mark_model_path"]
    mark_meta = joblib.load(mark_path) if mark_path.exists() else {}
    detector = MarkDetector.load(mark_path, model_cfg()["mark_detector"]["ink_threshold"])
    return mastery, detector, mark_meta


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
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
    m = state["mastery"] or {}
    UP.set(1 if m else 0)
    MODEL_INFO.info({k: str(m.get(k, "none")) for k in ("name", "trained_at", "data_version", "git_commit")})
    papers_dir = ROOT / cfg["papers"]["output_dir"]
    api_key = os.environ.get("MASTERYLOOP_API_KEY")
    ui_user = os.environ.get("MASTERYLOOP_USER", DEFAULT_USER)
    ui_password = os.environ.get("MASTERYLOOP_PASSWORD", DEFAULT_PASSWORD)
    # Stable across gunicorn workers and restarts; changes (logging everyone out) when the password changes.
    app.secret_key = os.environ.get("MASTERYLOOP_SECRET_KEY") or hashlib.sha256(
        f"masteryloop-session:{ui_user}:{ui_password}".encode()).hexdigest()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

    # ---------------------------------------------------------------- API keys
    keys_lock = threading.Lock()

    def _hash(key: str) -> str:
        return hashlib.sha256(key.encode()).hexdigest()

    def _stored_keys() -> list[dict]:
        p = ROOT / API_KEYS
        if not p.exists():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return []

    def _save_keys(rows: list[dict]) -> None:
        p = path(API_KEYS)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        tmp.replace(p)

    def _auth_required() -> bool:
        return bool(api_key) or bool(_stored_keys())

    def _key_ok() -> bool:
        given = request.headers.get("X-API-Key") or ""
        auth = request.headers.get("Authorization") or ""
        if not given and auth.startswith("Bearer "):
            given = auth[7:]
        if not given:
            return False
        if api_key and hmac.compare_digest(given.encode(), api_key.encode()):
            return True
        h = _hash(given)
        for k in _stored_keys():
            if hmac.compare_digest(h, k["hash"]):
                now = datetime.now(UTC)
                last = k.get("last_used")
                if not last or (now - datetime.fromisoformat(last)).total_seconds() > 60:
                    with keys_lock:  # record use at most once a minute
                        rows = _stored_keys()
                        for r in rows:
                            if r["id"] == k["id"]:
                                r["last_used"] = now.isoformat(timespec="seconds")
                        _save_keys(rows)
                return True
        return False

    def _signed_in() -> bool:
        return bool(session.get("user"))

    # ---------------------------------------------------------------- helpers
    @app.before_request
    def _start():
        request._t0 = time.time()
        if request.method in ("POST", "DELETE") and request.path != "/login" and not _signed_in() \
                and _auth_required() and not _key_ok():
            abort(401, "missing or wrong X-API-Key")

    @app.after_request
    def _record(resp):
        ep = request.url_rule.rule if request.url_rule else "unknown"
        seconds = time.time() - getattr(request, "_t0", time.time())
        REQUESTS.labels(ep, resp.status_code).inc()
        LATENCY.labels(ep).observe(seconds)
        if ep != "/metrics":  # Prometheus scrapes every few seconds; keep the log readable
            # One JSON line per request (CloudWatch metric filters match on these fields).
            # Safe logging: no request body, student ids, answers or API keys are written.
            log.info(json.dumps({"event": "request", "method": request.method, "endpoint": ep,
                                 "status": resp.status_code, "latency_ms": round(seconds * 1000, 1),
                                 "model": (state["mastery"] or {}).get("name", "none"),
                                 "model_trained_at": (state["mastery"] or {}).get("trained_at", "none")}))
        return resp

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(422)
    @app.errorhandler(503)
    def _err(e):
        code = getattr(e, "code", 500)
        if code in (400, 413, 422):
            REJECTED.labels(request.url_rule.rule if request.url_rule else "unknown", code).inc()
        return jsonify(error=getattr(e, "description", str(e))), code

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

    def _all_rows() -> pd.DataFrame:
        p = ROOT / LIVE_ATTEMPTS
        if not p.exists():
            return pd.DataFrame(columns=COLUMNS)
        return pd.read_csv(p, parse_dates=["timestamp"], dtype=ID_DTYPES)

    def _student_rows(student_id: str) -> pd.DataFrame:
        df = _all_rows()
        return df[df["student_id"] == str(student_id)]

    def _stored_history(student_id: str) -> pd.DataFrame:
        rows = _student_rows(student_id)
        if rows.empty:
            return _history_frame([])
        return rows[["skill_id", "correct", "timestamp", "unit_id"]]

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
        PREDICTIONS.labels(state["mastery"]["name"], source).inc(len(want))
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
        PREDICTIONS.labels(state["mastery"]["name"], "profile").inc(len(skills))
        summary = {b: sum(v["band"] == b for v in prof.values())
                   for b in ("weak", "developing", "strong", "insufficient_evidence")}
        weakest = sorted((s for s in prof if prof[s]["band"] == "weak"), key=lambda s: prof[s]["p_correct"])
        return jsonify(student_id=student_id, **{"class": lv}, attempts=int(len(hist)), summary=summary,
                       weakest_skills=[{"skill_id": s, **prof[s]} for s in weakest[:10]], profile=prof)

    def _build_paper(body: dict, sid: str | None, seed=None) -> tuple[dict, int]:
        """Generate (not render) one paper from a request body; sid is the roll number it is for, if any."""
        mode = body.get("mode", "standard")
        n_mcq, n_short = body.get("n_mcq"), body.get("n_short")
        seed = body.get("seed") if seed is None else seed
        if mode == "personalized":
            if not sid:
                abort(400, "personalized papers need a student_id")
            hist = _stored_history(sid)
            lv = _class_param(body.get("class"), hist)
            hist = hist[hist["skill_id"].map(class_of_skill) == lv] if len(hist) else hist
            prof = mastery_profile(_model(), hist, skills_by_class[lv], bands_cfg, None, units)
            # questions this student has already answered are left out, so every paper is new to them;
            # if the bank runs short for their weak skills, repeats are allowed rather than a short paper
            seen = set(_student_rows(sid)["question_id"])
            paper = generate_personalized(prof, n_mcq, n_short, seed, sid, exclude=seen, class_level=lv)
            want = (pipeline_cfg()["papers"]["default_blueprint"]["n_mcq"] if n_mcq is None else n_mcq) + \
                   (pipeline_cfg()["papers"]["default_blueprint"]["n_short"] if n_short is None else n_short)
            if seen and len(paper["questions"]) < want:
                paper = generate_personalized(prof, n_mcq, n_short, seed, sid, class_level=lv)
        elif mode == "standard":
            lv = _class_param(body.get("class"))
            paper = generate_standard(body.get("units"), n_mcq, n_short, seed, sid, class_level=lv)
        elif mode == "board":
            lv = _class_param(body.get("class"))
            if board_blueprint(lv) is None:
                abort(422, f"no board blueprint configured for class {lv}")
            paper = generate_board(lv, seed, sid)
        else:
            abort(400, "mode must be 'standard', 'board' or 'personalized'")
        if not paper["questions"]:
            abort(422, "no questions match that request")
        return paper, lv

    def _paper_reply(paper: dict, lv: int) -> dict:
        base = f"/papers/{paper['paper_id']}"
        return {"paper_id": paper["paper_id"], "mode": paper["mode"], "student_id": paper.get("student_id"), "class": lv,
                "questions": [{"number": q["number"], "type": q["type"], "question_id": q["question_id"],
                               "skills": q["skill_ids"], "reason": q["reason"]} for q in paper["questions"]],
                "paper_pdf": f"{base}/paper.pdf", "answer_key_pdf": f"{base}/answer_key.pdf"}

    @app.post("/papers")
    def papers():
        body = request.get_json(silent=True) or {}
        sid = str(body["student_id"]).strip() if body.get("student_id") not in (None, "") else None
        paper, lv = _build_paper(body, sid)
        render_paper(paper, papers_dir)
        return jsonify(_paper_reply(paper, lv)), 201

    # ---------------------------------------------------------------- class sets
    batches_dir = papers_dir.parent / "batches"

    @app.post("/papers/batch")
    def papers_batch():
        """One paper per roll number. Standard and board papers have the same questions for everyone (one seed);
        personalized papers are built per student. Each copy has its own QR code, tied to its roll number."""
        import pymupdf

        body = request.get_json(silent=True) or {}
        lv = _class_param(body.get("class"))
        body["class"] = lv
        rolls = body.get("students")
        if rolls is None:  # default: everyone in the class (roster, plus anyone with papers or tests)
            rolls = [r["student_id"] for r in _students(lv)]
        rolls = sorted({str(r).strip() for r in rolls if str(r).strip()}, key=_roll_key)
        if not rolls:
            abort(422, f"no students in class {lv} yet: add them under Students first")
        if len(rolls) > 200:
            abort(422, "at most 200 students per class set")
        mode = body.get("mode", "standard")
        seed = body.get("seed")
        if mode != "personalized" and seed is None:
            seed = secrets.randbelow(10**9)  # same questions and option order for the whole class
        bid = "B" + datetime.now(UTC).strftime("%y%m%d") + "-" + secrets.token_hex(3).upper()
        made = []
        for sid in rolls:
            paper, _ = _build_paper(body, sid, seed=seed)
            paper.setdefault("meta", {})["batch_id"] = bid
            render_paper(paper, papers_dir)
            made.append(paper)
        out = batches_dir / bid
        out.mkdir(parents=True, exist_ok=True)
        for kind in ("paper", "answer_key"):
            with pymupdf.open() as merged:
                for paper in made:
                    with pymupdf.open(papers_dir / paper["paper_id"] / f"{kind}.pdf") as one:
                        merged.insert_pdf(one)
                merged.save(out / f"{kind}s.pdf")
        info = {"batch_id": bid, "mode": mode, "class": lv, "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "same_questions": mode != "personalized",
                "papers": [{"paper_id": x["paper_id"], "student_id": x["student_id"]} for x in made]}
        (out / "batch.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        return jsonify(**info, papers_pdf=f"/batches/{bid}/papers.pdf", answer_keys_pdf=f"/batches/{bid}/answer_keys.pdf"), 201

    @app.get("/batches")
    def batch_list():
        rows = []
        for f in sorted(batches_dir.glob("*/batch.json"), key=lambda f: f.stat().st_mtime, reverse=True) if batches_dir.exists() else []:
            try:
                b = json.loads(f.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            rows.append({k: b.get(k) for k in ("batch_id", "mode", "class", "created_at", "same_questions")}
                        | {"students": len(b.get("papers", [])), "papers_pdf": f"/batches/{b['batch_id']}/papers.pdf",
                           "answer_keys_pdf": f"/batches/{b['batch_id']}/answer_keys.pdf"})
        return jsonify(batches=rows)

    @app.get("/batches/<batch_id>/<kind>.pdf")
    def batch_pdf(batch_id, kind):
        if kind not in ("papers", "answer_keys") or not batch_id.replace("-", "").isalnum():
            abort(404)
        f = batches_dir / batch_id / f"{kind}.pdf"
        if not f.exists():
            abort(404, f"class set {batch_id} not found")
        return send_file(f, mimetype="application/pdf")

    def _page(name: str, **fill) -> tuple[str, int, dict]:
        html = (UI_DIR / name).read_text(encoding="utf-8")
        for k, v in fill.items():
            html = html.replace("{{" + k + "}}", v)
        return html, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}

    @app.get("/static/<path:name>")
    def static_file(name):
        """Images for the public pages (screenshots). Cached for a day."""
        return send_from_directory(UI_DIR / "static", name, max_age=86400)

    @app.get("/")
    def landing():
        return _page("landing.html", signed_in="true" if session.get("user") else "false")

    def _login_page(error: str = "", user: str = ""):
        demo = ui_user == DEFAULT_USER and ui_password == DEFAULT_PASSWORD
        hint = (f'<button type="button" class="demo" id="demo-fill" data-user="{DEFAULT_USER}" data-password="{DEFAULT_PASSWORD}"'
                f' title="Fill in the demo sign-in">Demo sign-in: <b>{DEFAULT_USER}</b> / <b>{DEFAULT_PASSWORD}</b>'
                f' <span class="demo-tap">Click to fill</span></button>' if demo else "")
        err = f'<div class="error" role="alert">{error}</div>' if error else ""
        from markupsafe import escape
        return _page("login.html", error=err, demo=hint, user=str(escape(user)))

    @app.get("/login")
    def login_form():
        if session.get("user"):
            return redirect("/ui")
        return _login_page()

    @app.post("/login")
    def login_submit():
        user = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        ok = hmac.compare_digest(user.encode(), ui_user.encode()) & hmac.compare_digest(password.encode(), ui_password.encode())
        if not ok:
            body, _, headers = _login_page("Wrong username or password.", user)
            return body, 401, headers
        session.clear()
        session["user"] = ui_user
        session.permanent = bool(request.form.get("remember"))
        return redirect("/ui")

    @app.get("/logout")
    def logout():
        session.clear()
        return redirect("/")

    @app.get("/me")
    def me():
        return jsonify(user=session.get("user"))

    @app.get("/ui")
    @app.get("/ui/")
    def ui():
        if not session.get("user"):
            return redirect("/login")
        return send_file(UI_DIR / "index.html", mimetype="text/html", max_age=0)

    # ---------------------------------------------------------------- API docs and keys
    @app.get("/docs")
    @app.get("/docs/")
    def docs_swagger():
        return _page("swagger.html")

    @app.get("/docs/guide")
    def docs_page():
        return _page("docs.html")

    @app.get("/docs/endpoints.json")
    def docs_endpoints():
        return jsonify(base_url=request.host_url.rstrip("/"), auth_required=_auth_required(), endpoints=ENDPOINTS)

    @app.get("/docs/postman.json")
    def docs_postman():
        body = json.dumps(postman_collection(request.host_url.rstrip("/")), indent=2)
        return body, 200, {"Content-Type": "application/json",
                           "Content-Disposition": 'attachment; filename="MasteryLoop.postman_collection.json"'}

    @app.get("/docs/openapi.json")
    def docs_openapi():
        return jsonify(openapi_spec(request.host_url.rstrip("/")))

    def _need_session():
        if not _signed_in():
            abort(401, "sign in to manage API keys")

    def _public(k: dict) -> dict:
        return {f: k.get(f) for f in ("id", "name", "prefix", "created_at", "last_used")}

    @app.get("/api-keys")
    def keys_list():
        _need_session()
        return jsonify(keys=[_public(k) for k in _stored_keys()], env_key=bool(api_key))

    @app.post("/api-keys")
    def keys_create():
        _need_session()
        name = str((request.get_json(silent=True) or {}).get("name") or "").strip()[:60] or "Untitled key"
        key = "ml_" + secrets.token_urlsafe(24)
        row = {"id": secrets.token_hex(6), "name": name, "prefix": key[:7], "hash": _hash(key),
               "created_at": datetime.now(UTC).isoformat(timespec="seconds"), "last_used": None}
        with keys_lock:
            _save_keys(_stored_keys() + [row])
        return jsonify(**_public(row), key=key), 201  # the only time the full key is shown

    @app.delete("/api-keys/<key_id>")
    def keys_delete(key_id):
        _need_session()
        with keys_lock:
            rows = _stored_keys()
            keep = [k for k in rows if k["id"] != key_id]
            if len(keep) == len(rows):
                abort(404, "no such key")
            _save_keys(keep)
        return jsonify(deleted=key_id)

    @app.get("/curriculum")
    def curriculum_view():
        lv = _class_param(request.args.get("class"))
        unit_rows = {}
        for s in skills_by_class[lv]:
            row = curriculum.skills[s]
            u = unit_rows.setdefault(row["unit_id"], {"unit_id": row["unit_id"], "unit_name": row["unit_name"],
                                                      "skills": []})
            u["skills"].append({"skill_id": s, "skill_name": row["skill_name"]})
        return jsonify(**{"class": lv}, classes=levels, units=sorted(unit_rows.values(), key=lambda u: u["unit_id"]),
                       board_available=board_blueprint(lv) is not None)

    def _paper_metas() -> list[dict]:
        """Summary of every generated paper, newest first."""
        if not papers_dir.exists():
            return []
        dirs = sorted((d for d in papers_dir.glob("*") if (d / "paper.json").exists()),
                      key=lambda d: (d / "paper.json").stat().st_mtime, reverse=True)
        out = []
        for d in dirs:
            try:
                paper = json.loads((d / "paper.json").read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            qs = paper.get("questions", [])
            out.append({"paper_id": paper["paper_id"], "mode": paper.get("mode"), "class": paper.get("class"),
                        "batch_id": (paper.get("meta") or {}).get("batch_id"),
                        "student_id": paper.get("student_id"), "created_at": paper.get("created_at"),
                        "n_mcq": sum(q["type"] == "mcq" for q in qs), "n_short": sum(q["type"] == "short" for q in qs),
                        "paper_pdf": f"/papers/{paper['paper_id']}/paper.pdf",
                        "answer_key_pdf": f"/papers/{paper['paper_id']}/answer_key.pdf"})
        return out

    def _roll_key(sid: str):
        """Roll numbers sort as numbers (2 before 10); other ids sort as text after them."""
        return (0, int(sid), "") if str(sid).isdigit() else (1, 0, str(sid))

    def _tests(df: pd.DataFrame) -> list[dict]:
        """One row per graded test: the answers stored together for one student and paper."""
        if df.empty:
            return []
        keys = ["student_id", "paper_id", "timestamp"]
        g = df.groupby(keys, sort=False).agg(score=("correct", "sum"), total=("correct", "count"),
                                             skill=("skill_id", "first")).reset_index()
        g = g.sort_values("timestamp", ascending=False)
        modes = {m["paper_id"]: m.get("mode") for m in _paper_metas()}
        return [{"student_id": r.student_id, "paper_id": r.paper_id, "graded_at": r.timestamp.isoformat(),
                 "score": int(r.score), "total": int(r.total),
                 "percent": round(100 * r.score / r.total) if r.total else 0,
                 "class": class_of_skill(r.skill), "mode": modes.get(r.paper_id)}
                for r in g.itertuples(index=False)]

    roster_lock = threading.Lock()

    def _roster() -> list[dict]:
        p = ROOT / ROSTER
        if not p.exists():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return []

    def _save_roster(rows: list[dict]) -> None:
        p = path(ROSTER)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)  # atomic: a crash never leaves half a file

    @app.post("/students")
    def student_add():
        body = request.get_json(silent=True) or {}
        sid = str(body.get("student_id") or "").strip()
        if not sid or len(sid) > 40 or not sid.replace("-", "").replace("_", "").isalnum():
            abort(400, "student_id (roll number) must be 1-40 letters, digits, - or _")
        lv = _class_param(body.get("class"))
        name = str(body.get("name") or "").strip()[:80]
        with roster_lock:
            rows = [r for r in _roster() if not (r["student_id"] == sid and r["class"] == lv)]
            rows.append({"student_id": sid, "class": lv, "name": name})
            _save_roster(rows)
        return jsonify(student_id=sid, **{"class": lv}, name=name), 201

    @app.delete("/students/<int:lv>/<student_id>")
    def student_remove(lv, student_id):
        with roster_lock:
            rows = _roster()
            keep = [r for r in rows if not (r["student_id"] == student_id and r["class"] == lv)]
            if len(keep) == len(rows):
                abort(404, "student not in the roster")
            _save_roster(keep)
        return jsonify(removed=student_id, **{"class": lv})

    @app.get("/students")
    def student_list():
        lv = request.args.get("class")
        lv = _class_param(lv) if lv not in (None, "") else None
        return jsonify(students=_students(lv))

    def _students(lv: int | None) -> list[dict]:
        """Everyone on the roster, plus anyone with a paper or a graded test, sorted by class and roll number."""
        tests = _tests(_all_rows())
        students: dict[tuple, dict] = {}
        for t in tests:  # newest first
            s = students.setdefault((t["student_id"], t["class"]), {
                "student_id": t["student_id"], "class": t["class"], "tests": 0, "answers": 0, "correct": 0,
                "papers": 0, "last_test": t["graded_at"], "last_percent": t["percent"]})
            s["tests"] += 1
            s["answers"] += t["total"]
            s["correct"] += t["score"]
        blank = {"tests": 0, "answers": 0, "correct": 0, "papers": 0, "last_test": None, "last_percent": None}
        for r in _roster():  # registered students, even before their first paper
            students.setdefault((r["student_id"], r["class"]), {"student_id": r["student_id"], "class": r["class"], **blank})
        names = {(r["student_id"], r["class"]): r.get("name", "") for r in _roster()}
        for m in _paper_metas():  # students who have papers but no graded test yet
            if m["student_id"]:
                s = students.setdefault((str(m["student_id"]), m["class"]), {
                    "student_id": str(m["student_id"]), "class": m["class"], "tests": 0, "answers": 0, "correct": 0,
                    "papers": 0, "last_test": None, "last_percent": None})
                s["papers"] += 1
        rows = [s | {"name": names.get((s["student_id"], s["class"]), ""), "in_roster": (s["student_id"], s["class"]) in names,
                     "accuracy": round(100 * s["correct"] / s["answers"]) if s["answers"] else None}
                for s in students.values() if lv is None or s["class"] == lv]
        rows.sort(key=lambda s: (s["class"] or 0, _roll_key(s["student_id"])))
        return rows

    @app.get("/analytics")
    def analytics():
        """Accuracy per unit for a class, optionally for one student (feeds the dashboard charts)."""
        lv = _class_param(request.args.get("class"))
        df = _all_rows()
        sid = request.args.get("student_id")
        if sid:
            df = df[df["student_id"] == str(sid)]
        if not df.empty:
            df = df[df["skill_id"].map(class_of_skill) == lv]
        unit_names = {}
        for sk in skills_by_class[lv]:
            row = curriculum.skills[sk]
            unit_names[row["unit_id"]] = row["unit_name"]
        by_unit = []
        for unit_id, name in sorted(unit_names.items()):
            part = df[df["unit_id"] == unit_id] if not df.empty else df
            n = int(len(part))
            c = int(part["correct"].astype(int).sum()) if n else 0
            by_unit.append({"unit_id": unit_id, "unit_name": name, "answers": n, "correct": c,
                            "accuracy": round(100 * c / n) if n else None})
        return jsonify(**{"class": lv}, student_id=sid, answers=int(len(df)), by_unit=by_unit)

    @app.get("/history")
    def test_history():
        df = _all_rows()
        sid = request.args.get("student_id")
        if sid:
            df = df[df["student_id"] == str(sid)]
        tests = _tests(df)
        lv = request.args.get("class")
        if lv not in (None, ""):
            lv = _class_param(lv)
            tests = [t for t in tests if t["class"] == lv]
        try:
            limit = max(1, min(int(request.args.get("limit", 200)), 1000))
        except ValueError:
            abort(400, "limit must be a number")
        return jsonify(tests=tests[:limit], total_tests=len(tests))

    @app.get("/papers")
    def paper_list():
        sid = request.args.get("student_id") or None
        try:
            limit = max(1, min(int(request.args.get("limit", 20)), 500))
        except ValueError:
            abort(400, "limit must be a number")
        papers = [m for m in _paper_metas() if not sid or str(m["student_id"]) == sid]
        return jsonify(papers=papers[:limit], total_papers=len(papers))

    @app.get("/papers/<paper_id>/questions")
    def paper_questions(paper_id):
        """Question text and options as printed, without answers, for taking the test on screen."""
        paper, _ = _paper(paper_id)
        return jsonify(paper_id=paper_id, mode=paper.get("mode"), student_id=paper.get("student_id"),
                       **{"class": paper.get("class")},
                       questions=[{"number": q["number"], "key": f"Q{q['number']}", "type": q["type"],
                                   "stem": q["stem"], "options": q.get("display_options") or q.get("options"),
                                   "marks": q.get("marks"), "skill_names": q.get("skill_names", [])}
                                  for q in paper["questions"]])

    @app.post("/papers/<paper_id>/submit")
    def submit_answers(paper_id):
        """Grade answers picked on screen exactly like a scanned sheet, and store them as evidence."""
        paper, _ = _paper(paper_id)
        body = request.get_json(silent=True) or {}
        answers = body.get("answers")
        if not isinstance(answers, dict):
            abort(400, 'send {"answers": {"Q1": "A", ...}}')
        res = SheetResult(paper_id=paper_id, page=1, aligned=True)
        for q in paper["questions"]:
            if q["type"] != "mcq":
                continue
            key = f"Q{q['number']}"
            sel = answers.get(key)
            if sel not in (None, "") and sel not in (q.get("display_options") or q["options"]):
                abort(422, f"{key}: '{sel}' is not one of the options")
            res.answers[key] = {"selected": sel or None, "status": "ok" if sel else "blank", "scores": {}}
        out = grade(res, paper)
        for r in out["results"]:
            GRADED.labels(r["status"]).inc()
        student = body.get("student_id") or paper.get("student_id")
        stored = _store_evidence(student, paper, out, body.get("school_id")) if student else 0
        return jsonify(**out, stored_attempts=stored, source="on_screen")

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
        paper_id = (request.form.get("paper_id") or "").strip()
        if f is None:
            abort(400, "send multipart form with an 'image' file (and optionally 'paper_id')")
        if Path(f.filename or "").suffix.lower() not in ALLOWED_IMAGE_EXT:
            abort(422, f"image must be one of {sorted(ALLOWED_IMAGE_EXT)}")
        img = cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            abort(422, "file is not a readable image")
        detected = False
        if not paper_id:  # find the paper (and so the roll number) from the QR code on the sheet
            paper_id = _paper_from_photo(img)
            if not paper_id:
                SCAN_FAILURES.labels("qr").inc()
                abort(422, "could not read the QR code on this photo; choose the paper by hand or retake the photo")
            detected = True
        paper, d = _paper(paper_id)
        try:
            res = read_sheet(img, paper, d / "paper.pdf", state["detector"], pipeline_cfg()["grading"]["render_dpi"])
        except AlignmentError as e:
            SCAN_FAILURES.labels("alignment").inc()
            abort(422, str(e))
        out = grade(res, paper)
        for r in out["results"]:
            GRADED.labels(r["status"]).inc()
        student = (request.form.get("student_id") or "").strip() or paper.get("student_id")
        stored = _store_evidence(student, paper, out) if student else 0
        out["student_id"] = student
        return jsonify(**out, stored_attempts=stored, paper_detected=detected, **{"class": paper.get("class")})

    def _paper_from_photo(img) -> str | None:
        """Paper id from the sheet's QR code: first on the raw photo, then on the straightened page 1."""
        info = find_page_and_paper(img)
        if info and info.get("p"):
            return str(info["p"])
        try:  # every page 1 has the same marker and QR positions, so no paper is needed to straighten it
            scale = pipeline_cfg()["grading"]["render_dpi"] / 72.0
            layout = {"page_size": [PAGE_W, PAGE_H], "pages": [{"markers": {str(k): v for k, v in marker_centers(0).items()}}]}
            flat = align(img, layout, 0, scale)
        except AlignmentError:
            return None
        qr = 64.0
        qx, qy = PAGE_W - MARGIN - MARKER - 12 - qr, MARGIN + 4
        pad = 12
        crop = flat[int((qy - pad) * scale):int((qy + qr + pad) * scale), int((qx - pad) * scale):int((qx + qr + pad) * scale)]
        info = read_qr(crop) or read_qr(cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
        return str(info["p"]) if info and info.get("p") else None

    def _store_evidence(student_id: str, paper: dict, out: dict, school_id: str | None = None) -> int:
        """Append graded MCQs to the live attempts log (feeds profiles, monitoring and retraining)."""
        diff = {q["question_id"]: q["difficulty"] for q in paper["questions"]}
        now = datetime.now(UTC).replace(tzinfo=None)
        school = school_id or request.form.get("school_id") or "UNKNOWN"
        rows = [{"student_id": student_id, "school_id": school,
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
        rep_file = ROOT / "reports" / "monitoring.json"
        if rep_file.exists():  # written by src.monitoring.monitor (Airflow runs it on a schedule)
            try:
                rep = json.loads(rep_file.read_text(encoding="utf-8"))
                DRIFT.set(1 if rep.get("drift_detected") else 0)
                DRIFT_SCORE.set(float(rep.get("drift_score", 0)))
                LIVE_ROWS.set(int(rep.get("rows_live", 0)))
                DQ_FAIL.set(0 if rep.get("data_quality", {}).get("passed", True) else 1)
                auc = (rep.get("performance") or {}).get("live_auc")
                if auc is not None:
                    LIVE_AUC.set(float(auc))
            except (ValueError, OSError):
                pass
        return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}

    @app.post("/admin/reload-models")
    def reload_models():
        """Load the current production models from disk (called after a promotion). API key protected."""
        if not _auth_required():
            abort(403, "create an API key (or set MASTERYLOOP_API_KEY) to enable admin endpoints")
        state["mastery"], state["detector"], state["mark_meta"] = _load_models()
        m = state["mastery"] or {}
        UP.set(1 if m else 0)
        MODEL_INFO.info({k: str(m.get(k, "none")) for k in ("name", "trained_at", "data_version", "git_commit")})
        return jsonify(reloaded=True, mastery_model=m.get("name"), trained_at=m.get("trained_at"))

    @app.post("/hooks/alertmanager")
    def alertmanager_hook():
        """Alertmanager webhook. Firing alerts labelled action=retrain start the retraining DAG."""
        from src.monitoring.retrain_trigger import handle_alerts

import utils.transport
import utils.session
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("alerts"), list):
            abort(400, "expected an Alertmanager webhook payload")
        result = handle_alerts(body["alerts"])
        RETRAIN_REQ.labels(result["result"]).inc()
        return jsonify(result), 202 if result["result"] == "triggered" else 200

    return app


if __name__ == "__main__":
    # local development server; containers use gunicorn (docker/Dockerfile). Set HOST=0.0.0.0 to expose it.
    create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)))
