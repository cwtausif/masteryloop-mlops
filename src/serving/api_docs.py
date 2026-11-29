"""One description of the public API, turned into the docs page data, a Postman collection and an OpenAPI spec.

Keep ENDPOINTS in step with the routes in app.py; tests/test_api.py checks that every documented route exists.
"""
from __future__ import annotations

import json

# auth=True: needs an API key (X-API-Key header) once keys are in use. Reads (GET) are always open.
ENDPOINTS: list[dict] = [
    # ---- system
    {"group": "System", "method": "GET", "path": "/health", "summary": "Liveness and whether both models are loaded."},
    {"group": "System", "method": "GET", "path": "/model-info",
     "summary": "Production models: names, metrics, data version, git commit, mastery bands."},
    {"group": "System", "method": "GET", "path": "/metrics", "summary": "Prometheus metrics (requests, latency, drift, live AUC).",
     "response": "text/plain"},
    {"group": "System", "method": "POST", "path": "/admin/reload-models", "auth": True,
     "summary": "Reload the production models from disk after a promotion. Needs an API key to be configured."},

    # ---- curriculum
    {"group": "Curriculum", "method": "GET", "path": "/curriculum", "summary": "Units and skills of one class.",
     "query": {"class": "9"}},

    # ---- papers
    {"group": "Papers", "method": "POST", "path": "/papers", "auth": True,
     "summary": "Generate and render a paper. mode is standard (optional units), board, or personalized (needs student_id).",
     "body": {"mode": "standard", "class": 9, "student_id": "{{roll}}", "units": ["U01", "U02"], "n_mcq": 15, "n_short": 4}},
    {"group": "Papers", "method": "GET", "path": "/papers", "summary": "Recent papers, newest first.",
     "query": {"student_id": "{{roll}}", "limit": "20"}},
    {"group": "Papers", "method": "GET", "path": "/papers/{paper_id}/questions",
     "summary": "Questions and options as printed, without answers (for taking the test on screen)."},
    {"group": "Papers", "method": "GET", "path": "/papers/{paper_id}/layout", "summary": "Bubble and answer-box positions for scanning clients."},
    {"group": "Papers", "method": "GET", "path": "/papers/{paper_id}/paper.pdf", "summary": "The printable paper.", "response": "application/pdf"},
    {"group": "Papers", "method": "GET", "path": "/papers/{paper_id}/answer_key.pdf", "summary": "The answer key.", "response": "application/pdf"},

    # ---- grading
    {"group": "Grading", "method": "POST", "path": "/grade", "auth": True,
     "summary": "Upload a photo of page 1 of a filled answer sheet. Marks are read, graded and saved to the student's "
                "progress. paper_id and student_id are optional: the sheet's QR code gives the paper and its roll number.",
     "form": {"image": "@sheet.jpg", "paper_id": "{{paper_id}}"}},
    {"group": "Grading", "method": "POST", "path": "/papers/{paper_id}/submit", "auth": True,
     "summary": "Grade answers chosen on screen, exactly like a scanned sheet, and save them.",
     "body": {"answers": {"Q1": "A", "Q2": "C"}, "student_id": "{{roll}}"}},

    # ---- students
    {"group": "Students", "method": "GET", "path": "/students", "summary": "Students by roll number, with tests and accuracy.",
     "query": {"class": "9"}},
    {"group": "Students", "method": "POST", "path": "/students", "auth": True,
     "summary": "Add a student to the roster, or rename one.", "body": {"student_id": "{{roll}}", "name": "Ali", "class": 9}},
    {"group": "Students", "method": "DELETE", "path": "/students/{class}/{student_id}", "auth": True,
     "summary": "Remove a student from the roster. Their graded answers are kept."},
    {"group": "Students", "method": "GET", "path": "/students/{student_id}/profile",
     "summary": "Mastery profile: each skill's chance of a correct next answer and its level.", "query": {"class": "9"}},
    {"group": "Students", "method": "GET", "path": "/students/{student_id}/features",
     "summary": "Latest features from the Feast online store.", "query": {"class": "9", "skills": "C9-U01-S01"}},
    {"group": "Students", "method": "GET", "path": "/history", "summary": "Graded tests, newest first.",
     "query": {"student_id": "{{roll}}", "class": "9", "limit": "50"}},

    {"group": "Students", "method": "GET", "path": "/analytics",
     "summary": "Accuracy per unit for a class, or for one student.", "query": {"class": "9", "student_id": "{{roll}}"}},
    {"group": "Papers", "method": "POST", "path": "/papers/batch", "auth": True,
     "summary": "Class set: one paper per roll number on the class list (same questions, or personalized per student), "
                "plus one combined PDF to print.",
     "body": {"mode": "standard", "class": 9, "units": ["U01"], "n_mcq": 15, "n_short": 0}},
    {"group": "Papers", "method": "GET", "path": "/batches", "summary": "Class sets, newest first."},
    {"group": "Papers", "method": "GET", "path": "/batches/{batch_id}/papers.pdf",
     "summary": "Every paper in a class set, in one PDF.", "response": "application/pdf"},

    # ---- predictions
    {"group": "Predictions", "method": "POST", "path": "/predict", "auth": True,
     "summary": "P(correct on the next question) per skill, from a given history (or from Feast with student_id).",
     "body": {"history": [{"skill_id": "C9-U05-S01", "correct": 1, "timestamp": "2026-10-01T10:00:00"},
                          {"skill_id": "C9-U05-S01", "correct": 0, "timestamp": "2026-10-02T10:00:00"}],
              "skills": ["C9-U05-S01", "C9-U01-S01"]}},

    # ---- monitoring
    {"group": "Monitoring", "method": "POST", "path": "/hooks/alertmanager", "auth": True,
     "summary": "Alertmanager webhook. Firing alerts labelled action=retrain start the retraining DAG.",
     "body": {"alerts": [{"status": "firing", "labels": {"alertname": "MasteryDrift", "action": "retrain"}}]}},
]

