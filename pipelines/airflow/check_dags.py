"""CI check: the DAGs import cleanly and keep their intended shape (run with Airflow installed)."""
from pathlib import Path

from airflow.models import DagBag

bag = DagBag(str(Path(__file__).resolve().parent / "dags"), include_examples=False)
assert not bag.import_errors, bag.import_errors
r = bag.get_dag("masteryloop_retraining")
m = bag.get_dag("masteryloop_monitoring")
assert r is not None and m is not None
edges = {(t.task_id, d) for t in r.tasks for d in t.downstream_task_ids}
for e in [("ingest", "validate"), ("validate", "choose_engine"), ("choose_engine", "run_kubeflow_pipeline"),
          ("choose_engine", "run_dvc_pipeline"), ("run_dvc_pipeline", "check_quality_gate"),
          ("check_quality_gate", "promote_and_reload"), ("check_quality_gate", "keep_current_model"),
          ("promote_and_reload", "reload_api"), ("reload_api", "run_monitor")]:
    assert e in edges, e
assert all(t.retries >= 1 for t in r.tasks), "every task needs retries"
assert {t.task_id for t in m.tasks} == {"run_monitor", "retrain_needed", "trigger_retraining", "healthy"}
print("DAGs OK:", sorted(bag.dag_ids))
