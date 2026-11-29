"""API tests: contract, validation errors, and the full paper -> grade -> profile loop."""
import io

import cv2
import pytest

from src.serving.app import create_app


@pytest.fixture()
def client(production_bundle, tmp_path, monkeypatch):
    """Test client with its own key and roster files; papers it generates are deleted afterwards,
    so tests never touch the real app's data and real API keys never block the tests."""
    import shutil

    import src.serving.app as appmod
    from src.common.config import ROOT, pipeline_cfg

    monkeypatch.setattr(appmod, "API_KEYS", str(tmp_path / "api_keys.json"))
    monkeypatch.setattr(appmod, "ROSTER", str(tmp_path / "students.json"))
    monkeypatch.delenv("MASTERYLOOP_API_KEY", raising=False)

    papers = ROOT / pipeline_cfg()["papers"]["output_dir"]
    dirs = [papers, papers.parent / "batches"]
    before = {d: set(d.glob("*")) if d.exists() else set() for d in dirs}
    app = create_app()
    app.config["TESTING"] = True
    yield app.test_client()
    for d in dirs:
        for x in (set(d.glob("*")) if d.exists() else set()) - before[d]:
            shutil.rmtree(x, ignore_errors=True)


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


def test_landing_login_and_dashboard(client):
    assert client.get("/").status_code == 200 and b"MasteryLoop" in client.get("/").data
    assert client.get("/ui").headers["Location"].endswith("/login")          # dashboard needs sign-in
    bad = client.post("/login", data={"username": "teacher", "password": "nope"})
    assert bad.status_code == 401 and b"Wrong username or password" in bad.data
    xss = client.post("/login", data={"username": "<script>x</script>", "password": "nope"})
    assert b"<script>x</script>" not in xss.data
    ok = client.post("/login", data={"username": "teacher", "password": "masteryloop"})
    assert ok.status_code == 302 and ok.headers["Location"].endswith("/ui")
    r = client.get("/ui")
    assert r.status_code == 200 and b"MasteryLoop" in r.data
    assert client.get("/me").json["user"] == "teacher"
    client.get("/logout")
    assert client.get("/ui").status_code == 302


def test_curriculum(client):
    c = client.get("/curriculum?class=9").json
    assert c["class"] == 9 and c["units"] and c["units"][0]["skills"]
    assert client.get("/curriculum?class=7").status_code == 422


def test_on_screen_test_loop(client, tmp_path, monkeypatch):
    """Make a paper, read its questions (no answers leak), submit answers, see them in the profile."""
    import json

    import src.serving.app as appmod
    from src.common.config import ROOT

    monkeypatch.setattr(appmod, "LIVE_ATTEMPTS", str(tmp_path / "live.csv"))
    pid = client.post("/papers", json={"mode": "standard", "class": 9, "student_id": "SCREEN-1", "seed": 3}).json["paper_id"]
    assert any(p["paper_id"] == pid for p in client.get("/papers?student_id=SCREEN-1").json["papers"])

    qs = client.get(f"/papers/{pid}/questions").json["questions"]
    assert qs and all("answer" not in q and "display_answer" not in q for q in qs)

    paper = json.loads((ROOT / "artifacts/papers" / pid / "paper.json").read_text(encoding="utf-8"))
    key = paper["answer_key"]
    first, second = sorted(key, key=lambda k: int(k[1:]))[:2]
    wrong = next(o for o in "ABCD" if o != key[second])
    r = client.post(f"/papers/{pid}/submit", json={"answers": {first: key[first], second: wrong}})
    assert r.status_code == 200, r.json
    assert r.json["score"] == 1 and r.json["blank"] == len(key) - 2
    assert r.json["stored_attempts"] == len(key)
    assert client.get("/students/SCREEN-1/profile").json["attempts"] == len(key)

    assert client.post(f"/papers/{pid}/submit", json={"answers": {first: "Z"}}).status_code == 422
    assert client.post(f"/papers/{pid}/submit", json={"answers": "A"}).status_code == 400