PATH_VARS = {"paper_id": "{{paper_id}}", "student_id": "{{roll}}", "class": "9", "batch_id": "{{batch_id}}"}


def _postman_path(path: str) -> str:
    for k, v in PATH_VARS.items():
        path = path.replace("{" + k + "}", v)
    return path


def postman_collection(base_url: str) -> dict:
    """Postman v2.1 collection: one folder per group, variables for the base URL, API key, roll number and paper id."""
    folders: dict[str, list] = {}
    for e in ENDPOINTS:
        path = _postman_path(e["path"])
        query = e.get("query") or {}
        raw = "{{baseUrl}}" + path + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else "")
        req: dict = {
            "method": e["method"],
            "header": [{"key": "X-API-Key", "value": "{{apiKey}}", "type": "text"}] if e.get("auth") else [],
            "url": {"raw": raw, "host": ["{{baseUrl}}"], "path": [p for p in path.split("/") if p],
                    **({"query": [{"key": k, "value": v} for k, v in query.items()]} if query else {})},
            "description": e["summary"],
        }
        if "body" in e:
            req["header"].append({"key": "Content-Type", "value": "application/json", "type": "text"})
            req["body"] = {"mode": "raw", "raw": json.dumps(e["body"], indent=2), "options": {"raw": {"language": "json"}}}
        if "form" in e:
            req["body"] = {"mode": "formdata", "formdata": [
                {"key": k, "type": "file", "src": []} if str(v).startswith("@") else {"key": k, "value": v, "type": "text"}
                for k, v in e["form"].items()]}
        folders.setdefault(e["group"], []).append({"name": f"{e['method']} {e['path']}", "request": req})
    return {
        "info": {"name": "MasteryLoop API",
                 "description": "Adaptive paper generation and photo grading (Class 9 and 10 Mathematics). "
                                "Set apiKey to a key from Dashboard > Settings > API keys. Reads need no key.",
                 "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "variable": [{"key": "baseUrl", "value": base_url}, {"key": "apiKey", "value": ""},
                     {"key": "roll", "value": "1"}, {"key": "paper_id", "value": "P000000-000000"},
                     {"key": "batch_id", "value": "B000000-000000"}],
        "item": [{"name": g, "item": items} for g, items in folders.items()],
    }


