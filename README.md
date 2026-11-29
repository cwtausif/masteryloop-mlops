# MasteryLoop

**Adaptive paper generation and image-based grading for Class 9 and 10 Mathematics.**
MLOps course term project (FAST-NUCES Lahore), built to become the adaptive engine of the Glowingify app.

```
 question bank ──► paper generator ──► printed paper (QR + corner markers)
      ▲                                        │ student marks answers (circle, tick, cross, fill)
      │                                        ▼
 personalized paper ◄── mastery profile ◄── photo ──► scan checker ──► graded evidence
        (weak skills first)    (model #2)              (model #1)
```

Two trained models sit inside the loop:

| Model | Task | Candidates compared in MLflow | Current result |
|---|---|---|---|
| Mark detector | Is this answer bubble marked? Works for circles, ticks, crosses and fills on phone photos | ink threshold, logistic regression, MLP | 99.4% questions read correctly on 900 held-out synthetic questions |
| Mastery model | P(student answers the next question on skill X correctly) | frequency baseline, BKT, PFA, XGBoost | XGBoost AUC 0.730 vs baseline 0.574 (simulated data, classes 9 and 10) |

Both are promoted only if they pass a quality gate (see `configs/model_params.yaml`).

## Quick start

```bash
pip install -r requirements.txt
make pipeline        # dvc repro: simulate -> validate -> features -> train both models
make test            # 70+ tests: data, features, Feast, models, tuning, API, BentoML, monitoring, pipelines
make serve           # API on http://localhost:5000
python scripts/demo_loop.py --url http://localhost:5000 --student DEMO-01
make mlflow-ui       # compare experiments at http://localhost:5001
```

The demo script runs the whole loop: three papers, synthetic phone photos of filled sheets, grading,
the student's profile, then a personalized paper. Typical output:

```
graded P261114-9667B7: 5/15  blank=1  needs_review=0  stored=15
profile: {'developing': 2, 'insufficient_evidence': 46, 'strong': 1, 'weak': 6}
     weak  C9-U04-S04  p=0.15  Find the square root of algebraic expressions
personalized paper P261114-B4862E: {'skill_gap': 11, 'practice': 5, 'retention_check': 2, 'diagnostic': 1}
```

To grade a real photo of a printed paper: `python scripts/demo_loop.py --photo sheet.jpg --paper-id P...`

### Web page

After `make serve`, open http://localhost:5000. The landing page links to the dashboard, which needs a sign-in:
**teacher / masteryloop** by default. Set `MASTERYLOOP_USER` and `MASTERYLOOP_PASSWORD` to change it.

