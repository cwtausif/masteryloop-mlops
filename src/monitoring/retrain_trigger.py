"""Turn a firing alert into a retraining run.

Alertmanager posts its webhook to the API (/hooks/alertmanager). Firing alerts with the
label action="retrain" (input drift, live performance drop) trigger the Airflow DAG
`masteryloop_retraining` through Airflow's REST API. Every request is appended to an audit
log, so the decision trail is visible even when Airflow is not configured.

Environment:
  AIRFLOW_URL        e.g. http://airflow-webserver:8080   (unset: request is only logged)
  AIRFLOW_USER / AIRFLOW_PASSWORD
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request
from datetime import UTC, datetime

from src.common.config import path

AUDIT_LOG = "data/live/retrain_requests.jsonl"
DAG_ID = "masteryloop_retraining"


def _trigger_airflow(reason: str, alerts: list[str]) -> dict:
    url = os.environ.get("AIRFLOW_URL")
    if not url:
        return {"result": "logged", "detail": "AIRFLOW_URL not set; request recorded only"}
    if not url.startswith(("http://", "https://")):
        return {"result": "rejected", "detail": "AIRFLOW_URL must be an http(s) URL"}
    run_id = f"alert__{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
    body = json.dumps({"dag_run_id": run_id, "conf": {"reason": reason, "alerts": alerts}}).encode()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/v1/dags/{DAG_ID}/dagRuns", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    user, pw = os.environ.get("AIRFLOW_USER"), os.environ.get("AIRFLOW_PASSWORD")
    if user and pw:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode())
    try:
        # the URL scheme is checked above, so file:// and custom schemes cannot reach urlopen
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310
            return {"result": "triggered", "dag_run_id": run_id, "airflow_status": resp.status}
    except Exception as e:  # Airflow down: keep the request so someone can retry
        return {"result": "airflow_unreachable", "detail": f"{type(e).__name__}: {e}"}


def handle_alerts(alerts: list[dict]) -> dict:
    firing = [a for a in alerts if a.get("status") == "firing" and
              (a.get("labels") or {}).get("action") == "retrain"]
    if not firing:
        return {"result": "ignored", "detail": "no firing alerts with action=retrain"}
    names = sorted({a["labels"].get("alertname", "unknown") for a in firing})
    outcome = _trigger_airflow(reason="alert", alerts=names)
    entry = {"time": datetime.now(UTC).isoformat(timespec="seconds"), "alerts": names, **outcome}
    with open(path(AUDIT_LOG), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry) + "\n")
    return entry
