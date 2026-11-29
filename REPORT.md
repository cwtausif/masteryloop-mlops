# MasteryLoop: technical report

MLOps course term project, FAST-NUCES Lahore. Team: Muhammad Touseef (i248024), Tausif Ul Rahman (23L-8072), Abdul Rehman (24L-8010).

## 1. Problem

Class 9 and 10 Mathematics students in Punjab sit fixed papers that ignore what each student already
knows. MasteryLoop closes the loop between testing and teaching:

1. It generates a printed paper (standard, board-style or personalized) from a curriculum-mapped question bank.
2. A teacher photographs the filled sheet; a **mark detector** reads each answer bubble.
3. Graded answers update the student's **mastery model**: P(correct on the next question) for every skill.
4. The next paper targets the weakest skills.

| Model | Task | Candidates | Selected | Result (held-out) |
|---|---|---|---|---|
| Mastery model | P(correct on next question, per skill) | frequency baseline, BKT, PFA, XGBoost, Optuna-tuned XGBoost | `xgboost_tuned` | AUC 0.731 vs baseline 0.574 |
| Mark detector | Is this bubble marked? | ink threshold, logistic regression, MLP | `logreg` | 99.4% questions read correctly, 0 false flags |

**Data.** Curriculum: 55 skills (Class 9) and 64 skills (Class 10) from the textbooks' learning outcomes.
Question bank: 246 original questions. Student attempts are simulated with known per-skill learning
parameters (1,000 students, 59,452 attempts), so the ground truth is known and drift can be created
on purpose. The loader for ASSISTments 2009-10 is in place (`data.source: assistments`). Answer-sheet
images are synthetic (rendered sheets with drawn marks, perspective, shadows, blur and JPEG noise).

## 2. Architecture

```mermaid
flowchart LR
  subgraph Data["Data and versioning"]
    QB[(Curriculum +<br/>question bank<br/>git)] --> SIM[simulate / ingest]
    LIVE[(graded live<br/>attempts)] --> SIM
    SIM --> VAL[validate<br/>schema, ranges,<br/>curriculum]
    VAL --> FE[features<br/>causal, per student/skill]
    FE --> FEAST[(Feast<br/>offline parquet<br/>online SQLite)]
    DVC[(DVC remote<br/>DagsHub S3)] -.versions.- SIM & FE
  end
  subgraph Train["Training (DVC / Kubeflow)"]
    FEAST --> TUNE[Optuna tune]
    TUNE --> TRAIN[train 5 candidates]
    TRAIN --> GATE{quality gate}
    GATE -- pass --> REG[MLflow registry<br/>alias champion]
    GATE -- fail --> KEEP[keep production]
  end
  subgraph Serve["Serving"]
    REG --> API[Flask API<br/>gunicorn, Docker]
    REG --> BENTO[BentoML service]
    FEAST --> API
    API --> ECS[AWS ECS Fargate<br/>ECR, S3, SSM, CloudWatch]
    API --> K8S[Kubernetes<br/>3 replicas, probes, HPA]
  end
  subgraph Ops["Monitoring and retraining"]
    API -- /metrics --> PROM[Prometheus] --> GRAF[Grafana]
    PROM --> AM[Alertmanager]
    AM -- action=retrain --> HOOK[/hooks/alertmanager/]
    HOOK --> AF[Airflow DAG]
    MON[monitor: drift, live AUC] --> PROM
    AF --> SIM
    ECS --> CW[CloudWatch logs + alarms]
  end
  API -- graded answers --> LIVE
```

## 3. Workflow: from a commit to production

```mermaid
flowchart TB
  DEV[Developer branch] --> PR[Pull request]
  PR --> CI{GitHub Actions}
  CI --> L[ruff lint]
  CI --> P[pipeline-quick:<br/>validate, features, Feast,<br/>tune, train, gate]
  CI --> T[pytest: data, features, models,<br/>API, integration, regression]
  CI --> S[bandit, pip-audit]
  CI --> C[compose, promtool, amtool,<br/>shellcheck, kubeconform]
  CI --> A[Airflow DAG import]
  L & P & T --> B[docker build + Trivy scan + smoke test]
  B --> M{merged to main and<br/>DEPLOY_ENABLED?}
  M -- yes --> APPROVE[[manual approval:<br/>GitHub environment 'production']]
  APPROVE --> ECR[push image to ECR]
  ECR --> ECS[ECS rolling deploy<br/>circuit breaker auto-rollback]
```

Any failed lint, test, gate, scan or smoke test stops the workflow, so nothing after it runs.

## 4. Automated, manual and approval steps