def test_roll_number_student_and_fresh_personalized_paper(client, tmp_path, monkeypatch):
    """Numeric roll numbers ("1") keep their history, and the next personalized paper avoids answered questions."""
    import json

    import src.serving.app as appmod
    from src.common.config import ROOT

    monkeypatch.setattr(appmod, "LIVE_ATTEMPTS", str(tmp_path / "live.csv"))
    pid = client.post("/papers", json={"mode": "standard", "class": 9, "student_id": "1", "seed": 4}).json["paper_id"]
    assert client.post(f"/papers/{pid}/submit", json={"answers": {}}).json["stored_attempts"] > 0
    assert client.get("/students/1/profile").json["attempts"] > 0
    assert client.get("/students/2/profile").json["attempts"] == 0

    answered = set(json.loads((ROOT / "artifacts/papers" / pid / "paper.json").read_text(encoding="utf-8"))["answer_key"])
    answered_ids = {q["question_id"] for q in json.loads(
        (ROOT / "artifacts/papers" / pid / "paper.json").read_text(encoding="utf-8"))["questions"] if f"Q{q['number']}" in answered}
    p2 = client.post("/papers", json={"mode": "personalized", "student_id": "1", "n_mcq": 10, "n_short": 0}).json
    assert not answered_ids & {q["question_id"] for q in p2["questions"]}


def test_roster_students_and_history(client, tmp_path, monkeypatch):
    """Roster in a JSON file, students listed by roll number (2 before 10), one history row per graded test."""
    import src.serving.app as appmod

    monkeypatch.setattr(appmod, "LIVE_ATTEMPTS", str(tmp_path / "live.csv"))
    monkeypatch.setattr(appmod, "ROSTER", str(tmp_path / "students.json"))
    for roll, name in (("10", "Sara"), ("2", "Ali")):
        assert client.post("/students", json={"student_id": roll, "name": name, "class": 9}).status_code == 201
    assert client.post("/students", json={"student_id": "bad id!", "class": 9}).status_code == 400
    rows = client.get("/students?class=9").json["students"]
    assert [r["student_id"] for r in rows if r["in_roster"]] == ["2", "10"]
    ali = next(r for r in rows if r["student_id"] == "2")
    assert ali["name"] == "Ali" and ali["tests"] == 0

    pid = client.post("/papers", json={"mode": "standard", "class": 9, "student_id": "2", "seed": 8}).json["paper_id"]
    client.post(f"/papers/{pid}/submit", json={"answers": {}})
    client.post(f"/papers/{pid}/submit", json={"answers": {}})
    tests = client.get("/history?student_id=2").json["tests"]
    assert len(tests) >= 1 and tests[0]["paper_id"] == pid and tests[0]["score"] == 0 and tests[0]["class"] == 9
    ali = next(r for r in client.get("/students?class=9").json["students"] if r["student_id"] == "2")
    assert ali["tests"] >= 1 and ali["accuracy"] == 0

    assert client.delete("/students/9/10").status_code == 200
    assert client.delete("/students/9/10").status_code == 404
    assert "10" not in [r["student_id"] for r in client.get("/students?class=9").json["students"]]


def _sign_in(client):
    assert client.post("/login", data={"username": "teacher", "password": "masteryloop"}).status_code == 302


def test_api_keys_lifecycle(client):
    """Keys are managed only when signed in, shown once, stored hashed, and switch on protection for writes."""
    import json

    import src.serving.app as appmod
    from src.common.config import ROOT

    assert client.get("/api-keys").status_code == 401                     # not signed in
    assert client.post("/students", json={"student_id": "5", "class": 9}).status_code == 201  # no keys yet: open
    _sign_in(client)
    made = client.post("/api-keys", json={"name": "Postman"}).json
    key = made["key"]
    assert key.startswith("ml_") and made["prefix"] == key[:7]
    stored = (ROOT / appmod.API_KEYS).read_text()
    assert key not in stored and json.loads(stored)[0]["hash"]               # only the hash is kept
    assert "key" not in client.get("/api-keys").json["keys"][0]
    client.get("/logout")

    assert client.post("/students", json={"student_id": "6", "class": 9}).status_code == 401
    assert client.post("/students", json={"student_id": "6", "class": 9}, headers={"X-API-Key": "ml_wrong"}).status_code == 401
    assert client.post("/students", json={"student_id": "6", "class": 9}, headers={"X-API-Key": key}).status_code == 201
    assert client.post("/students", json={"student_id": "7", "class": 9},
                       headers={"Authorization": f"Bearer {key}"}).status_code == 201
    assert client.get("/students?class=9").status_code == 200                # reads stay open
    assert client.delete("/api-keys/" + made["id"], headers={"X-API-Key": key}).status_code == 401  # keys need sign-in

    _sign_in(client)
    assert client.post("/students", json={"student_id": "8", "class": 9}).status_code == 201  # session is enough
    assert client.delete("/api-keys/" + made["id"]).status_code == 200
    assert client.delete("/api-keys/" + made["id"]).status_code == 404
    client.get("/logout")
    assert client.post("/students", json={"student_id": "9", "class": 9}).status_code == 201  # no keys left: open again


