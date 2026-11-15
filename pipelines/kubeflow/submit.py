"""Submit the compiled pipeline to a Kubeflow Pipelines endpoint and wait for it (used by Airflow).

    python pipelines/kubeflow/submit.py --host http://localhost:8888 [--mlflow-uri URI] [--wait]
Writes reports/kfp_run.json with the run id and final state.
"""
import argparse
import json
from pathlib import Path

from kfp import Client

ROOT = Path(__file__).resolve().parents[2]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--mlflow-uri", default="")
    ap.add_argument("--experiment", default="masteryloop")
    ap.add_argument("--wait", action="store_true")
    a = ap.parse_args()
    client = Client(host=a.host)
    run = client.create_run_from_pipeline_package(
        str(Path(__file__).resolve().parent / "compiled_pipeline.yaml"),
        arguments={"mlflow_uri": a.mlflow_uri}, experiment_name=a.experiment, enable_caching=False)
    result = {"run_id": run.run_id, "host": a.host}
    if a.wait:
        detail = client.wait_for_run_completion(run.run_id, timeout=3600)
        result["state"] = str(detail.state)
    out = ROOT / "reports" / "kfp_run.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
    if result.get("state") not in (None, "SUCCEEDED"):
        raise SystemExit(f"Kubeflow run ended in state {result['state']}")