| Step | Type | Where |
|---|---|---|
| Lint, tests, security scans, config checks on every push and PR | Automated | `.github/workflows/ci.yml` |
| Data validation stops the pipeline on schema/range/curriculum errors | Automated | `src/data/validate.py`, DVC stage `validate` |
| Quality gate: AUC >= 0.65, +0.01 over baseline, not worse than production | Automated | `src/models/train.py`, `configs/model_params.yaml` |
| Registry alias `champion` moves only for a promoted model | Automated | `src/models/train.py` |
| Image build, Trivy scan, smoke test | Automated | CI job `build-image` |
| Deploy to AWS | **Approval gate**: a required reviewer on the `production` environment | CI job `push-and-deploy` |
| Weekly retraining | Scheduled | Airflow `masteryloop_retraining` (`@weekly`) |
| Hourly monitoring; retrain when drift or a performance drop is found | Automated trigger | Airflow `masteryloop_monitoring` |
| Retraining from an alert | Automated trigger | Alertmanager -> API `/hooks/alertmanager` -> Airflow |
| Rollback | Manual | `make rollback`, ECS previous task revision, `kubectl rollout undo` |
| Questions used in real papers | Manual review | `question_bank.allowed_statuses` (teacher approval) |

A newly trained model is never promoted blindly: it must clear the gate, and a deploy to AWS also needs
a human approval.

## 5. Experiments and model selection

All runs are in MLflow (DagsHub). Each run logs the algorithm, hyperparameters, train/test sizes,
`data_version` (DVC hash), `feature_repo_version`, `git_commit`, `curriculum_version`, metrics, training
time and the model artifact. Optuna trials are nested runs under `xgboost-tuning` (25 trials).

| Candidate | AUC | Log loss | Accuracy | Train time |
|---|---|---|---|---|
| baseline (per-skill frequency) | 0.574 | 0.684 | 0.559 | 0.02 s |
| BKT | 0.710 | 0.620 | 0.650 | 10.1 s |
| PFA | 0.709 | 0.622 | 0.643 | 0.2 s |
| XGBoost (default) | 0.730 | 0.606 | 0.662 | 0.4 s |
| **XGBoost (Optuna-tuned)** | **0.731** | **0.606** | **0.666** | 0.5 s |

The split is **by student**, so test students never appear in training. Tuned XGBoost wins on AUC,
log loss and accuracy and trains in under a second. The gain over default XGBoost is small (+0.001 AUC),
which suggests the features, not the hyperparameters, now limit accuracy. BKT and PFA stay as
interpretable comparisons that a teacher can understand.

For the mark detector, logistic regression beats the MLP: it reads more questions correctly (99.4% vs
99.0%) with no false "needs review" flags (the MLP had 4), and it is smaller and faster.

## 6. Promotion and rollback

- **Promotion:** `src/models/train.py` saves the promoted model to `models/production/mastery_model.joblib`
  (with its data version, git commit and curriculum version), keeps the old one as `previous.joblib`,
  registers a new MLflow model version and moves the `champion` alias to it. With
  `MODEL_SOURCE=mlflow`, `src/serving/model_loader.py` serves exactly the version behind `champion`.
- **Rollback, model:** `make rollback` restores `previous.joblib`; then `POST /admin/reload-models`.
  In MLflow, point `champion` back at the previous version.
- **Rollback, deployment:** ECS uses a deployment circuit breaker and rolls back automatically when new
  tasks fail their health checks; a manual rollback is `aws ecs update-service --task-definition <previous revision>`.
  On Kubernetes: `kubectl -n masteryloop rollout undo deployment masteryloop-api`.

## 7. Monitoring and retraining

| Signal | How | Alert |
|---|---|---|
| Request rate, error rate, latency, health | Prometheus metrics from `/metrics`; JSON request log | `MasteryLoopHighErrorRate` (> 5% for 5 min), `MasteryLoopHighLatency` (p95 > 2 s), `MasteryLoopApiDown` |
| Model version per prediction | `masteryloop_predictions_total{model=...}`, `masteryloop_model_info`, `model` field in every log line | n/a |
| Data quality of live data | same validation as the pipeline | `MasteryLoopLiveDataQuality` |
| Input drift | z-test on correctness rate, PSI on skill and difficulty mix | `MasteryLoopInputDrift` (`action=retrain`) |
| Performance with ground truth | live AUC once graded answers are known | `MasteryLoopLivePerformanceDrop` (AUC < 0.65, `action=retrain`) |
| Scan reading | unreadable scans | `MasteryLoopScanFailures` |
| AWS | CloudWatch log group `/ecs/masteryloop-api`; alarms on 5xx count, slow requests, ECS CPU, emailed through SNS | `masteryloop-api-5xx`, `masteryloop-api-slow`, `masteryloop-api-cpu` |

**Investigation:** Grafana shows which endpoint and which model version is affected; CloudWatch Logs
Insights finds the failing requests (`filter status >= 500`); `reports/monitoring.json` shows which drift
test fired. **Retraining:** drift and performance alerts carry `action=retrain`. Alertmanager calls the API
webhook, which triggers the Airflow retraining DAG and writes an audit line. The DAG re-ingests and
re-validates the data, retrains through Kubeflow (or DVC), and the gate decides between promoting and
keeping the current model. `make drift-demo` creates a controlled drift event for the demonstration.