def test_docs_postman_and_openapi(client):
    """Docs page and downloads work, and every documented endpoint is a real route."""
    from src.serving.api_docs import ENDPOINTS

    assert client.get("/docs").status_code == 200
    pm = client.get("/docs/postman.json")
    assert pm.status_code == 200 and "attachment" in pm.headers["Content-Disposition"]
    col = pm.json
    assert col["info"]["schema"].endswith("v2.1.0/collection.json")
    assert sum(len(g["item"]) for g in col["item"]) == len(ENDPOINTS)
    spec = client.get("/docs/openapi.json").json
    assert spec["openapi"].startswith("3.") and "/papers" in spec["paths"]

    rules = {(m, r.rule.replace("<", "{").replace(">", "}").replace("int:", ""))
             for r in client.application.url_map.iter_rules() for m in r.methods}
    for e in ENDPOINTS:
        path = e["path"]
        if path.endswith(".pdf"):
            path = path.rsplit("/", 1)[0] + "/{kind}.pdf"
        if path.startswith("/students/{class}"):
            path = "/students/{lv}/{student_id}"
        if path.startswith("/batches/") and path.endswith(".pdf"):
            path = "/batches/{batch_id}/{kind}.pdf"
        assert (e["method"], path) in rules, f"documented but missing: {e['method']} {e['path']}"


def _photo_of(pid, seed=1):
    """A synthetic phone photo of a filled page 1 of paper `pid`, as JPEG bytes."""
    import json
    import random

    from src.common.config import ROOT
    from src.grading.synth import fill_sheet, photograph, render_sheet_bgr

    d = ROOT / "artifacts/papers" / pid
    paper = json.loads((d / "paper.json").read_text(encoding="utf-8"))
    rng = random.Random(seed)
    img, _ = fill_sheet(render_sheet_bgr(str(d / "paper.pdf"), 150), paper["layout"]["pages"][0], 150 / 72, rng)
    return cv2.imencode(".jpg", photograph(img, rng))[1].tobytes()


def test_class_set_and_grading_by_qr(client, tmp_path, monkeypatch):
    """A class set makes one paper per roll number (same questions for a standard paper), one combined PDF,
    and a photo graded without choosing a paper is matched to its roll number through the QR code."""
    import shutil

    import src.serving.app as appmod
    from src.common.config import ROOT

    monkeypatch.setattr(appmod, "LIVE_ATTEMPTS", str(tmp_path / "live.csv"))
    assert client.post("/papers/batch", json={"mode": "standard", "class": 9, "students": []}).status_code == 422
    r = client.post("/papers/batch", json={"mode": "standard", "class": 9, "n_mcq": 10, "n_short": 0,
                                           "students": ["3", "1", "2"]})
    assert r.status_code == 201, r.json
    b = r.json
    try:
        assert [p["student_id"] for p in b["papers"]] == ["1", "2", "3"] and b["same_questions"]
        qs = [[q["stem"] for q in client.get(f"/papers/{p['paper_id']}/questions").json["questions"]] for p in b["papers"]]
        assert qs[0] == qs[1] == qs[2]
        pdf = client.get(b["papers_pdf"])
        assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
        assert client.get(b["answer_keys_pdf"]).status_code == 200
        assert any(x["batch_id"] == b["batch_id"] for x in client.get("/batches").json["batches"])

        second = b["papers"][1]
        g = client.post("/grade", data={"image": (io.BytesIO(_photo_of(second["paper_id"])), "sheet.jpg")})
        assert g.status_code == 200, g.json
        assert g.json["paper_detected"] and g.json["paper_id"] == second["paper_id"]
        assert g.json["student_id"] == "2" and g.json["stored_attempts"] > 0
        assert client.get("/history?student_id=2").json["tests"][0]["paper_id"] == second["paper_id"]
        assert client.get("/history?student_id=1").json["tests"] == []
    finally:
        shutil.rmtree(ROOT / "artifacts/batches" / b["batch_id"], ignore_errors=True)
    assert "1" in [p["student_id"] for p in b["papers"]]


def test_grade_without_paper_rejects_unreadable_photo(client):
    blank = cv2.imencode(".jpg", (255 * __import__("numpy").ones((400, 300, 3), "uint8")))[1].tobytes()
    r = client.post("/grade", data={"image": (io.BytesIO(blank), "blank.jpg")})
    assert r.status_code == 422 and "QR" in r.json["error"]


def test_landing_screenshots_are_served(client):
    for name in ("dashboard", "student", "grading", "class-sets"):
        r = client.get(f"/static/screen-{name}.webp")
        assert r.status_code == 200 and r.mimetype == "image/webp"
        assert f"/static/screen-{name}.webp".encode() in client.get("/").data
    assert client.get("/static/../app.py").status_code == 404