The dashboard (http://localhost:5000/ui) has a sidebar with:

- **Dashboard**: totals, latest results, students who need help, recent papers.
- **Papers**: make standard, board-pattern or personalized papers; download the paper and answer key as PDFs.
- **Take test**: answer the MCQs on screen. **Grade photo**: upload a photo of page 1 of a printed, filled sheet.
- **History**: every graded test, by roll number and class.
- **Students**: the class by roll number (add one, or roll numbers 1 to N at once); each student's skills, tests and papers.

Students are identified by roll number per class. A skill gets a level (weak, developing, strong) once the student has
answered 2 questions on it (`min_attempts_for_evidence` in `configs/model_params.yaml`). Personalized papers ask about
those skills first and never repeat a question the student has answered. The page starts in light mode; the sun/moon
button switches to dark.

Everything is stored in local files (no database): papers in `artifacts/papers/`, graded answers in
`data/live/attempts_live.csv`, the roster in `data/live/students.json`.

### DagsHub credentials (once per laptop)

Data and models live on DagsHub's S3-compatible storage. Your token goes in `.dvc/config.local`,
which git ignores, so it never reaches GitHub:

```bash
dvc remote modify dagshub --local access_key_id <your-dagshub-token>
dvc remote modify dagshub --local secret_access_key <your-dagshub-token>
dvc pull      # get data and models
dvc push      # after dvc repro, share new data and models
```

For MLflow on DagsHub, copy `.env.example` to `.env` and fill in the token.

Line endings are fixed to LF by `.gitattributes`, so `dvc repro` gives the same hashes on Windows,
macOS and Linux. If you cloned before this was added, files on disk may still have CRLF endings and
`dvc status` will report changed dependencies. Rewrite them once (in Git Bash, with no uncommitted changes
to those files):

```bash
git ls-files --eol | grep "w/crlf"                     # lists affected files; empty = nothing to do
files=$(git ls-files --eol | grep "w/crlf" | awk '{print $NF}')
rm $files && git checkout -- $files                    # same content, LF endings
```

## API

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | Liveness, models loaded |
| GET | `/model-info` | Model names, metrics, data version, git commit, curriculum version |
| POST | `/predict` | `{"history": [{skill_id, correct, timestamp}], "skills": [...]}` → P(correct) per skill |
| GET | `/students/<id>/profile` | Mastery profile from the student's stored, graded attempts (`?class=10`, otherwise inferred) |
| POST | `/papers` | `{"mode": "standard", "board" or "personalized", "class": 9 or 10, "student_id", "units", "n_mcq", "n_short"}` |
| GET | `/papers/<id>/paper.pdf`, `/answer_key.pdf`, `/layout` | Downloads and bubble positions |
| POST | `/grade` | Multipart: `image`, `paper_id`, optional `student_id` → marks read, graded, stored |
| GET | `/` | Landing page |
| GET/POST | `/login`, GET `/logout` | Static sign-in for the dashboard |
| GET | `/ui` | Dashboard (needs sign-in) |
| GET, POST | `/students` | Students by roll number (`?class=`); POST adds to the roster `{"student_id", "name", "class"}` |
| DELETE | `/students/<class>/<roll>` | Remove a student from the roster (their graded answers are kept) |
| GET | `/history` | Graded tests, newest first (`?student_id=`, `?class=`) |
| GET | `/curriculum` | Units and skills for a class (`?class=9`) |
| GET | `/papers` | Recent papers (`?student_id=`, `?limit=`) |
| GET | `/papers/<id>/questions` | Questions and options without answers, for taking the test on screen |
| POST | `/papers/<id>/submit` | `{"answers": {"Q1": "A"}, "student_id"}` → graded and stored like a scan |
| GET | `/metrics` | Prometheus metrics (requests, latency, graded questions, scan failures) |

Set `MASTERYLOOP_API_KEY` to require an `X-API-Key` header on POST requests.

## Feature store (Feast)

`feature_store/feature_repo` defines three feature views over the student's running state after every
attempt: `student_skill_stats` (student + skill), `student_stats` (student) and `student_unit_stats`
(student + unit), grouped in the feature service `mastery_model_v1`. Sources are parquet files written
by the `features` stage; the online store is SQLite locally (Redis or DynamoDB in production, only
`feature_store.yaml` changes).

```bash
python -m feature_store.materialize      # feast apply + load latest values into the online store
curl "localhost:5000/students/S0001/features?class=10&skills=C10-U01-S01"
curl -X POST localhost:5000/predict -H "Content-Type: application/json" \
     -d '{"student_id": "S0001", "class": 10, "skills": ["C10-U01-S01"]}'
```

`tests/test_feature_store.py` proves there is no training-serving skew: point-in-time features from
the offline store equal the training features exactly, and online values equal what the model computes
from the student's full history. Every MLflow run records `feature_repo_version` and `data_version`.

## Hyperparameter tuning

`python -m src.models.tune` (DVC stage `tune`) runs an Optuna search for XGBoost on the training
students only, logging each trial as a nested MLflow run under `xgboost-tuning`. The best parameters
become the candidate `xgboost_tuned`, which must pass the same quality gate as every other model.

## Local stack (Docker Compose)

```bash
dvc repro                       # models + feature store must exist first
docker compose up -d --build    # or: make stack-up
```

| Service | URL | What to show |
|---|---|---|
| API | http://localhost:5000/health | the loop, `/metrics` |
| MLflow | http://localhost:5001 | set `MLFLOW_TRACKING_URI=http://localhost:5001` before training to log here |
| Prometheus | http://localhost:9090/alerts | alert rules and their state |
| Alertmanager | http://localhost:9093 | routed alerts |
| Grafana | http://localhost:3000 (admin / masteryloop) | dashboard "MasteryLoop service and model" |

The passwords above are development defaults. For a production-like run, `docker-compose.prod.yml` requires
an API key and a Grafana password and keeps MLflow, Prometheus, Alertmanager and Grafana on 127.0.0.1:

```bash
MASTERYLOOP_API_KEY=... GRAFANA_PASSWORD=... make stack-prod
```

**Docker Hub.** The images are published as `tauseeftausee/masteryloop-api` and `tauseeftausee/masteryloop-ml`
(tags: `latest` and the git commit). On Windows, `scripts/docker_hub.ps1` builds, pushes, runs the DVC pipeline
inside the ML image, and starts the stack from the published API image (after `docker login`):

```powershell
.\scripts\docker_hub.ps1 -User <dockerhub-user> -Action build      # or push / pipeline / stack / all
```

To run the stack from Docker Hub without building: `API_IMAGE=tauseeftausee/masteryloop-api:latest docker compose up -d --no-build`.

## Kubernetes (Docker Desktop)

Enable it in Docker Desktop: Settings, Kubernetes, Enable Kubernetes. Then:

```bash
docker build -f docker/Dockerfile -t masteryloop-api:local .
kubectl apply -f k8s/namespace.yaml -f k8s/api-deployment.yaml -f k8s/api-service.yaml
kubectl -n masteryloop get pods -w                       # 3 replicas become Ready after the probe passes
curl http://localhost:8080/health                       # Service load-balances across the pods
kubectl -n masteryloop scale deployment masteryloop-api --replicas=5
kubectl -n masteryloop delete pod <one-pod-name>        # self-healing: a replacement starts
kubectl -n masteryloop rollout undo deployment masteryloop-api   # roll back to the previous image
```

The readiness probe keeps traffic away from a pod until its models are loaded; the liveness probe
restarts a pod that stops answering. `k8s/api-hpa.yaml` adds CPU autoscaling (needs metrics-server).
Limitation: each pod keeps its own copy of graded evidence; in production that log moves to a shared
database or S3.

## Monitoring, alerts and retraining

```
graded answers -> monitor (drift + live AUC) -> /metrics -> Prometheus rule fires
     -> Alertmanager (action=retrain) -> API /hooks/alertmanager -> Airflow retraining DAG
     -> pipeline retrains -> quality gate decides -> promote or keep current model
```

- `python -m src.monitoring.monitor` compares graded live attempts with the training data: data quality,
  correctness rate (z-test), skill and difficulty mix (PSI), and the production model's AUC on the live
  answers. Output: `reports/monitoring.json`, exported by `/metrics`.
- Alert rules (`monitoring/prometheus/alerts.yml`): API down, error rate above 5%, p95 latency above 2 s,
  unreadable scans, input drift, live AUC below 0.65, live data failing validation. Each has a runbook line.
- Drift and performance alerts carry `action=retrain`; Alertmanager sends them to `/hooks/alertmanager`,
  which triggers Airflow when `AIRFLOW_URL` is set and always writes an audit line to
  `data/live/retrain_requests.jsonl`.
- Demo: `make drift-demo` writes a weaker simulated cohort as live data and runs the monitor; within a
  minute Prometheus shows `MasteryLoopInputDrift` firing.

## Orchestration: Airflow and Kubeflow

**Airflow** (`pipelines/airflow/dags/masteryloop_dags.py`) schedules and decides; **Kubeflow** runs the
ML graph in containers. Both call the same step code (`src/pipeline/steps.py`) that the tests cover.

| DAG | Schedule | Flow |
|---|---|---|
| `masteryloop_retraining` | weekly, or triggered by an alert / the monitoring DAG | ingest, validate, then Kubeflow (if Variable `KFP_HOST` is set) or DVC; quality gate branch: promote + reload API, or keep the current model; monitor |
| `masteryloop_monitoring` | hourly | monitor; if retraining is recommended, trigger `masteryloop_retraining` |

Every task has retries with backoff and a timeout. Start Airflow with the rest of the stack:

```bash
docker compose --profile airflow up -d --build      # http://localhost:8080  admin / masteryloop
```

**Kubeflow Pipelines** (`pipelines/kubeflow/`): `preprocess -> tune -> train_and_evaluate -> publish_model`,
where publishing only runs if the candidate passed the gate (`dsl.If`). Components run the ML image
`docker/Dockerfile.ml`.

```bash
python pipelines/kubeflow/pipeline_definition.py           # compile -> compiled_pipeline.yaml
docker build -f docker/Dockerfile.ml -t masteryloop-ml:local .
python pipelines/kubeflow/run_local.py                     # run locally in Docker (no cluster needed)
python pipelines/kubeflow/submit.py --host http://localhost:8888 --wait   # on a KFP cluster
```

For a real KFP cluster on Docker Desktop Kubernetes, follow the standalone install
(`kubectl apply -k "github.com/kubeflow/pipelines/manifests/kustomize/cluster-scoped-resources?ref=2.4.0"`, then
`env/platform-agnostic`), port-forward `ml-pipeline-ui` to 8888, and set the Airflow Variable `KFP_HOST`.
Give Docker Desktop at least 8 GB of memory for this.

## BentoML serving path

The Flask API is the main service; `src/serving/bentoml_service.py` packages the mastery model a second
way, as a versioned Bento. `src/serving/model_loader.py` picks the model: the promoted file by default,
or with `MODEL_SOURCE=mlflow` the MLflow registry version that carries the alias `champion` (the alias
moves only when the quality gate promotes a model).

```bash
bentoml serve src.serving.bentoml_service:MasteryService        # http://localhost:3000, /readyz
curl -X POST localhost:3000/predict -H "Content-Type: application/json" \
     -d '{"skills": ["C10-U02-S05"], "history": [{"skill_id": "C10-U02-S05", "correct": 0}]}'
bentoml build && bentoml containerize masteryloop_mastery:latest
```

## Security

| Area | What is in place |
|---|---|
| Secrets | DagsHub and AWS credentials only in `.dvc/config.local`, `.env`, GitHub secrets or SSM; never in git |
| API access | `MASTERYLOOP_API_KEY` protects every POST; admin reload is disabled without it |
| Input validation | size-limited uploads, image type check, schema checks on every request; rejections are counted |
| Containers | non-root user, no privilege escalation, dropped capabilities (k8s), health checks |
| CI scanning | bandit on our code; pip-audit on production dependencies (blocking) and dev dependencies (report); Trivy blocks images with fixable critical CVEs |
| Data | pseudonymous student IDs only; invalid live rows never reach training |

## How the scan checker handles any kind of mark

Because MasteryLoop prints the paper, it knows exactly where every bubble is:

1. Four ArUco corner markers straighten a tilted phone photo (homography).
2. The QR code identifies the paper.
3. The blank printed sheet is subtracted, so only the student's ink is left.
4. A classifier scores the ink around each bubble (marked or not).
5. One mark gives the answer. None means blank. Two marks, or a weak second mark, are flagged for the teacher instead of guessing.

Training data is synthetic (rendered sheets with drawn marks plus perspective, shadows, blur, noise and
JPEG artefacts), so ground truth is exact. Real scans from pilot schools should become a separate,
versioned test set.

## Data

- **Curriculum:** one skill map per class, from each textbook's learning outcomes. Every question and attempt
  carries `curriculum_version`.
  - Class 9: `data/curriculum/class9_curriculum.csv`, 55 skills, 13 units (PCTB, National Curriculum 2023, 2025-26)
  - Class 10: `data/curriculum/class10_curriculum.csv`, 64 skills, 12 units (PECTAA, National Curriculum 2023, experimental edition 2026)
- **Question banks:** all questions are drafts that a teacher must approve before real use
  (set `allowed_statuses: ["approved"]` in production).
  - Class 9: 121 questions. Board-paper questions from the old syllabus are kept but marked `out_of_syllabus`.
  - Class 10: 125 original questions (102 MCQ, 23 short), every skill covered, 86 answers verified by computation.
- **Board papers:** `mode: "board"` follows the official Grade 10 pairing scheme (textbook p. 242): one MCQ each
  from units 1-8 and 10, two each from units 9, 11 and 12, and short questions from each group of units.
- **Attempts:** simulated for now (`src/data/simulate.py`) with known per-skill learning parameters, so the
  pipeline runs end to end and drift can be created on purpose. To use ASSISTments 2009-10, put
  `skill_builder_data.csv` in `data/raw/` and set `data.source: assistments`.
- **Live evidence:** every graded scan appends rows to `data/live/attempts_live.csv`. This feeds profiles,
  monitoring and retraining.
- The textbook's copyright page restricts using it "for preparation of test papers". Use the book for the
  skill map and write original questions against the learning outcomes.

## Governance

- Train/test split is **by student**, so test students are never seen in training.
- Promotion needs: AUC ≥ 0.65, at least +0.01 over baseline, and no worse than the current production model.
- Every production model stores its data version, git commit and curriculum version (`/model-info`).
- Promoted models are registered in the MLflow Model Registry with the alias `champion`.
- `make rollback` restores the previous production model.

## AWS deployment

Services: ECR (images, scanned on push), ECS Fargate (API, 0.5 vCPU / 1 GB, one task), S3 (models, private,
encrypted, versioned), CloudWatch (logs for 14 days; alarms on 5xx errors, slow requests and CPU, emailed
through SNS), SSM Parameter Store (API key), IAM (least-privilege task roles and a GitHub OIDC deploy role),
AWS Budgets (alert at 80% of the monthly limit).

```bash
# once, from WSL/Ubuntu or Git Bash, with the AWS CLI logged in (aws configure) and Docker running
BUDGET_EMAIL=you@example.com bash deploy/aws/setup.sh       # prints the endpoint and the GitHub settings
bash deploy/aws/endpoint.sh                                 # endpoint of the running task + /health
curl -X POST http://<ip>:5000/predict -H "X-API-Key: <key>" -H "Content-Type: application/json" \
     -d '{"history":[{"skill_id":"C9-U05-S01","correct":1}],"skills":["C9-U05-S01"]}'
```

After that, every merge to `main` deploys through GitHub Actions once a reviewer approves the
`production` environment. ECS rolls back automatically if new tasks fail their health checks.
The endpoint accepts traffic only from the IP that ran `setup.sh` (security group) and POSTs need the
API key from SSM. **Cleanup:** `bash deploy/aws/teardown.sh` (add `--all` to also delete the bucket, roles
and key).

## Environment variables

Names only; values live in `.env`, `.dvc/config.local`, GitHub secrets or SSM, never in git.

| Name | Used by | Purpose |
|---|---|---|
| `MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_USERNAME`, `MLFLOW_TRACKING_PASSWORD` | training | log runs to DagsHub MLflow |
| `MASTERYLOOP_API_KEY` | API, Airflow | required `X-API-Key` on POST requests |
| `MODEL_SOURCE`, `MODEL_ALIAS` | API, BentoML | `local` (default) or `mlflow` + registry alias (`champion`) |
| `LOG_LEVEL` | API | request log level (default `INFO`) |
| `AIRFLOW_URL`, `AIRFLOW_USER`, `AIRFLOW_PASSWORD` | API alert webhook | trigger the retraining DAG |
| `KFP_HOST` | Airflow | run training on Kubeflow instead of DVC |
| `MODEL_BUCKET` | Kubeflow publish step | upload promoted models to S3 |
| `GRAFANA_PASSWORD` | Compose | Grafana admin password |
| `AWS_REGION`, `BUDGET_EMAIL`, `BUDGET_USD`, `GITHUB_REPO` | `deploy/aws/setup.sh` | AWS setup |
| GitHub secrets `AWS_ROLE_ARN`, `DAGSHUB_TOKEN`; variables `AWS_REGION`, `DEPLOY_ENABLED` | CI/CD | deploy to AWS |

## Cleanup

```bash
bash deploy/aws/teardown.sh          # AWS: everything billable
make stack-down                      # Compose stack (add -v to docker compose down to drop volumes)
make k8s-down                        # Kubernetes namespace
```

## Project structure

```
configs/              pipeline and model settings, quality gates
data/                 curriculum, question bank (git); raw/processed (DVC)
src/data/             simulate, ingest (base + live), ASSISTments loader, validation
src/features/         causal features, Feast source tables, online feature lookup
src/models/           baseline, BKT, PFA, XGBoost; Optuna tuning; training, gating, registry, rollback
src/papers/           question bank, generator (standard, board, personalized), PDF renderer
src/grading/          scan checker (OMR), synthetic sheets, mark detector training
src/serving/          Flask API, BentoML service, model loader (file or MLflow registry)
src/monitoring/       drift + live performance monitor, alert-to-Airflow retrain trigger
src/pipeline/         step functions shared by Airflow, Kubeflow and tests
feature_store/        Feast repo (entities, feature views, feature service) + materialize
pipelines/airflow/    retraining and monitoring DAGs, Airflow image
pipelines/kubeflow/   KFP components, pipeline definition, compiled YAML, submit/run scripts
monitoring/           Prometheus config + alert rules, Alertmanager, Grafana provisioning + dashboard
k8s/                  namespace, Deployment (probes), Service, HPA
docker/               API image, ML image for KFP pods
deploy/aws/           setup, endpoint, teardown scripts; IAM policies; ECS task definition
tests/                pytest suite
docs/                 reproducibility, merge conflicts, evidence
.github/workflows/    CI/CD: lint, pipeline, tests, security, config checks, image scan, ECR push, ECS deploy
dvc.yaml              reproducible pipeline
REPORT.md             architecture, results, risks, contributions
```

## Status against the course rubric

| Area | Status |
|---|---|
| Git, DVC pipeline on DagsHub, reproducibility and merge-conflict docs | Done (`docs/`) |
| MLflow tracking, Optuna tuning, Model Registry (`champion`) | Done |
| Feast feature store (offline + online, skew tests) | Done |
| Airflow DAGs (retries, branching, schedule, alert trigger) + Kubeflow pipeline | Done |
| Tests, CI quality gates, bandit, pip-audit, Trivy | Done |
| Flask API, BentoML, Docker, Compose (dev + prod) | Done |
| AWS: ECR, ECS Fargate, S3, CloudWatch logs + alarms, SSM, budget | Scripts done; run `setup.sh` for the demo |
| Kubernetes: replicas, probes, HPA, rollback | Done |
| Prometheus, Grafana, Alertmanager, drift monitor, alert-driven retraining | Done |
| Evidence screenshots | In progress (`docs/evidence/README.md`) |
| Written-answer grading (vision LLM + rubric, teacher review) | Future work |

## Team

| Role | Owner |
|---|---|
| Data and ML engineering | Muhammad Tauseef |
| Model and pipeline (MLflow, orchestration, monitoring) |Abdul Rehman|
| Platform (Docker, CI/CD, AWS, Kubernetes) | Tauseef Ur Rehman |

Everyone must be able to explain the whole loop at the demo.
