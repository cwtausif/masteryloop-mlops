"""Monitoring tests: drift detection, live performance, alert-to-retraining hook, metrics export."""
import json

import pandas as pd
import pytest

from src.data.simulate import simulate
from src.monitoring.monitor import monitor, psi, two_proportion_z
from src.monitoring.retrain_trigger import handle_alerts


@pytest.fixture(scope="module")
def reference():
    return simulate(n_students=300, attempts=(30, 60), seed=11)


def test_psi_is_zero_for_identical_and_large_for_shifted():
    a = pd.Series(["x"] * 50 + ["y"] * 50)
    assert psi(a, a) == pytest.approx(0, abs=1e-9)
    assert psi(a, pd.Series(["x"] * 95 + ["y"] * 5)) > 0.2


def test_z_test_sign():
    assert two_proportion_z(0.5, 1000, 0.4, 1000) < -3


def test_same_population_is_not_drift(reference):
    live = simulate(n_students=150, attempts=(30, 60), seed=12, id_prefix="L")
    r = monitor(reference, live)
    assert r["status"] == "ok" and not r["drift_detected"]
    assert r["performance"]["status"] == "ok"


def test_weaker_cohort_is_drift_and_recommends_retraining(reference):
    live = simulate(n_students=150, attempts=(30, 60), seed=13, cohort_shift=-1.2, id_prefix="W")
    r = monitor(reference, live)
    assert r["drift_detected"] and r["checks"]["correctness"]["drift"]
    assert r["retrain_recommended"]


def test_too_little_live_data_is_not_judged(reference):
    r = monitor(reference, reference.head(20))
    assert r["status"] == "insufficient_data" and not r["retrain_recommended"]


def test_bad_live_data_is_flagged(reference):
    live = simulate(n_students=100, attempts=(30, 60), seed=14, id_prefix="B")
    live.loc[live.index[:5], "correct"] = 7
    r = monitor(reference, live)
    assert not r["data_quality"]["passed"] and r["retrain_recommended"]


def test_hook_only_acts_on_firing_retrain_alerts(tmp_path, monkeypatch):
    import src.monitoring.retrain_trigger as rt

    monkeypatch.delenv("AIRFLOW_URL", raising=False)
    monkeypatch.setattr(rt, "AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    assert handle_alerts([{"status": "firing", "labels": {"alertname": "MasteryLoopHighLatency"}}])["result"] == "ignored"
    out = handle_alerts([{"status": "firing", "labels": {"alertname": "MasteryLoopInputDrift", "action": "retrain"}}])
    assert out["result"] == "logged" and out["alerts"] == ["MasteryLoopInputDrift"]
    assert len((tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_hook_calls_airflow(monkeypatch, tmp_path):
    import src.monitoring.retrain_trigger as rt

    calls = {}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        calls["url"], calls["body"] = req.full_url, json.loads(req.data)
        calls["auth"] = req.get_header("Authorization")
        return Resp()

    monkeypatch.setenv("AIRFLOW_URL", "http://airflow:8080")
    monkeypatch.setenv("AIRFLOW_USER", "u")
    monkeypatch.setenv("AIRFLOW_PASSWORD", "p")
    monkeypatch.setattr(rt.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(rt, "AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    out = handle_alerts([{"status": "firing", "labels": {"alertname": "MasteryLoopInputDrift", "action": "retrain"}}])
    assert out["result"] == "triggered"
    assert calls["url"] == "http://airflow:8080/api/v1/dags/masteryloop_retraining/dagRuns"
    assert calls["body"]["conf"]["alerts"] == ["MasteryLoopInputDrift"] and calls["auth"].startswith("Basic ")


def test_metrics_export_monitoring_and_model_version(production_bundle, tmp_path, monkeypatch):
    from src.common.config import ROOT
    from src.serving.app import create_app

    rep = ROOT / "reports" / "monitoring.json"
    old = rep.read_text(encoding="utf-8") if rep.exists() else None
    rep.write_text(json.dumps({"drift_detected": True, "drift_score": 3.2, "rows_live": 500,
                               "data_quality": {"passed": True}, "performance": {"live_auc": 0.61}}), encoding="utf-8")
    try:
        text = create_app().test_client().get("/metrics").data.decode()
    finally:
        rep.unlink() if old is None else rep.write_text(old, encoding="utf-8")
    assert "masteryloop_drift_detected 1.0" in text and "masteryloop_live_auc 0.61" in text
    assert f'name="{production_bundle["name"]}"' in text
