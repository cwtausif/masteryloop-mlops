"""API tests: contract, validation errors, and the full paper -> grade -> profile loop."""
import io

import cv2
import pytest

from src.serving.app import create_app


@pytest.fixture()
def client(production_bundle):
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json["mastery_model_loaded"]


def test_model_info(client):
    info = client.get("/model-info").json
    assert info["mastery_model"]["name"] and "auc" in info["mastery_model"]["metrics"]


def test_predict(client):
    hist = [{"skill_id": "C9-U05-S01", "correct": 1, "timestamp": "2026-10-01T10:00:00"},
            {"skill_id": "C9-U05-S01", "correct": 0, "timestamp": "2026-10-02T10:00:00"}]
    r = client.post("/predict", json={"history": hist, "skills": ["C9-U05-S01", "C9-U01-S01"]})
    assert r.status_code == 200
    assert 0 <= r.json["predictions"]["C9-U05-S01"] <= 1


def test_request_log_is_safe(client):
    """Every request writes one JSON log line with status, latency and model, but never the payload."""
    import json
    import logging

    records = []
    handler = logging.Handler()
    handler.emit = records.append
    log = logging.getLogger("masteryloop.api")
    log.addHandler(handler)
    try:
        client.post("/predict", json={"student_id": "SECRET-STUDENT", "skills": ["C9-U05-S01"],
                                      "history": [{"skill_id": "C9-U05-S01", "correct": 1}]})
    finally:
        log.removeHandler(handler)
    line = json.loads(records[-1].getMessage())
    assert line["endpoint"] == "/predict" and line["status"] == 200 and line["model"] != "none"
    assert line["latency_ms"] >= 0
    assert "SECRET-STUDENT" not in records[-1].getMessage()


@pytest.mark.parametrize("body", [{"history": "nope"}, {"history": [{"skill_id": "C9-U05-S01", "correct": 5}]},
                                  {"history": [], "skills": ["FAKE"]}])
def test_predict_rejects_bad_input(client, body):
    assert client.post("/predict", json=body).status_code in (400, 422)


def test_grade_rejects_non_images(client):
    r = client.post("/grade", data={"paper_id": "P1", "image": (io.BytesIO(b"hello"), "x.txt")})
    assert r.status_code == 422


def test_full_loop(client, filled_sheet, tmp_path, monkeypatch):
    import src.serving.app as appmod

    monkeypatch.setattr(appmod, "LIVE_ATTEMPTS", str(tmp_path / "live.csv"))
    r = client.post("/papers", json={"mode": "standard", "student_id": "LOOP-1", "seed": 11})
    assert r.status_code == 201
    pid = r.json["paper_id"]
    assert client.get(f"/papers/{pid}/paper.pdf").status_code == 200

    # draw marks on *this* paper and upload the photo
    import json
    import random

    from src.common.config import ROOT
    from src.grading.synth import fill_sheet, photograph, render_sheet_bgr

    paper = json.loads((ROOT / "artifacts/papers" / pid / "paper.json").read_text(encoding="utf-8"))
    rng = random.Random(1)
    img, _ = fill_sheet(render_sheet_bgr(str(ROOT / "artifacts/papers" / pid / "paper.pdf"), 150),
                        paper["layout"]["pages"][0], 150 / 72, rng)
    ok, jpg = cv2.imencode(".jpg", photograph(img, rng))
    g = client.post("/grade", data={"paper_id": pid, "image": (io.BytesIO(jpg.tobytes()), "sheet.jpg")})
    assert g.status_code == 200, g.json
    assert g.json["total"] == 15 and g.json["stored_attempts"] > 0

    prof = client.get("/students/LOOP-1/profile").json
    assert prof["attempts"] == g.json["stored_attempts"]

    p2 = client.post("/papers", json={"mode": "personalized", "student_id": "LOOP-1"})
    assert p2.status_code == 201


def test_class10_board_paper(client):
    r = client.post("/papers", json={"mode": "board", "class": 10, "seed": 1})
    assert r.status_code == 201 and r.json["class"] == 10
    assert sum(q["type"] == "mcq" for q in r.json["questions"]) == 15


@pytest.mark.parametrize("body,code", [({"mode": "standard", "class": 11}, 422),
                                       ({"mode": "board", "class": 9}, 422),
                                       ({"mode": "standard", "class": "ten"}, 400)])
def test_papers_rejects_bad_class(client, body, code):
    assert client.post("/papers", json=body).status_code == code


def test_predict_from_feature_store(client):
    r = client.post("/predict", json={"student_id": "S0001", "skills": ["C10-U01-S01"], "class": 10})
    assert r.status_code == 200 and r.json["source"] == "feature_store"
    assert 0 <= r.json["predictions"]["C10-U01-S01"] <= 1
    f = client.get("/students/S0001/features?class=10&skills=C10-U01-S01")
    assert f.status_code == 200 and f.json["features"][0]["skill_id"] == "C10-U01-S01"
