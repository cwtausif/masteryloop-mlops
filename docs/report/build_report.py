"""Build the final technical report (HTML -> PDF with headless Chromium).

    python docs/report/build_report.py            # writes docs/report/MasteryLoop_Report.html
    node docs/report/to_pdf.mjs                   # renders docs/report/MasteryLoop_Report.pdf
"""
from __future__ import annotations

import html
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EV = "../evidence"  # images are referenced relative to docs/report/

LIVE = "http://3.6.252.236"
GITHUB = "https://github.com/cwtausif/masteryloop-mlops"
DAGSHUB = "https://dagshub.com/cwtausif/masteryloop"
MLFLOW = "https://dagshub.com/cwtausif/masteryloop.mlflow"
DOCKERHUB = "https://hub.docker.com/r/tausifharaj/masteryloop-api"
ORIGINAL = "https://github.com/TauseefTausee/masteryloop1"


def table(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    th = "".join(f"<th>{h}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'


def fig(name: str, caption: str, wide: bool = True) -> str:
    return (f'<figure class="{"wide" if wide else "half"}"><img src="{EV}/{name}" alt="{html.escape(caption)}">'
            f"<figcaption>{caption}</figcaption></figure>")


def link(url: str, text: str | None = None) -> str:
    return f'<a href="{url}">{text or url}</a>'


def boxes(rows: list[tuple[str, list[str]]]) -> str:
    """A simple left-to-right layered diagram: each row is (layer title, [boxes])."""
    out = []
    for title, items in rows:
        cells = '<span class="arr">→</span>'.join(f'<span class="box">{i}</span>' for i in items)
        out.append(f'<div class="lane"><div class="lane-t">{title}</div><div class="lane-b">{cells}</div></div>')
    return '<div class="diagram">' + "".join(out) + "</div>"


CSS = """
@page { size: A4; margin: 16mm 15mm 18mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #14213D; font-size: 10.2pt; line-height: 1.5; }
h1 { font-size: 26pt; margin: 0 0 4mm; letter-spacing: -0.5px; }
h2 { font-size: 15pt; margin: 9mm 0 3mm; padding-bottom: 1.5mm; border-bottom: 2px solid #2457C5; break-after: avoid; }
h3 { font-size: 11.5pt; margin: 5mm 0 2mm; break-after: avoid; color: #2457C5; }
p { margin: 0 0 2.5mm; }
a { color: #2457C5; text-decoration: none; }
code { font-family: 'SF Mono', Menlo, Consolas, monospace; font-size: 8.8pt; background: #EEF2FA; padding: 0 3px; border-radius: 3px; }
table { width: 100%; border-collapse: collapse; margin: 2mm 0 4mm; font-size: 9pt; break-inside: auto; }
th { text-align: left; background: #14213D; color: #fff; padding: 4px 6px; font-weight: 600; }
td { padding: 4px 6px; border-bottom: 1px solid #DDE3EE; vertical-align: top; }
tr { break-inside: avoid; }
tbody tr:nth-child(even) td { background: #F6F8FC; }
.cover { height: 250mm; display: flex; flex-direction: column; justify-content: center; break-after: page; }
.cover .kicker { color: #2457C5; font-weight: 700; letter-spacing: 2px; font-size: 10pt; }
.cover .sub { font-size: 13pt; color: #4A5568; max-width: 150mm; margin-bottom: 10mm; }
.cover table td:first-child { width: 42mm; font-weight: 600; }
.note { background: #FFF6E0; border-left: 4px solid #D9A400; padding: 3mm 4mm; margin: 3mm 0; font-size: 9.4pt; }
.ok { background: #E8F6EC; border-left: 4px solid #1F8A46; padding: 3mm 4mm; margin: 3mm 0; font-size: 9.4pt; }
figure { margin: 3mm 0 5mm; break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 112mm; border: 1px solid #DDE3EE; border-radius: 4px; }
figure.half { display: inline-block; width: 49%; vertical-align: top; }
figure.half img { max-height: 70mm; }
figcaption { font-size: 8.6pt; color: #5A6677; margin-top: 1.5mm; text-align: left; }
.diagram { border: 1px solid #DDE3EE; border-radius: 6px; padding: 3mm; margin: 3mm 0 5mm; break-inside: avoid; }
.lane { display: flex; align-items: center; gap: 3mm; padding: 1.6mm 0; border-bottom: 1px dashed #DDE3EE; }
.lane:last-child { border-bottom: 0; }
.lane-t { width: 30mm; flex: 0 0 30mm; font-weight: 700; color: #2457C5; font-size: 8.6pt; text-transform: uppercase; letter-spacing: .5px; }
.lane-b { display: flex; flex-wrap: wrap; align-items: center; gap: 1.4mm; }
.box { background: #EEF2FA; border: 1px solid #C9D5EE; border-radius: 4px; padding: 1.2mm 2.2mm; font-size: 8.6pt; }
.arr { color: #2457C5; font-weight: 700; }
.toc li { margin: 0.6mm 0; }
.small { font-size: 8.8pt; color: #5A6677; }
"""


def build() -> str:
    s = []
    s.append(f"""<div class="cover">
<div class="kicker">MLOPS COURSE PROJECT · FAST-NUCES LAHORE · AUTUMN 2026</div>
<h1>MasteryLoop</h1>
<div class="sub">Adaptive paper generation and photo grading for Class 9 and 10 Mathematics — an end-to-end,
reproducible, tested, deployed and monitored ML system.</div>
{table(["Item", "Link / value"], [
    ["Team", "Muhammad Touseef (i248024) · Tausif Ul Rahman (23L-8072) · Abdul Rehman (24L-8010)"],
    ["Live application (AWS)", link(LIVE) + " — dashboard " + link(LIVE + "/ui", "/ui") + ", API docs " + link(LIVE + "/docs", "/docs")],
    ["GitHub repository", link(GITHUB)],
    ["CI/CD runs", link(GITHUB + "/actions")],
    ["DagsHub (DVC data + MLflow)", link(DAGSHUB)],
    ["MLflow tracking server", link(MLFLOW)],
    ["Container image", link(DOCKERHUB, "Docker Hub tausifharaj/masteryloop-api") + " · Amazon ECR <code>masteryloop-api</code>"],
    ["Original team repository (PR history)", link(ORIGINAL)],
    ["Evidence", "<code>docs/evidence/</code> in the repository (screenshots + raw logs)"],
])}
<p class="small">Environment variable names (never values) are listed in the README section “Environment variables”.
No secrets are stored in the repository.</p>
</div>""")

    s.append("""<h2>Contents</h2><ol class="toc">
<li>Problem, data and models</li><li>Architecture and workflow</li><li>Version control, DVC, DagsHub and reproducibility</li>
<li>Experiment tracking, tuning, evaluation and model registry</li><li>Feature store (Feast)</li>
<li>Orchestration: Airflow and Kubeflow</li><li>Automated testing and CI/CD</li><li>Containers and serving (Flask, BentoML)</li>
<li>AWS deployment</li><li>Kubernetes</li><li>Monitoring, drift and retraining</li><li>Security, privacy and ethics</li>
<li>Automated vs manual steps</li><li>Limitations and known issues</li><li>Individual contributions</li><li>Requirement checklist</li></ol>""")

    # 1
    s.append("<h2>1. Problem, data and models</h2>")
    s.append("""<p>Class 9 and 10 Mathematics students in Punjab sit fixed papers that ignore what each of them already knows,
and hand-marking is too slow for per-skill feedback. MasteryLoop closes the loop between testing and teaching:
it generates a printed paper (standard, board pattern or personalized) from a curriculum-mapped question bank;
a teacher photographs the filled sheet and a <b>mark detector</b> reads every bubble; graded answers update the
student's <b>mastery model</b> (probability of answering the next question on each skill correctly); the next paper
targets the weakest skills and never repeats an answered question.</p>""")
    s.append(table(["Model", "Task", "Candidates compared", "Selected", "Held-out result"], [
        ["Mastery model", "P(correct on next question) per skill", "frequency baseline, BKT, PFA, XGBoost, Optuna-tuned XGBoost", "<code>xgboost_tuned</code>", "AUC <b>0.731</b> vs baseline 0.574"],
        ["Mark detector", "Is this answer bubble marked?", "ink threshold, logistic regression, MLP", "<code>logreg</code>", "<b>99.6%</b> of 900 questions read correctly, 0 false review flags"],
    ]))
    s.append("""<p><b>Data.</b> Curriculum: 119 skills (55 Class 9, 64 Class 10) from the textbooks' learning outcomes. Question bank:
246 original questions, all <code>draft</code> until a teacher approves them. Student attempts are simulated with known
per-skill learning parameters (1,000 students, 59,452 attempts), so ground truth is known and drift can be created on
purpose; an ASSISTments 2009-10 loader is in place. Answer-sheet images are synthetic phone photos (perspective,
shadows, blur, JPEG noise). <b>Modular code</b>: <code>src/data</code>, <code>src/features</code>, <code>src/models</code>,
<code>src/grading</code>, <code>src/papers</code>, <code>src/serving</code>, <code>src/monitoring</code>, <code>src/pipeline</code>;
configuration in <code>configs/</code>; dependencies in <code>requirements*.txt</code>.</p>""")

    # 2
    s.append("<h2>2. Architecture and workflow</h2><h3>Architecture</h3>")
    s.append(boxes([
        ("Data", ["Curriculum + question bank (git)", "simulate / ingest (+ live graded answers)", "validate", "features", "Feast offline/online", "DVC → DagsHub S3"]),
        ("Training", ["Optuna tuning (25 trials)", "5 candidates", "quality gate", "MLflow registry · alias <b>champion</b>", "fail → keep production"]),
        ("Orchestration", ["Airflow: weekly + hourly + alert-triggered", "Kubeflow: preprocess → tune → train/evaluate → publish (if promoted)"]),
        ("CI/CD", ["GitHub PR / push", "lint · pipeline · 90 tests · security · config", "Docker build + Trivy + smoke", "approval (production)", "ECR", "EC2 via SSM, auto-rollback"]),
        ("Serving", ["Flask + gunicorn (Docker)", "teacher dashboard, REST API, Swagger", "BentoML service", "Kubernetes 3 replicas + HPA"]),
        ("Operations", ["/metrics → Prometheus → Grafana", "Alertmanager → API webhook → Airflow retrain", "CloudWatch logs + alarms → SNS email", "budget alert"]),
    ]))
    s.append("<h3>Live deployment (AWS)</h3>")
    s.append(boxes([
        ("Users", ["Teacher browser", "Other apps (API key)", "Swagger / Postman"]),
        ("AWS ap-south-1", ["Elastic IP 3.6.252.236", "Security group: HTTP 80 only", "EC2 t4g.small (Docker, systemd)"]),
        ("Container", ["Web UI + sign-in", "REST API", "paper generator", "photo grading", "mastery model", "/metrics"]),
        ("Storage", ["instance disk volume (papers, graded answers, roster, hashed keys)", "S3: model artifacts per release", "CloudWatch Logs"]),
    ]))
    s.append(fig("ci-deploying.png", "CI/CD run #4: all quality gates green; the deploy job starts only after manual approval of the <code>production</code> environment."))

    # 3
    s.append("<h2>3. Version control, DVC, DagsHub and reproducibility</h2>")
    s.append(f"""<p>Code is in {link(GITHUB, 'GitHub')} with a meaningful history (41 commits), feature branches and pull requests
(team PR #1 in the {link(ORIGINAL, 'original team repository')}; PR #1 in this repository, merged after green CI).
The DVC pipeline (<code>dvc.yaml</code>: simulate → ingest → validate → features → feast → tune → train_mastery,
plus mark_data → train_marks) tracks datasets, features and models; <code>dvc.lock</code> records every hash.
The default DVC remote is DagsHub storage ({link(DAGSHUB)}); credentials live only in the git-ignored
<code>.dvc/config.local</code>. Every MLflow run records <code>data_version</code> (DVC hash), <code>git_commit</code> and
<code>feature_repo_version</code>. Merge conflicts, including <code>dvc.lock</code>/<code>.dvc</code> files, are documented in
<code>docs/merge_conflicts.md</code>; the recovery procedure is in <code>docs/reproducibility.md</code>.</p>""")
    s.append(fig("reproducibility.png", "Reproducibility: <code>dvc pull</code> restores the data and models of the current commit; hashes match <code>dvc.lock</code> (features hash = the <code>data_version</code> reported by the live API)."))
    s.append('<p class="note"><b>Honest note.</b> For one older commit (8a3fc6b) five cache files had never been pushed to the remote, so that exact version could not be pulled; '
             "re-running <code>dvc repro</code> regenerated the raw data byte-for-byte, but features and models differed slightly because library versions changed. "
             "From now on every pipeline output is pushed (<code>dvc push</code>), which the current commit demonstrates.</p>")

    # 4
    s.append("<h2>4. Experiment tracking, tuning, evaluation and model registry</h2>")
    s.append(f"""<p>All runs are logged to MLflow on DagsHub ({link(MLFLOW)}): algorithm, hyperparameters, train/test sizes,
<code>data_version</code>, <code>feature_repo_version</code>, <code>git_commit</code>, <code>curriculum_version</code>, metrics, training time
and the model artifact. Optuna (TPE, 25 trials, tuned on training students only) logs each trial as a nested run under
<code>xgboost-tuning</code>. The split is <b>by student</b>, so test students never appear in training.</p>""")
    s.append(table(["Candidate", "AUC", "Log loss", "Accuracy"], [
        ["Frequency baseline", "0.574", "0.684", "0.559"], ["BKT", "0.710", "0.620", "0.650"], ["PFA", "0.709", "0.622", "0.643"],
        ["XGBoost (default)", "0.730", "0.606", "0.662"], ["<b>XGBoost (Optuna-tuned) — selected</b>", "<b>0.731</b>", "<b>0.606</b>", "<b>0.666</b>"]]))
    s.append("""<p><b>Justification.</b> Tuned XGBoost wins on all three metrics and trains in under a second; the gain over default XGBoost
is small, which suggests the features now limit accuracy. BKT and PFA stay as interpretable comparisons. For the mark detector,
logistic regression (99.6% questions correct, 0 false flags) beats the MLP (98.8%, 3 false flags) and is smaller and faster.</p>
<p><b>Quality gate</b> (<code>configs/model_params.yaml</code>, <code>src/models/train.py</code>): AUC ≥ 0.65, at least +0.01 over the
baseline, and not worse than the production model; mark detector ≥ 97%. A model that fails is never promoted.
<b>Registry:</b> a promoted model becomes a new version of <code>masteryloop-mastery</code> and the alias <code>champion</code> moves to it
(currently v1 = champion on DagsHub); with <code>MODEL_SOURCE=mlflow</code> the API serves exactly that version.</p>""")
    s.append(fig("mlflow-local.png", "MLflow comparison of the five mastery-model candidates with their data and code versions."))

    # 5
    s.append("<h2>5. Feature store (Feast)</h2>")
    s.append("""<p><code>feature_store/feature_repo</code> defines entities (student, skill, unit), three feature views
(<code>student_skill_stats</code>, <code>student_stats</code>, <code>student_unit_stats</code>) and the feature service
<code>mastery_model_v1</code>. The offline store is Parquet (written by the DVC <code>features</code> stage); the online store is
SQLite locally (Redis or DynamoDB in production by changing only <code>feature_store.yaml</code>). <code>python -m feature_store.materialize</code>
loads the latest values online; the API serves them at <code>GET /students/&lt;id&gt;/features</code>.
<code>tests/test_feature_store.py</code> proves there is no training–serving skew: point-in-time offline features equal the training
features exactly, online values equal the full-history computation, and unknown students get neutral defaults.</p>""")

    # 6
    s.append("<h2>6. Orchestration: Airflow and Kubeflow</h2>")
    s.append("""<p><b>Airflow</b> (<code>pipelines/airflow/dags</code>): <code>masteryloop_retraining</code> (weekly, also triggered by alerts):
ingest → validate → train (Kubeflow when <code>KFP_HOST</code> is set, otherwise DVC) → quality-gate branch → promote and reload the API,
or keep the current model → monitor. Retries 2 with back-off, 1 h timeout. <code>masteryloop_monitoring</code> runs hourly and triggers
retraining on drift. <b>Kubeflow</b> (<code>pipelines/kubeflow</code>): components preprocess → tune → train_and_evaluate →
publish_model, where publish runs only inside <code>dsl.If(promoted == 'true')</code>; outputs (features, tuned parameters, model, metrics)
are typed artifacts passed between components.</p>""")
    s.append(fig("airflow-retraining.png", "Airflow retraining run triggered by the drift alert: validation, training, gate and the branch taken.", wide=True))
    s.append(fig("airflow-retry.png", "Airflow retry: attempt 1 failed, attempt 2 succeeded.", wide=False))
    s.append(fig("airflow-gate-fail.png", "Real gate decision: candidate not better than production → <code>keep_current_model</code>; promotion skipped.", wide=False))
    s.append(fig("kfp-run.png", "Kubeflow pipeline executed locally: components run in containers and pass artifacts to the next stage."))

    # 7
    s.append("<h2>7. Automated testing and CI/CD</h2>")
    s.append(table(["Test category", "Where (90 pytest tests)"], [
        ["Unit", "<code>test_features.py</code>, <code>test_papers.py</code>, <code>test_grading.py</code>"],
        ["Data", "<code>test_data.py</code>, <code>test_ingest.py</code>: schema, nulls, ranges, curriculum IDs"],
        ["Model / regression", "<code>test_models.py</code>, <code>test_tuning.py</code>: valid outputs, quality gate, production model passed the gate"],
        ["API", "<code>test_api.py</code>: valid requests, malformed input (400/422), auth, class sets, QR grading, docs"],
        ["Integration", "<code>test_pipelines.py</code>, <code>test_feature_store.py</code>, <code>test_bentoml.py</code>, full paper → grade → profile loop"],
    ]))
    s.append("""<p><b>Workflow</b> (<code>.github/workflows/ci.yml</code>, on push to <code>main</code>, every pull request and manual dispatch):
(1) ruff lint, quick DVC pipeline with the quality gate, pytest; (2) config checks (Compose, promtool, amtool, shellcheck, kubeconform);
(3) security: bandit and pip-audit; (4) Airflow DAG import; (5) Docker build, Trivy scan (fixable critical CVEs block), smoke test;
(6) <b>deploy</b> — only on <code>main</code>, only after a reviewer approves the <code>production</code> environment: OIDC login to AWS
(no stored keys), arm64 image pushed to <b>Amazon ECR</b>, model artifacts to <b>S3</b>, deploy to EC2 through Systems Manager, public
smoke test. A failure in any job stops everything after it. <code>rollback.yml</code> redeploys any earlier ECR tag.</p>
<p class="ok"><b>Verified end to end.</b> Run #8 (merge of PR #2) passed every gate, waited for approval, logged in to AWS through OIDC,
pushed the arm64 image to ECR, stored the model artifacts in S3 and deployed to EC2 over Systems Manager; the live
<code>/model-info</code> then reported git commit <code>46daf74</code>, the commit that was deployed. Students and results on the server were kept.
Run #12 then deployed again with the DVC-versioned models pulled from DagsHub (mark detector <code>logreg</code>,
mastery <code>xgboost_tuned</code>, AUC 0.731), so production serves exactly the promoted models.</p>""")
    s.append(fig("ci-approval.png", "Approval gate: the deploy waits for a required reviewer on <code>production</code>.", wide=False))
    s.append(fig("ci-approval-email.png", "GitHub notifies the reviewer that production is waiting for review.", wide=False))
    s.append(fig("ci-deploy-success.png", "Run #8: lint, tests, security, image build and the approved deploy to ECR and EC2 all succeeded."))
    s.append(fig("ci-run12-dagshub-models.png", "Run #12: second successful deploy, now shipping the promoted models from DagsHub (17m 14s)."))
    s.append(fig("tests.png", "Full test suite: 90 passed."))

    # 8
    s.append("<h2>8. Containers and serving</h2>")
    s.append(f"""<p><code>docker/Dockerfile</code> builds the API (Python 3.13 slim, gunicorn, non-root user, health check, models copied in,
no secrets or datasets); <code>docker/Dockerfile.ml</code> builds the pipeline/Kubeflow image. <code>docker-compose.yml</code> runs the API,
MLflow, Prometheus, Alertmanager and Grafana (Airflow as an optional profile); <code>docker-compose.prod.yml</code> requires secrets and
exposes only the API. The <b>Flask REST API</b> provides <code>GET /health</code>, <code>GET /model-info</code>, <code>POST /predict</code> plus
papers, grading, students and history, with request validation, correct status codes and no request bodies in logs. It is documented with
OpenAPI/Swagger at {link(LIVE + '/docs')} and a Postman collection. <b>BentoML</b> (<code>src/serving/bentoml_service.py</code>,
<code>bentofile.yaml</code>) packages the same model with prediction and health endpoints. Hugging Face is not used: the problem is tabular
(knowledge tracing) and image-based mark reading, for which XGBoost and logistic regression are the appropriate models.</p>""")
    s.append(fig("docker-compose.png", "Docker Compose: API, MLflow, Prometheus, Alertmanager and Grafana running.", wide=False))
    s.append(fig("api-curl.png", "curl: health, model info, a valid prediction and 422 errors for invalid input.", wide=False))
    s.append(fig("bentoml.png", "BentoML serving the model: readiness, model info, prediction and a validation error."))

    # 9
    s.append("<h2>9. AWS deployment</h2>")
    s.append(table(["Capability", "Service used"], [
        ["API hosting", f"EC2 t4g.small (Arm, Amazon Linux 2023), Elastic IP — endpoint {link(LIVE)}"],
        ["Container image storage", "Amazon ECR <code>masteryloop-api</code> (scan on push, last 15 images kept); tag = short git commit"],
        ["Model artifacts", "Amazon S3 <code>masteryloop-artifacts-&lt;account&gt;-ap-south-1</code> (private, encrypted, versioned)"],
        ["Logs and alarms", "CloudWatch Logs <code>/masteryloop/api</code> (14 days); metric filters on request logs; alarms on 5xx, latency, CPU and status checks; SNS email"],
        ["Credentials", "IAM instance role (least privilege) and a GitHub OIDC deploy role restricted to this repository; no access keys anywhere"],
        ["Automated deployment", "GitHub Actions (approval-gated) → ECR → Systems Manager Run Command; health-checked with automatic rollback"],
        ["Cost control", "AWS Budgets alert at 80%; smallest practical instance; teardown script"],
    ]))
    s.append("""<p><b>Access control:</b> the security group allows only HTTP (port 80); the dashboard needs a sign-in (password set at launch);
API writes need an API key or a signed-in session; reads are open. <b>Reproduce:</b> launch the instance with
<code>deploy/ec2/user-data.sh</code>; run <code>deploy/ec2/aws-setup.sh</code> once in CloudShell; add the printed secret/variables and the
<code>production</code> environment in GitHub. <b>Cleanup:</b> <code>deploy/ec2/aws-teardown.sh</code>, then terminate the instance and release
the Elastic IP. A complete ECS Fargate alternative is scripted in <code>deploy/aws/</code>.</p>""")
    s.append(fig("aws-setup-done.png", "One-time AWS setup in CloudShell: budget, ECR, S3, CloudWatch, roles (account number redacted)."))
    s.append(fig("aws-sns-confirm.png", "SNS email subscription for CloudWatch alarm notifications (account number redacted)."))

    # 10
    s.append("<h2>10. Kubernetes</h2>")
    s.append("""<p><code>k8s/</code> defines a namespace, a Deployment (3 replicas, readiness and liveness probes on <code>/health</code>,
non-root, dropped capabilities), a LoadBalancer Service and an HPA (2–6 pods at 70% CPU). Demonstrated on minikube: three pods
ready, scaled to five, a deleted pod replaced by the ReplicaSet, and a rollout undone with <code>kubectl rollout undo</code>. The Service
load-balances across ready pods only. Limitation: each pod keeps its own live-evidence file; production needs a shared store
(S3 or a database).</p>""")
    s.append(fig("k8s-pods.png", "Three replicas ready; requests served through the Service.", wide=False))
    s.append(fig("k8s-selfheal.png", "Self-healing: a deleted pod is replaced automatically.", wide=False))
    s.append(fig("k8s-scale.png", "Scaled to five replicas.", wide=False))
    s.append(fig("k8s-rollback.png", "Rollout of a new revision, then rollback.", wide=False))

    # 11
    s.append("<h2>11. Monitoring, drift and retraining</h2>")
    s.append(table(["Signal", "How", "Alert / threshold"], [
        ["Request rate, errors, latency, health", "Prometheus metrics at <code>/metrics</code>; JSON request log", "error rate &gt; 5% (5 min); p95 latency &gt; 2 s; API down"],
        ["Model version per prediction", "<code>masteryloop_predictions_total{model}</code>, <code>model</code> field in every log line", "—"],
        ["Data quality of live data", "same validation as the pipeline", "<code>MasteryLoopLiveDataQuality</code>"],
        ["Input drift", "z-test on correctness rate; PSI on skill and difficulty mix", "<code>MasteryLoopInputDrift</code> (action=retrain)"],
        ["Performance with labels", "live AUC once graded answers exist", "AUC &lt; 0.65 (action=retrain)"],
        ["AWS", "CloudWatch Logs + metric filters; EC2 metrics", "5xx, latency, CPU, status-check alarms → SNS email"],
    ]))
    s.append("""<p><b>Investigation:</b> Grafana shows the affected endpoint and model version; CloudWatch Logs Insights finds failing requests;
<code>reports/monitoring.json</code> shows which drift test fired. <b>Retraining:</b> alerts labelled <code>action=retrain</code> go from Alertmanager
to the API webhook, which triggers the Airflow DAG; the gate then decides between promoting the candidate and keeping the current
model, and a rollback is one command or one workflow run. <code>make drift-demo</code> creates the controlled drift event shown below.</p>""")
    s.append(fig("grafana.png", "Grafana dashboard under traffic: request rate, errors, latency, model version, drift."))
    s.append(fig("prometheus-alert.png", "Prometheus: <code>MasteryLoopInputDrift</code> firing after the controlled drift event.", wide=False))
    s.append(fig("alertmanager.png", "Alertmanager routes the alert to the retraining webhook.", wide=False))
    s.append(fig("retrain-triggered.png", "Retraining run started automatically by the alert (Alertmanager → API → Airflow)."))
    s.append(fig("model-rollback.png", "Model rollback: <code>/model-info</code> before and after restoring the previous model."))

    # 12
    s.append("<h2>12. Security, privacy and ethics</h2>")
    s.append("""<p>Secrets live only in git-ignored files, GitHub secrets and the server's environment; AWS access uses OIDC and least-privilege
roles; API keys are stored only as SHA-256 hashes; the dashboard needs a sign-in; inputs are validated (schemas, ID formats, 12 MB upload
limit, image types) and rejections are counted; logs never contain request bodies, student answers or keys and are kept 14 days; student IDs
are pseudonymous roll numbers. CI runs bandit, pip-audit and Trivy; ECR scans every image. An obfuscated auto-run script found in a shared
<code>.vscode/</code> folder was removed and the folder is git-ignored. The textbook is used only for the skill map; every question is original.</p>""")
    s.append(table(["#", "Risk", "Mitigation"], [
        ["1", "Simulated data does not match real students (sim-to-real gap)", "drift and live-AUC monitoring on real graded answers, retraining through the same gate, ASSISTments/pilot data before real use"],
        ["2", "Misread answer sheets (poor photos, unusual marks)", "double or faint marks flagged for the teacher, never guessed; scan-failure alert; real scans as a DVC-versioned test set"],
        ["3", "Unfair results across groups (camera quality, class, few attempts)", "no level below 2 answers per skill; teachers see and override profiles; per-group metrics planned"],
        ["4", "Exposure of minors' data", "pseudonymous IDs, no payload logging, sign-in, API keys, encrypted private S3, short log retention"],
        ["5", "Leaked credentials or compromised dependency", "OIDC instead of keys, least privilege, budget alert, pip-audit, Trivy, private-key pre-commit hook"],
    ]))

    # 13
    s.append("<h2>13. Automated vs manual steps</h2>")
    s.append(table(["Step", "Type"], [
        ["Lint, tests, quality gate, security scans, image build and scan on every push and PR", "Automated"],
        ["Promotion of a trained model (gate + registry alias)", "Automated, never blind: gate must pass"],
        ["Deploy to AWS", "<b>Manual approval</b> (required reviewer on <code>production</code>), then automated with auto-rollback"],
        ["Weekly retraining; hourly drift check; alert-triggered retraining", "Scheduled / automated trigger"],
        ["Rollback (model or deployment)", "Manual: <code>make rollback</code>, rollback workflow, <code>kubectl rollout undo</code>"],
        ["New questions entering real papers", "Manual teacher review"],
    ]))

    # 14
    s.append("<h2>14. Limitations and known issues</h2>")
    s.append("""<ul>
<li>Mastery AUC 0.73 is moderate: suitable for ranking skills, not for high-stakes decisions; profiles are advice to teachers.</li>
<li>Training data and answer-sheet images are synthetic; written (short) answers are not graded automatically yet.</li>
<li>Kubeflow local mode (KFP 2.18) does not register container-component outputs, so the local run needed a small wrapper and the
conditional publish step did not execute locally; on a Kubeflow cluster the same compiled pipeline runs unchanged.</li>
<li>The Airflow image calls the pipeline with Airflow's own Python; the demo used the project's virtual environment on <code>PATH</code>.</li>
<li>Prometheus counters are per gunicorn worker (no multiprocess mode), so totals vary slightly between scrapes.</li>
<li>Live data is stored on the instance disk; a multi-instance or Kubernetes production setup needs S3 or a database.</li>
</ul>""")

    # 15
    s.append("<h2>15. Individual contributions</h2>")
    s.append(table(["Member", "Roll no.", "Primary responsibilities"], [
        ["Muhammad Touseef", "i248024", "Data and ML engineering: curriculum, question bank, simulation, validation, features, models, MLflow, DVC"],
        ["Abdul Rehman", "24L-8010", "MLOps and automation: Feast, Optuna, Airflow, Kubeflow, monitoring, tests, CI"],
        ["Tausif Ul Rahman", "23L-8072", "Deployment and reliability: Flask API and dashboard, BentoML, Docker, Compose, Kubernetes, AWS (EC2, ECR, S3, CloudWatch, IAM/OIDC), CI/CD deployment, security"],
    ]))
    s.append("<p>All three members reviewed each other's work and can run and explain every part of the system.</p>")

    # 16
    s.append("<h2>16. Requirement checklist</h2>")
    s.append(table(["Requirement", "Evidence"], [
        ["Reproducible pipeline", "<code>dvc.yaml</code>, <code>dvc repro</code>; reproducibility screenshot"],
        ["Data and code versions identified and recovered", "<code>dvc.lock</code>, DagsHub remote, MLflow <code>data_version</code>/<code>git_commit</code>"],
        ["Experiments in MLflow", "DagsHub MLflow, local MLflow comparison"],
        ["Tests in GitHub Actions; quality gate blocks deployment", "CI runs, approval gate, gate-fail branch in Airflow"],
        ["Flask REST API in Docker", "curl screenshot, Swagger at /docs"],
        ["Deployed to AWS, serves a valid prediction", f"{link(LIVE + '/health')}, <code>POST /predict</code>"],
        ["Kubernetes deployment and scaling", "k8s screenshots"],
        ["Airflow and Kubeflow", "DAG runs, retry, KFP run"],
        ["Grafana, Prometheus, alert, retraining, promotion and rollback", "Grafana, Prometheus/Alertmanager, retrain-triggered, model rollback"],
        ["Security implemented", "OIDC, least privilege, hashed keys, sign-in, scans"],
        ["README reproduces the main workflow", "<code>README.md</code> Quick start, AWS, cleanup"],
    ]))
    return "\n".join(s)


def main() -> None:
    out = ROOT / "docs" / "report" / "MasteryLoop_Report.html"
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>MasteryLoop – Technical Report</title>"
                   f"<style>{CSS}</style></head><body>{build()}</body></html>", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