SAMPLE = {"{{roll}}": "1", "{{paper_id}}": "P261129-ABC123", "{{batch_id}}": "B261129-ABC123"}
PATH_EXAMPLES = {"paper_id": "P261129-ABC123", "student_id": "1", "class": "9", "batch_id": "B261129-ABC123"}
GROUP_DOCS = {
    "System": "Health, model information and Prometheus metrics.",
    "Curriculum": "Units and skills of the Class 9 and 10 syllabus.",
    "Papers": "Make papers (one, or a class set with one copy per roll number) and download them as PDFs.",
    "Grading": "Grade a photo of a filled answer sheet, or answers chosen on screen. Results are saved to the "
               "student's progress.",
    "Students": "The class list by roll number, each student's mastery profile, graded tests and accuracy.",
    "Predictions": "The mastery model: chance of answering the next question on a skill correctly.",
    "Monitoring": "Hooks used by the monitoring stack.",
}
RESPONSES = {
    "application/pdf": {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
    "text/plain": {"content": {"text/plain": {"schema": {"type": "string"}}}},
}


def _sample(v):
    """Replace Postman-style {{variables}} with realistic example values."""
    if isinstance(v, str):
        return SAMPLE.get(v, v)
    if isinstance(v, list):
        return [_sample(x) for x in v]
    if isinstance(v, dict):
        return {k: _sample(x) for k, x in v.items()}
    return v


def openapi_spec(base_url: str) -> dict:
    """OpenAPI 3.0 description, rendered by Swagger UI at /docs."""
    paths: dict = {}
    for e in ENDPOINTS:
        ok = {"description": "OK", **RESPONSES.get(e.get("response"), {})}
        op: dict = {"tags": [e["group"]], "summary": e["summary"],
                    "operationId": (e["method"] + e["path"]).lower().replace("/", "_").replace("{", "").replace("}", "")
                                   .replace(".", "_").replace("-", "_"),
                    "responses": {"201" if e["method"] == "POST" and e["path"] in ("/papers", "/papers/batch", "/students")
                                  else "200": ok}}
        params = [{"name": n.strip("{}"), "in": "path", "required": True, "schema": {"type": "string"},
                   "example": PATH_EXAMPLES.get(n.strip("{}"), "")}
                  for n in e["path"].split("/") if n.startswith("{")]
        params += [{"name": k, "in": "query", "required": False, "schema": {"type": "string"}, "example": _sample(v)}
                   for k, v in (e.get("query") or {}).items()]
        if params:
            op["parameters"] = params
        if "body" in e:
            op["requestBody"] = {"required": True, "content": {"application/json": {"example": _sample(e["body"])}}}
        if "form" in e:
            op["requestBody"] = {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["image"],
                "properties": {k: ({"type": "string", "format": "binary", "description": "Photo of page 1 (jpg, png or webp)"}
                                   if str(v).startswith("@") else
                                   {"type": "string", "description": "Optional: read from the QR code when left out"})
                               for k, v in e["form"].items()}}}}}
        op["responses"]["400"] = {"description": "Bad request"}
        if e.get("auth"):
            op["security"] = [{"apiKey": []}]
            op["responses"]["401"] = {"description": "Missing or wrong API key"}
        paths.setdefault(e["path"], {})[e["method"].lower()] = op
    return {"openapi": "3.0.3",
            "info": {"title": "MasteryLoop API", "version": "1.0",
                     "description": "Adaptive paper generation and photo grading for Class 9 and 10 Mathematics.\n\n"
                                    "**Authentication.** Reading (GET) is open. Requests that change data (POST, DELETE) "
                                    "need an API key once one exists: create one in the dashboard under "
                                    "Settings → API keys, then click **Authorize** and paste it. Signed-in dashboard "
                                    "users don't need a key.\n\n"
                                    "[Postman collection](/docs/postman.json) · [Quick guide](/docs/guide) · "
                                    "[Dashboard](/ui)"},
            "servers": [{"url": base_url}],
            "tags": [{"name": g, "description": GROUP_DOCS.get(g, "")} for g in dict.fromkeys(e["group"] for e in ENDPOINTS)],
            "components": {"securitySchemes": {"apiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key",
                                                          "description": "A key from Settings → API keys"}}},
            "paths": paths}