## 8. Deployment

- **AWS** (`deploy/aws/setup.sh`): budget alert, private encrypted versioned S3 bucket, ECR with scan on
  push, ECS Fargate (0.5 vCPU / 1 GB, one task), CloudWatch logs (14 days) and alarms, API key in SSM
  Parameter Store, least-privilege IAM roles, GitHub OIDC (no long-lived keys), and a security group open
  only to the presenter's IP. `deploy/aws/teardown.sh` removes everything that costs money.
- **Kubernetes** (`k8s/`): Deployment with 3 replicas, readiness and liveness probes on `/health`,
  non-root and dropped capabilities, a LoadBalancer Service and an HPA. Limitation: each pod keeps its own
  live-evidence file; production needs a shared store (S3 or a database).
- **Docker Compose:** `docker-compose.yml` (development: API, MLflow, Prometheus, Alertmanager,
  Grafana, optional Airflow) and `docker-compose.prod.yml` (requires secrets, exposes only the API).

## 9. Security, privacy and ethics

- Secrets live only in `.env`, `.dvc/config.local`, GitHub secrets and SSM; all are git-ignored or outside the repo.
- Every POST needs `X-API-Key` when `MASTERYLOOP_API_KEY` is set (always on AWS). Admin reload is disabled without a key.
- Input validation: request schemas, a 12 MB upload limit, image type checks, ID format checks. Rejections are counted.
- CI scans: bandit (code), pip-audit (dependencies), Trivy (image), ECR scan on push.
- Logs hold endpoint, status, latency and model version only, never request bodies, student IDs or answers. Logs are kept for 14 days.
- Student IDs are pseudonymous; no names or schools are stored.
- In November 2026 an obfuscated script was found in `.vscode/` that ran automatically when the folder was
  opened in VS Code. It was removed (`97fb340`) and `.vscode/` is now git-ignored; every clone made before
  that commit must delete its local `.vscode/` folder. Supply-chain hygiene is now part of code review.

### Risk assessment

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| 1 | **Simulated training data does not match real students** (sim-to-real gap) | Wrong mastery estimates -> papers target the wrong skills | Drift monitoring and live-AUC alerts on real graded answers; retraining on live data through the same gate; switch to ASSISTments or pilot data before real use |
| 2 | **Misread answer sheets** (poor photos, unusual marks) | A student is marked wrong for a right answer; the profile is corrupted | Double or weak marks are flagged for teacher review instead of guessed; scan-failure alert; real pilot scans become a separate DVC-versioned test set |
| 3 | **Unfair results across groups** (schools with poor cameras or lighting, Class 9 vs Class 10, low-attempt students) | Some students systematically get worse papers | Per-class and per-attempt-band metrics (planned); `insufficient_evidence` band instead of a guess below 2 attempts (`min_attempts_for_evidence`); teachers see and can override profiles |
| 4 | **Student data exposure** | Privacy harm to minors | Pseudonymous IDs, no payload logging, private encrypted S3, API key, IP-restricted security group, 14-day log retention |
| 5 | **Leaked credentials or a compromised dependency** | Cloud bill, data theft | OIDC instead of keys, least-privilege IAM, budget alert, pip-audit, Trivy, pre-commit `detect-private-key`, review of every PR |
| 6 | **Copyright of textbook questions** | Legal | The textbook is used only for the skill map; all questions are original and marked `draft` until a teacher approves them |

### Limitations

- Mastery AUC 0.73 is moderate: good for ranking skills, not for high-stakes decisions. Profiles are advice to teachers, not grades.
- The mark detector is trained on synthetic images only.
- Short (written) answers are not graded automatically yet.
- Explainability: BKT and PFA parameters are directly interpretable; XGBoost predictions can be explained with the
  Feast features shown in `/students/<id>/features` (skill accuracy so far, accuracy of the last 3 attempts,
  unit and overall accuracy, time of the last attempt).
- Per-group metrics (per class, per attempt-count band) are a planned addition to the evaluation report.

## 10. Individual contributions

| Member | Roll no. | Main responsibilities |
|---|---|---|
| Muhammad Touseef | i248024 | Data and ML engineering: curriculum, question bank, simulation, validation, features, models, MLflow, DVC |
| Abdul Rehman | 24L-8010 | Pipelines: Feast, Optuna, Airflow, Kubeflow, monitoring, tests, CI |
| Tausif Ul Rahman | 23L-8072 | Platform: Flask API, BentoML, Docker, Compose, Kubernetes, AWS, security |

Every pull request is reviewed by another member, and all three members can run and explain every part of the system.

## 11. Evidence

Screenshots and logs are in `docs/evidence/` (see `docs/evidence/README.md` for the checklist).
Reproducibility: `docs/reproducibility.md`. Merge conflicts: `docs/merge_conflicts.md`.
