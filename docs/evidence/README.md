# Evidence checklist

Save each screenshot here with the file name shown. Tick the box when it is in the repo.

| Rubric area (marks) | Evidence | File |
|---|---|---|
| Git, DVC, DagsHub (9) | PR list with reviews from all three members | `[ ] git-prs.png` |
| | DagsHub repo: Data tab (DVC files) and Experiments tab | `[ ] dagshub-data.png`, `[ ] dagshub-experiments.png` |
| | Reproducibility demo, `docs/reproducibility.md` steps 1-4 | `[ ] reproducibility.png` |
| | Merge conflict in `dvc.lock` and its resolution | `[ ] merge-conflict-before.png`, `[ ] merge-conflict-after.png` |
| MLflow (9) | Run comparison (5 candidates, AUC chart) | `[ ] mlflow-compare.png` |
| | Run parameters: `git_commit`, `data_version`, `feature_repo_version` | `[ ] mlflow-run-params.png` |
| | Optuna nested runs under `xgboost-tuning` | `[ ] mlflow-tuning.png` |
| | Model Registry: versions with alias `champion` | `[ ] mlflow-registry.png` |
| Feast (6) | `python -m feature_store.materialize` output; online query via `/students/<id>/features` | `[ ] feast-materialize.png`, `[ ] feast-online.png` |
| Airflow + Kubeflow (12) | Airflow retraining DAG graph, successful run | `[ ] airflow-retraining.png` |
| | A task retrying (log shows attempt 2) | `[ ] airflow-retry.png` |
| | Branch: `keep_current_model` taken when the gate fails | `[ ] airflow-gate-fail.png` |
| | KFP run graph with the `candidate-promoted` condition | `[ ] kfp-run.png` |
| CI/CD + security (12) | Green workflow run (all jobs) | `[ ] ci-green.png` |
| | Red run blocked by a failing test or lint error | `[ ] ci-failed-test.png` |
| | Red run blocked by the model quality gate | `[ ] ci-failed-gate.png` |
| | Deploy waiting for approval, then approved | `[ ] ci-approval.png` |
| | bandit / pip-audit / Trivy output | `[ ] ci-security.png` |
| Docker, Flask, BentoML (10) | `docker compose ps`, curl of `/health`, `/model-info`, `/predict` | `[ ] docker-compose.png`, `[ ] api-curl.png` |
| | `bentoml serve` + curl `/predict` | `[ ] bentoml.png` |
| AWS (12) | ECS service running, ECR image, S3 bucket, CloudWatch logs | `[ ] aws-ecs.png`, `[ ] aws-ecr.png`, `[ ] aws-s3.png`, `[ ] aws-cloudwatch-logs.png` |
| | CloudWatch alarms and the SNS alert email | `[ ] aws-alarms.png` |
| | Budget alert | `[ ] aws-budget.png` |
| | curl to the AWS endpoint `/predict` (with `X-API-Key`) | `[ ] aws-predict.png` |
| | `teardown.sh` output after the demo | `[ ] aws-teardown.png` |
| Kubernetes (6) | 3 pods Ready, scale to 5, deleted pod replaced, `rollout undo` | `[ ] k8s-pods.png`, `[ ] k8s-scale.png`, `[ ] k8s-selfheal.png`, `[ ] k8s-rollback.png` |
| Monitoring (6) | Grafana dashboard with traffic | `[ ] grafana.png` |
| | `MasteryLoopInputDrift` firing in Prometheus and Alertmanager after `make drift-demo` | `[ ] prometheus-alert.png`, `[ ] alertmanager.png` |
| | Airflow retraining run triggered by the alert | `[ ] retrain-triggered.png` |
| Rollback | `make rollback` + `/model-info` showing the previous model | `[ ] model-rollback.png` |
