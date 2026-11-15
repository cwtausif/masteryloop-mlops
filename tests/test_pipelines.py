"""Kubeflow pipeline and step-command tests."""
import importlib.util
import sys

import pytest
import yaml

from src.common.config import ROOT
from src.pipeline import steps

KFP_DIR = ROOT / "pipelines" / "kubeflow"


def _compile(tmp_path):
    pytest.importorskip("kfp")
    from kfp import compiler

    sys.path.insert(0, str(KFP_DIR))
    spec = importlib.util.spec_from_file_location("pipeline_definition", KFP_DIR / "pipeline_definition.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path / "p.yaml"
    compiler.Compiler().compile(mod.masteryloop_pipeline, str(out))
    return yaml.safe_load(out.read_text(encoding="utf-8"))


def test_pipeline_graph_and_condition(tmp_path):
    spec = _compile(tmp_path)
    tasks = spec["root"]["dag"]["tasks"]
    assert {"preprocess", "tune", "train-and-evaluate", "condition-1"} <= set(tasks)
    assert "promoted" in tasks["condition-1"]["triggerPolicy"]["condition"]
    assert tasks["tune"]["retryPolicy"]["maxRetryCount"] == 2
    # artifacts flow: features from preprocess feed both tune and train
    assert tasks["tune"]["inputs"]["artifacts"]["features"]["taskOutputArtifact"]["producerTask"] == "preprocess"
    assert tasks["train-and-evaluate"]["inputs"]["artifacts"]["tuned_params"]["taskOutputArtifact"][
        "producerTask"] == "tune"


def test_committed_compiled_pipeline_is_up_to_date(tmp_path):
    fresh = _compile(tmp_path)
    committed = yaml.safe_load((KFP_DIR / "compiled_pipeline.yaml").read_text(encoding="utf-8"))
    assert fresh["root"] == committed["root"] and fresh["deploymentSpec"] == committed["deploymentSpec"], \
        "run: python pipelines/kubeflow/pipeline_definition.py"


def test_steps_cli_routes_to_functions(monkeypatch):
    called = {}
    monkeypatch.setattr(steps, "tune", lambda f, o: called.update(tune=(f, o)))
    monkeypatch.setattr(steps, "publish", lambda m, r: called.update(publish=(m, r)))
    steps.main(["tune", "--features", "a", "--out-params", "b"])
    steps.main(["publish", "--model", "m", "--report", "r"])
    assert called == {"tune": ("a", "b"), "publish": ("m", "r")}


def test_publish_skips_unpromoted_candidates(tmp_path):
    report = tmp_path / "r.json"
    report.write_text('{"promoted": false}', encoding="utf-8")
    assert steps.publish(str(tmp_path / "m"), str(report))["published"] is False
