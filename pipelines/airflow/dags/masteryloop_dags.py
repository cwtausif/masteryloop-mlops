"""MasteryLoop orchestration in Airflow.

masteryloop_retraining   weekly, or triggered by an alert (API /hooks/alertmanager) or by the monitoring DAG
    ingest -> validate -> choose_engine --> run_kubeflow_pipeline (Variable KFP_HOST set)
                                       \\-> run_dvc_pipeline       (otherwise: same steps via DVC)
    -> check_quality_gate --> promote_and_reload   (candidate passed the gate)
                          \\-> keep_current_model  (it did not; production is untouched)
    -> run_monitor

masteryloop_monitoring   hourly
    run_monitor -> retrain_needed --> trigger_retraining (drift, performance drop or bad data)
                                 \\-> healthy

Tasks run the project code from a separate virtualenv (MASTERYLOOP_PYTHON), so Airflow's own
dependencies never clash with the ML stack. Retries and timeouts are set for every task.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG
from airflow.models import Variable
from airflow.operators.bash import BashOperator
from airflow.operators.empty import EmptyOperator
from airflow.operators.python import BranchPythonOperator, PythonOperator
from airflow.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.utils.trigger_rule import TriggerRule

REPO = os.environ.get("MASTERYLOOP_DIR", "/opt/masteryloop")
PY = os.environ.get("MASTERYLOOP_PYTHON", "/opt/ml-venv/bin/python")
DVC = str(Path(PY).with_name("dvc"))
RUN = f"cd {REPO} && "

DEFAULT_ARGS = {
    "owner": "masteryloop",
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "retry_exponential_backoff": True,
    "execution_timeout": timedelta(hours=1),
}


def _choose_engine() -> str:
    return "run_kubeflow_pipeline" if Variable.get("KFP_HOST", default_var="") else "run_dvc_pipeline"


def _check_gate(**context) -> str:
    engine = context["ti"].xcom_pull(task_ids="choose_engine")
    if engine == "run_kubeflow_pipeline":
        run = json.loads(Path(REPO, "reports", "kfp_run.json").read_text(encoding="utf-8"))
        # inside the Kubeflow pipeline the gate already decided; publish only ran if it passed
        return "promote_and_reload" if run.get("state") == "SUCCEEDED" else "keep_current_model"
    report = json.loads(Path(REPO, "reports", "mastery_evaluation.json").read_text(encoding="utf-8"))
    print("gate checks:", report.get("checks"), "promoted:", report.get("promoted"))
    return "promote_and_reload" if report.get("promoted") else "keep_current_model"


def _reload_api() -> None:
    import urllib.request

    url = Variable.get("API_URL", default_var="")
    key = Variable.get("API_KEY", default_var="")
    if not url or not key:
        print("API_URL / API_KEY not set: new model is on disk, restart the API to load it")
        return
    if not url.startswith(("http://", "https://")):
        raise ValueError("API_URL must be an http(s) URL")
    req = urllib.request.Request(f"{url.rstrip('/')}/admin/reload-models", data=b"", method="POST",
                                 headers={"X-API-Key": key})
    # the URL scheme is checked above, so file:// and custom schemes cannot reach urlopen
    with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
        print("API reloaded:", resp.read().decode())


def _retrain_needed() -> str:
    report = json.loads(Path(REPO, "reports", "monitoring.json").read_text(encoding="utf-8"))
    print({k: report.get(k) for k in ("status", "drift_detected", "performance_drop", "retrain_recommended")})
    return "trigger_retraining" if report.get("retrain_recommended") else "healthy"


with DAG(
    dag_id="masteryloop_retraining",
    description="Ingest, validate, train (Kubeflow or DVC), gate, promote or keep, monitor",
    schedule="@weekly",
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    params={"reason": "schedule"},
    tags=["masteryloop", "training"],
) as retraining:
    ingest = BashOperator(task_id="ingest", bash_command=RUN + f"{PY} -m src.data.ingest")
    validate = BashOperator(task_id="validate", bash_command=RUN + f"{PY} -m src.data.validate")
    choose = BranchPythonOperator(task_id="choose_engine", python_callable=_choose_engine)
    kfp = BashOperator(
        task_id="run_kubeflow_pipeline",
        bash_command=RUN + f"{PY} pipelines/kubeflow/submit.py --host {{{{ var.value.KFP_HOST }}}} "
                           "--mlflow-uri \"${MLFLOW_TRACKING_URI:-}\" --wait",
        execution_timeout=timedelta(hours=2),
    )
    local = BashOperator(task_id="run_dvc_pipeline", bash_command=RUN + f"{DVC} repro train_mastery")
    gate = BranchPythonOperator(task_id="check_quality_gate", python_callable=_check_gate,
                                trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS)
    promote = BashOperator(task_id="promote_and_reload",
                           bash_command=RUN + f"({DVC} push || echo 'dvc push skipped: no credentials')")
    reload_api = PythonOperator(task_id="reload_api", python_callable=_reload_api)
    keep = EmptyOperator(task_id="keep_current_model")
    monitor = BashOperator(task_id="run_monitor", bash_command=RUN + f"{PY} -m src.monitoring.monitor",
                           trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS)

    ingest >> validate >> choose >> [kfp, local] >> gate >> [promote, keep]
    promote >> reload_api >> monitor
    keep >> monitor

with DAG(
    dag_id="masteryloop_monitoring",
    description="Hourly drift and live-performance check; starts retraining when needed",
    schedule="@hourly",
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,
    default_args={**DEFAULT_ARGS, "retries": 1},
    tags=["masteryloop", "monitoring"],
) as monitoring:
    run_monitor = BashOperator(task_id="run_monitor", bash_command=RUN + f"{PY} -m src.monitoring.monitor")
    decide = BranchPythonOperator(task_id="retrain_needed", python_callable=_retrain_needed)
    trigger = TriggerDagRunOperator(task_id="trigger_retraining", trigger_dag_id="masteryloop_retraining",
                                    conf={"reason": "monitoring"}, wait_for_completion=False)
    healthy = EmptyOperator(task_id="healthy")
    run_monitor >> decide >> [trigger, healthy]
