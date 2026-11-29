"""Static checks on deployment and monitoring configuration (deeper checks run in CI with promtool/amtool)."""
import json
import os
import subprocess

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


def test_ec2_deploy_trust_matches_immutable_production_subject():
    setup = (ROOT / "deploy/ec2/aws-setup.sh").read_text(encoding="utf-8")
    assignment = next(line for line in setup.splitlines() if line.startswith("GITHUB_OIDC_REPO="))
    trust = setup.split("cat > /tmp/ml-gh-trust.json <<EOF\n", 1)[1].split("\nEOF", 1)[0]
    env = {**os.environ, "GITHUB_REPO": "example/project", "GITHUB_OWNER_ID": "123",
           "GITHUB_REPO_ID": "456", "OIDC_ARN": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"}
    policy = json.loads(subprocess.check_output(
        ["bash", "-c", f'{assignment}\ncat <<EOF\n{trust}\nEOF'], env=env, text=True
    ))
    statement = policy["Statement"][0]
    assert statement["Principal"]["Federated"] == env["OIDC_ARN"]
    assert "sts:AssumeRoleWithWebIdentity" in statement["Action"]
    assert statement["Condition"] == {"StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:example@123/project@456:environment:production",
    }}
    for path, job in [(".github/workflows/ci.yml", "push-and-deploy"),
                      (".github/workflows/rollback.yml", "rollback")]:
        assert _docs(path)[0]["jobs"][job]["environment"] == "production"


def test_ec2_setup_rejects_invalid_oidc_identity():
    valid = {"GITHUB_REPO": "example/project", "GITHUB_OWNER_ID": "123",
             "GITHUB_REPO_ID": "456", "ALERT_EMAIL": "test@example.com"}
    for invalid in ({"GITHUB_REPO": "example/*"}, {"GITHUB_OWNER_ID": "1*"},
                    {"GITHUB_REPO_ID": ""}):
        env = {**os.environ, **valid, **invalid}
        result = subprocess.run(["bash", str(ROOT / "deploy/ec2/aws-setup.sh")],
                                env=env, capture_output=True, text=True)
        assert result.returncode != 0
        assert "GitHub" in result.stdout + result.stderr
