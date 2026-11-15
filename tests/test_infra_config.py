"""Static checks on deployment and monitoring configuration (deeper checks run in CI with promtool/amtool)."""
import json

import yaml

from src.common.config import ROOT


def _docs(path):
    return list(yaml.safe_load_all((ROOT / path).read_text(encoding="utf-8")))


def test_k8s_deployment_has_probes_replicas_and_limits():
    dep = _docs("k8s/api-deployment.yaml")[0]
    assert dep["spec"]["replicas"] >= 2
    c = dep["spec"]["template"]["spec"]["containers"][0]
    assert c["readinessProbe"]["httpGet"]["path"] == "/health"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health"
    assert c["resources"]["limits"] and c["resources"]["requests"]
    assert dep["spec"]["template"]["spec"]["securityContext"]["runAsNonRoot"] is True


def test_k8s_service_targets_the_deployment():
    svc = _docs("k8s/api-service.yaml")[0]
    dep = _docs("k8s/api-deployment.yaml")[0]
    assert svc["spec"]["selector"] == dep["spec"]["selector"]["matchLabels"]


def test_compose_stack_services():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert {"api", "mlflow", "prometheus", "alertmanager", "grafana"} <= set(compose["services"])


def test_alert_rules_and_retrain_route():
    rules = [r for g in yaml.safe_load((ROOT / "monitoring/prometheus/alerts.yml").read_text())["groups"]
             for r in g["rules"]]
    names = {r["alert"] for r in rules}
    assert {"MasteryLoopHighErrorRate", "MasteryLoopHighLatency", "MasteryLoopInputDrift"} <= names
    assert all(r["expr"] and r["annotations"]["runbook"] for r in rules)
    retrain = {r["alert"] for r in rules if r["labels"].get("action") == "retrain"}
    assert retrain == {"MasteryLoopInputDrift", "MasteryLoopLivePerformanceDrop"}
    am = yaml.safe_load((ROOT / "monitoring/alertmanager/alertmanager.yml").read_text())
    hook = [r for r in am["receivers"] if r["name"] == "retrain-webhook"][0]
    assert hook["webhook_configs"][0]["url"].endswith("/hooks/alertmanager")


def test_grafana_dashboard_queries_known_metrics():
    dash = json.loads((ROOT / "monitoring/grafana/dashboards/masteryloop.json").read_text(encoding="utf-8"))
    exprs = " ".join(t["expr"] for p in dash["panels"] for t in p.get("targets", []))
    for metric in ("masteryloop_requests_total", "masteryloop_request_seconds_bucket", "masteryloop_drift_detected",
                   "masteryloop_live_auc", "masteryloop_model_info", "masteryloop_predictions_total"):
        assert metric in exprs
