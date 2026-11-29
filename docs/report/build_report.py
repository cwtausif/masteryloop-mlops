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
<div class="sub">Adaptive paper generation and photo grading for Class 9 and 10 Mathematics.<br>Final project report.</div>
{table(["Item", "Link / value"], [
    ["Team", "Muhammad Touseef (i248024) · Tausif Ul Rahman (23L-8072) · Abdul Rehman (24L-8010)"],
    ["Live application (AWS)", link(LIVE) + " (dashboard " + link(LIVE + "/ui", "/ui") + ", API docs " + link(LIVE + "/docs", "/docs") + ")"],
    ["GitHub repository", link(GITHUB)],
    ["CI/CD runs", link(GITHUB + "/actions")],
    ["DagsHub (DVC data + MLflow)", link(DAGSHUB)],
    ["MLflow tracking server", link(MLFLOW)],
    ["Container image", link(DOCKERHUB, "Docker Hub tausifharaj/masteryloop-api") + " and Amazon ECR <code>masteryloop-api</code>"],
    ["Original team repository", link(ORIGINAL)],
    ["Evidence", "<code>docs/evidence/</code> in the repository (screenshots and raw logs)"],
])}
<p class="small">The README lists the names of the environment variables we use. No passwords, tokens or keys are stored in the repository.</p>
</div>""")

    s.append("""<h2>Contents</h2><ol class="toc">
<li>Problem, data and models</li><li>Architecture</li><li>The application</li><li>Version control, DVC and reproducibility</li>
<li>Experiment tracking, tuning and model registry</li><li>Feature store (Feast)</li>
<li>Orchestration: Airflow and Kubeflow</li><li>Testing and CI/CD</li><li>Containers and serving</li>
<li>AWS deployment</li><li>Kubernetes</li><li>Monitoring, drift and retraining</li><li>Security, privacy and ethics</li>
<li>Automated and manual steps</li><li>Limitations</li><li>Individual contributions</li><li>Requirement checklist</li></ol>""")

    # 1
    s.append("<h2>1. Problem, data and models</h2>")
    s.append("""<p>In Punjab, Class 9 and 10 students take the same fixed papers no matter what they already know, and teachers
do not have time to mark every paper skill by skill. We built MasteryLoop to help with both problems. The teacher prints a paper
(standard, board pattern or personalized) made from a question bank that is mapped to the syllabus. After the test the teacher
takes a photo of each answer sheet. A mark detector reads the bubbles, and the graded answers update a mastery model that estimates,
for every skill, how likely the student is to get the next question right. The next personalized paper then focuses on the weak
skills and does not repeat questions the student has already answered.</p>""")
    s.append(table(["Model", "Task", "Candidates we compared", "Selected", "Result on held-out data"], [
        ["Mastery model", "P(correct on next question) per skill", "frequency baseline, BKT, PFA, XGBoost, XGBoost tuned with Optuna", "<code>xgboost_tuned</code>", "AUC <b>0.731</b> (baseline 0.574)"],
        ["Mark detector", "Is this bubble marked?", "ink threshold, logistic regression, MLP", "<code>logreg</code>", "<b>99.6%</b> of 900 questions read correctly, no false review flags"],
    ]))
    s.append("""<p><b>Data.</b> The curriculum has 119 skills (55 for Class 9, 64 for Class 10), taken from the learning outcomes in the textbooks.
The question bank has 246 questions that we wrote ourselves; each one stays in <code>draft</code> until a teacher approves it. We did not
have real student data, so we simulated 1,000 students (59,452 attempts) with known learning parameters per skill. This gives us the
ground truth and lets us create drift on purpose for testing. A loader for the public ASSISTments 2009-10 dataset is also included.
The answer sheet images are synthetic phone photos with perspective, shadows, blur and JPEG noise.</p>
<p>The code is split into modules: <code>src/data</code>, <code>src/features</code>, <code>src/models</code>, <code>src/grading</code>,
<code>src/papers</code>, <code>src/serving</code>, <code>src/monitoring</code> and <code>src/pipeline</code>. Settings are in
<code>configs/</code> and dependencies in the <code>requirements*.txt</code> files.</p>""")

    # 2
    s.append("<h2>2. Architecture</h2>")
    s.append(boxes([
        ("Data", ["curriculum + question bank (git)", "simulate / ingest (+ live graded answers)", "validate", "features", "Feast offline/online", "DVC → DagsHub S3"]),
        ("Training", ["Optuna tuning (25 trials)", "5 candidates", "quality gate", "MLflow registry, alias <b>champion</b>", "gate fails → keep production"]),
        ("Orchestration", ["Airflow: weekly, hourly and alert-triggered", "Kubeflow: preprocess → tune → train/evaluate → publish (if promoted)"]),
        ("CI/CD", ["GitHub PR / push", "lint, pipeline, 90 tests, security, config", "Docker build + Trivy + smoke test", "approval (production)", "ECR", "EC2 via SSM, auto-rollback"]),
        ("Serving", ["Flask + gunicorn (Docker)", "teacher dashboard, REST API, Swagger", "BentoML service", "Kubernetes 3 replicas + HPA"]),
        ("Operations", ["/metrics → Prometheus → Grafana", "Alertmanager → API webhook → Airflow retrain", "CloudWatch logs + alarms → SNS email", "budget alert"]),
    ]))
    s.append("<p>The live deployment on AWS is small on purpose, because this is a course project and we pay for it ourselves:</p>")
    s.append(boxes([
        ("Users", ["teacher's browser", "other apps (API key)", "Swagger / Postman"]),
        ("AWS ap-south-1", ["Elastic IP 3.6.252.236", "security group: HTTP 80 only", "EC2 t4g.small (Docker, systemd)"]),
        ("Container", ["web UI + sign-in", "REST API", "paper generator", "photo grading", "mastery model", "/metrics"]),
        ("Storage", ["instance disk (papers, graded answers, students, hashed keys)", "S3: model artifacts for each release", "CloudWatch Logs"]),
    ]))

    # 3 app
    s.append("<h2>3. The application</h2>")
    s.append(f"""<p>All screenshots in this section were taken from the live server at {link(LIVE)}. The data in them comes from a
demo class of nine students (roll numbers 1 and 11 to 18) that we created to test the full cycle. Each student took two standard papers
and then one personalized paper.</p>""")
    s.append(fig("live/landing.png", "Public landing page. It explains the idea and links to the sign-in page.", wide=False))
    s.append(fig("live/login.png", "Sign-in page. The dashboard and all write actions need a signed-in teacher.", wide=False))
    s.append("""<p>After signing in, the teacher lands on the dashboard. It shows totals and charts for the selected class: average score
over time, how scores are spread, accuracy for each unit and a list of students sorted from weakest to strongest.</p>""")
    s.append(fig("live/ui-dashboard.png", "Dashboard: 9 students, 35 papers, 25 graded tests, 62% average score."))
    s.append("""<p>On the Papers page the teacher makes a paper for one student or a class set for the whole class (one PDF with one paper
per roll number). Every printed paper has a QR code, so when the photos are uploaded the system knows which paper and which student
each sheet belongs to. Papers can also be taken on screen.</p>""")
    s.append(fig("live/ui-papers.png", "Papers: class sets (standard and personalized) and the individual papers inside them."))
    s.append(fig("live/ui-take-paper.png", "Taking a paper on screen. Answers are graded and saved to the student's record.", wide=False))
    s.append(fig("live/ui-grade.png", "Grade photo: many sheet photos can be uploaded together; the QR code on each one picks the paper.", wide=False))
    s.append(fig("live/ui-history.png", "History of graded tests. The personalized papers (top rows) were made from each student's mastery profile.", wide=False))
    s.append(fig("live/ui-students.png", "Students by roll number with their number of tests and accuracy.", wide=False))
    s.append("""<p>Opening a student shows their score in each test, how many skills are weak, developing or strong, and their accuracy in each
unit. A skill needs at least two answers before we give it a level, so a single lucky or unlucky answer does not label the student.
The <i>Make personalized paper</i> button builds the next paper from this profile.</p>""")
    s.append(fig("live/ui-student-profile.png", "Student profile for roll number 11, built from the mastery model's predictions."))
    s.append(fig("live/ui-settings.png", "Settings: API keys (stored only as hashes), links to the API documentation, and the models currently in production.", wide=False))
    s.append(fig("live/swagger.png", "Swagger documentation for the REST API (25 endpoints), served by the app at /docs.", wide=False))

    # 4
    s.append("<h2>4. Version control, DVC and reproducibility</h2>")
    s.append(f"""<p>The code is on {link(GITHUB, 'GitHub')}. We worked in feature branches and pull requests (PR #1 in the
{link(ORIGINAL, 'original team repository')}, and PR #1 and #2 in the current one, merged after CI passed). The DVC pipeline in
<code>dvc.yaml</code> runs simulate → ingest → validate → features → feast → tune → train_mastery, plus mark_data → train_marks for the
mark detector. It tracks the datasets, features and models, and <code>dvc.lock</code> stores the hash of every output.</p>
<p>Our DVC remote is DagsHub storage ({link(DAGSHUB)}). The credentials are only in <code>.dvc/config.local</code>, which git ignores.
Every MLflow run logs the DVC data hash (<code>data_version</code>), the <code>git_commit</code> and a hash of the Feast definitions, so
for any model we can find the exact code and data that produced it. How we handle merge conflicts, including conflicts in
<code>dvc.lock</code>, is written in <code>docs/merge_conflicts.md</code>, and the steps to restore an old version are in
<code>docs/reproducibility.md</code>.</p>""")
    s.append(fig("reproducibility.png", "<code>dvc pull</code> restores the data and models of the current commit. The hashes match <code>dvc.lock</code>, and the features hash is the same <code>data_version</code> that the live API reports."))
    s.append("""<p>One problem we found: for an older commit (8a3fc6b) five cache files had never been pushed to the remote, so we could not
pull that exact version. Running <code>dvc repro</code> rebuilt the raw data byte for byte, but the features and models came out slightly
different because library versions had changed in the meantime. Since then we push every pipeline output with <code>dvc push</code>.</p>""")

    # 5
    s.append("<h2>5. Experiment tracking, tuning and model registry</h2>")
    s.append(f"""<p>Every training run is logged to MLflow on DagsHub ({link(MLFLOW)}) with the algorithm, hyperparameters, train and test
sizes, data version, Feast version, git commit, curriculum version, metrics, training time and the model file. Optuna (TPE sampler,
25 trials, using only the training students) logs each trial as a nested run under <code>xgboost-tuning</code>. We split the data
<b>by student</b>, so no test student is seen during training.</p>""")
    s.append(table(["Candidate", "AUC", "Log loss", "Accuracy"], [
        ["Frequency baseline", "0.574", "0.684", "0.559"], ["BKT", "0.710", "0.620", "0.650"], ["PFA", "0.709", "0.622", "0.643"],
        ["XGBoost (default)", "0.730", "0.606", "0.662"], ["<b>XGBoost tuned with Optuna (selected)</b>", "<b>0.731</b>", "<b>0.606</b>", "<b>0.666</b>"]]))
    s.append("""<p>Tuned XGBoost is best on all three metrics and trains in under a second. It is only a little better than default XGBoost,
which tells us the features, not the hyperparameters, are now the limit. We kept BKT and PFA because they are easier to explain.
For the mark detector we chose logistic regression: 99.6% of questions read correctly with no false flags, against 98.8% and three
false flags for the MLP, and it is smaller and faster.</p>
<p>A new model is promoted only if it passes the quality gate in <code>configs/model_params.yaml</code>: AUC of at least 0.65, at least
0.01 better than the baseline, and not worse than the model already in production (for the mark detector, at least 97%). If it fails,
production stays as it is. A promoted model is registered as a new version of <code>masteryloop-mastery</code> and the alias
<code>champion</code> is moved to it. Version 1 is the champion on DagsHub now. With <code>MODEL_SOURCE=mlflow</code> the API loads
exactly that version.</p>""")
    s.append(fig("mlflow-local.png", "MLflow comparison of the five mastery model candidates with their data and code versions."))

    # 6
    s.append("<h2>6. Feature store (Feast)</h2>")
    s.append("""<p><code>feature_store/feature_repo</code> defines the entities (student, skill, unit), three feature views
(<code>student_skill_stats</code>, <code>student_stats</code>, <code>student_unit_stats</code>) and the feature service
<code>mastery_model_v1</code>. The offline store is the Parquet file written by the DVC <code>features</code> stage. The online store is
SQLite on our machines; for a larger deployment only <code>feature_store.yaml</code> would change to Redis or DynamoDB.
<code>python -m feature_store.materialize</code> loads the latest values into the online store, and the API returns them at
<code>GET /students/&lt;id&gt;/features</code>.</p>
<p><code>tests/test_feature_store.py</code> checks that training and serving use the same features: point-in-time offline features are
equal to the training features, online values are equal to a full recomputation, and unknown students get neutral defaults.</p>""")

    # 7
    s.append("<h2>7. Orchestration: Airflow and Kubeflow</h2>")
    s.append("""<p>We have two Airflow DAGs in <code>pipelines/airflow/dags</code>. <code>masteryloop_retraining</code> runs weekly and can also
be started by an alert. It runs ingest, validate and train (on Kubeflow when <code>KFP_HOST</code> is set, otherwise with DVC), then
branches on the quality gate: either promote the new model and reload the API, or keep the current one. Then it runs monitoring. Tasks
retry twice with back-off and time out after one hour. <code>masteryloop_monitoring</code> runs every hour and starts retraining when it
finds drift.</p>
<p>The Kubeflow pipeline in <code>pipelines/kubeflow</code> has four components: preprocess, tune, train_and_evaluate and publish_model.
Publish only runs inside <code>dsl.If(promoted == 'true')</code>. The components pass typed artifacts (features, tuned parameters,
model, metrics) to each other.</p>""")
    s.append(fig("airflow-retraining.png", "Airflow retraining run started by the drift alert: validation, training, the gate and the branch it took."))
    s.append(fig("airflow-retry.png", "Airflow retry: attempt 1 failed and attempt 2 succeeded.", wide=False))
    s.append(fig("airflow-gate-fail.png", "The candidate was not better than production, so the DAG took <code>keep_current_model</code> and skipped promotion.", wide=False))
    s.append(fig("kfp-run.png", "Kubeflow pipeline run locally: each component runs in a container and passes its artifacts on."))

    # 8
    s.append("<h2>8. Testing and CI/CD</h2>")
    s.append(table(["Test type", "Where (90 pytest tests)"], [
        ["Unit", "<code>test_features.py</code>, <code>test_papers.py</code>, <code>test_grading.py</code>"],
        ["Data", "<code>test_data.py</code>, <code>test_ingest.py</code>: schema, nulls, ranges, curriculum IDs"],
        ["Model / regression", "<code>test_models.py</code>, <code>test_tuning.py</code>: valid outputs, quality gate, production model passes the gate"],
        ["API", "<code>test_api.py</code>: valid requests, bad input (400/422), auth, class sets, QR grading, docs"],
        ["Integration", "<code>test_pipelines.py</code>, <code>test_feature_store.py</code>, <code>test_bentoml.py</code>, full paper → grade → profile cycle"],
    ]))
    s.append("""<p>The workflow in <code>.github/workflows/ci.yml</code> runs on every push to <code>main</code>, on every pull request and
by hand. It has six jobs:</p>
<ol>
<li>ruff lint, a quick run of the DVC pipeline with the quality gate, and pytest;</li>
<li>config checks (Compose, promtool, amtool, shellcheck, kubeconform);</li>
<li>security scans with bandit and pip-audit;</li>
<li>Airflow DAG import check;</li>
<li>Docker build, Trivy scan (fixable critical CVEs fail the build) and a smoke test of the container;</li>
<li>deploy, only on <code>main</code> and only after one of us approves the <code>production</code> environment. It logs in to AWS with
OIDC (no stored keys), pulls the promoted models from DagsHub, pushes an arm64 image to Amazon ECR, copies the model files to S3, deploys
to EC2 through Systems Manager and tests the public URL.</li>
</ol>
<p>If a job fails, the jobs after it do not run. <code>rollback.yml</code> can redeploy any earlier image tag from ECR.</p>
<p>Getting the deploy job to work took several attempts, mostly because of the OIDC trust policy on the AWS role. GitHub now sends
subject claims that include the owner and repository IDs, and the role also needed <code>sts:TagSession</code>. Run #8 was the first
full success: it waited for approval, pushed the image to ECR, saved the models to S3 and deployed to EC2, and the live
<code>/model-info</code> showed the deployed commit (<code>46daf74</code>). Run #12 deployed again, this time with the models pulled
from DagsHub (mark detector <code>logreg</code>, mastery model <code>xgboost_tuned</code>, AUC 0.731). In both deploys the students and
results already on the server were kept.</p>""")
    s.append(fig("ci-approval.png", "The deploy job waits for a reviewer to approve <code>production</code>.", wide=False))
    s.append(fig("ci-approval-email.png", "GitHub emails the reviewer when production is waiting.", wide=False))
    s.append(fig("ci-deploy-success.png", "Run #8: lint, tests, security, image build and the approved deploy to ECR and EC2."))
    s.append(fig("ci-run12-dagshub-models.png", "Run #12: second deploy, with the promoted models from DagsHub (17 min 14 s)."))
    s.append(fig("tests.png", "Full test suite: 90 passed."))

    # 9
    s.append("<h2>9. Containers and serving</h2>")
    s.append(f"""<p><code>docker/Dockerfile</code> builds the API image: Python 3.13 slim, gunicorn, a non-root user, a health check and
the model files, with no secrets or datasets inside. <code>docker/Dockerfile.ml</code> builds the image used by the pipeline and
Kubeflow. <code>docker-compose.yml</code> starts the API, MLflow, Prometheus, Alertmanager and Grafana, with Airflow as an optional
profile. <code>docker-compose.prod.yml</code> requires the secrets to be set and exposes only the API.</p>
<p>The Flask API has <code>GET /health</code>, <code>GET /model-info</code> and <code>POST /predict</code>, plus endpoints for papers,
grading, students and history. It validates every request, returns proper status codes and does not write request bodies to the logs.
The API is documented with Swagger at {link(LIVE + '/docs')} and we also provide a Postman collection. <b>BentoML</b>
(<code>src/serving/bentoml_service.py</code>, <code>bentofile.yaml</code>) packages the same model with its own prediction and health
endpoints. We did not use Hugging Face: our data is tabular (knowledge tracing) and the images only need bubble detection, so XGBoost
and logistic regression fit the problem better than a pretrained transformer.</p>""")
    s.append(fig("docker-compose.png", "Docker Compose: API, MLflow, Prometheus, Alertmanager and Grafana running.", wide=False))
    s.append(fig("api-curl.png", "curl: health, model info, a valid prediction, and 422 errors for bad input.", wide=False))
    s.append(fig("bentoml.png", "BentoML serving the model: readiness, model info, a prediction and a validation error."))

    # 10
    s.append("<h2>10. AWS deployment</h2>")
    s.append(table(["What", "AWS service"], [
        ["API hosting", f"EC2 t4g.small (Arm, Amazon Linux 2023) with an Elastic IP: {link(LIVE)}"],
        ["Container images", "Amazon ECR <code>masteryloop-api</code>, scanned on push, last 15 images kept, tagged with the short git commit"],
        ["Model files", "Amazon S3 <code>masteryloop-artifacts-&lt;account&gt;-ap-south-1</code>: private, encrypted, versioned"],
        ["Logs and alarms", "CloudWatch Logs <code>/masteryloop/api</code> (kept 14 days), metric filters on the request log, alarms on 5xx errors, latency, CPU and status checks, sent to email through SNS"],
        ["Credentials", "an IAM role for the instance with only the permissions it needs, and an OIDC role for GitHub that only this repository can use; no access keys"],
        ["Deployment", "GitHub Actions (after approval) → ECR → Systems Manager Run Command, with a health check and automatic rollback"],
        ["Cost", "AWS Budgets alert at 80%, smallest instance that runs the app well, and a teardown script"],
    ]))
    s.append("""<p>The security group only opens HTTP (port 80). The dashboard needs a sign-in, with the password set when the instance is
launched. Writing through the API needs an API key or a signed-in session; reading is open.</p>
<p>To set it up again: launch the instance with <code>deploy/ec2/user-data.sh</code>, run <code>deploy/ec2/aws-setup.sh</code> once in
CloudShell, and add the secret, the variables and the <code>production</code> environment that it prints to GitHub. To remove
everything, run <code>deploy/ec2/aws-teardown.sh</code>, terminate the instance and release the Elastic IP. We also wrote scripts for an
ECS Fargate version in <code>deploy/aws/</code>, but did not use them because EC2 was cheaper for a demo.</p>""")
    s.append(fig("aws-setup-done.png", "One-time AWS setup in CloudShell: budget, ECR, S3, CloudWatch and IAM roles (account number hidden)."))
    s.append(fig("aws-sns-confirm.png", "SNS email subscription for the CloudWatch alarms (account number hidden)."))

    # 11
    s.append("<h2>11. Kubernetes</h2>")
    s.append("""<p><code>k8s/</code> has a namespace, a Deployment with 3 replicas (readiness and liveness probes on <code>/health</code>,
non-root, capabilities dropped), a LoadBalancer Service and an HPA that scales from 2 to 6 pods at 70% CPU. We tested it on minikube:
three pods became ready, we scaled to five, deleted a pod and watched the ReplicaSet replace it, and undid a rollout with
<code>kubectl rollout undo</code>. The Service only sends traffic to ready pods. One limitation: every pod keeps its own file of live
results, so a real multi-pod setup would need a shared store such as S3 or a database.</p>""")
    s.append(fig("k8s-pods.png", "Three replicas ready, with requests going through the Service.", wide=False))
    s.append(fig("k8s-selfheal.png", "A deleted pod is replaced automatically.", wide=False))
    s.append(fig("k8s-scale.png", "Scaled to five replicas.", wide=False))
    s.append(fig("k8s-rollback.png", "A new revision rolled out and then rolled back.", wide=False))

    # 12
    s.append("<h2>12. Monitoring, drift and retraining</h2>")
    s.append(table(["What we watch", "How", "Alert"], [
        ["Requests, errors, latency, health", "Prometheus metrics at <code>/metrics</code> and a JSON request log", "error rate over 5% for 5 min; p95 latency over 2 s; API down"],
        ["Model version of each prediction", "<code>masteryloop_predictions_total{model}</code> and a <code>model</code> field in each log line", "none"],
        ["Quality of live data", "the same validation as the training pipeline", "<code>MasteryLoopLiveDataQuality</code>"],
        ["Input drift", "z-test on the correct-answer rate; PSI on skill and difficulty mix", "<code>MasteryLoopInputDrift</code> (action=retrain)"],
        ["Model performance", "live AUC once graded answers come in", "AUC below 0.65 (action=retrain)"],
        ["AWS", "CloudWatch Logs, metric filters and EC2 metrics", "5xx, latency, CPU and status-check alarms by email"],
    ]))
    s.append("""<p>When something goes wrong, Grafana shows which endpoint and model version are affected, CloudWatch Logs Insights finds the
failing requests, and <code>reports/monitoring.json</code> shows which drift test fired. Alerts labelled <code>action=retrain</code> go from
Alertmanager to a webhook on the API, which starts the Airflow retraining DAG. The quality gate then decides whether to promote the new
model or keep the current one. Rolling back is one command or one workflow run. We used <code>make drift-demo</code> to create the drift
event shown below.</p>""")
    s.append(fig("grafana.png", "Grafana under load: request rate, errors, latency, model version and drift."))
    s.append(fig("prometheus-alert.png", "Prometheus: <code>MasteryLoopInputDrift</code> firing after the drift demo.", wide=False))
    s.append(fig("alertmanager.png", "Alertmanager sends the alert to the retraining webhook.", wide=False))
    s.append(fig("retrain-triggered.png", "Retraining started by the alert (Alertmanager → API → Airflow)."))
    s.append(fig("model-rollback.png", "Model rollback: <code>/model-info</code> before and after restoring the previous model."))

    # 13
    s.append("<h2>13. Security, privacy and ethics</h2>")
    s.append("""<p>Secrets are kept only in git-ignored files, GitHub secrets and the server's environment. AWS access uses OIDC and roles with
the minimum permissions. API keys are stored only as SHA-256 hashes and the dashboard needs a sign-in. Inputs are checked (schemas, ID
formats, a 12 MB upload limit, image types) and rejected requests are counted. Logs never contain request bodies, answers or keys, and
are deleted after 14 days. Students are identified only by roll number. CI runs bandit, pip-audit and Trivy, and ECR scans every image.
During the project we also found an obfuscated auto-run script in a shared <code>.vscode/</code> folder; we removed it and added the
folder to <code>.gitignore</code>. The textbooks were used only to build the skill map. We wrote every question ourselves.</p>""")
    s.append(table(["#", "Risk", "What we do about it"], [
        ["1", "Simulated data may not behave like real students", "monitor drift and live AUC on real graded answers, retrain through the same gate, and test on ASSISTments or pilot data before real use"],
        ["2", "Answer sheets read wrongly (bad photos, unusual marks)", "double or faint marks are flagged for the teacher instead of guessed; a scan-failure alert; real scans kept as a DVC-versioned test set"],
        ["3", "Unfair results for some groups (camera quality, class, few answers)", "no skill level with fewer than 2 answers; teachers can see and override profiles; per-group metrics are planned"],
        ["4", "Exposure of children's data", "roll numbers instead of names in the API, no payload logging, sign-in, API keys, encrypted private S3, short log retention"],
        ["5", "Leaked credentials or a bad dependency", "OIDC instead of keys, minimum permissions, budget alert, pip-audit, Trivy, a pre-commit hook against private keys"],
    ]))

    # 14
    s.append("<h2>14. Automated and manual steps</h2>")
    s.append(table(["Step", "Automated or manual"], [
        ["Lint, tests, quality gate, security scans, image build and scan on every push and pull request", "Automated"],
        ["Promoting a trained model (gate + registry alias)", "Automated, but only if the gate passes"],
        ["Deploying to AWS", "<b>Manual approval</b> of <code>production</code>, then automated with auto-rollback"],
        ["Weekly retraining, hourly drift check, retraining on alerts", "Scheduled or triggered automatically"],
        ["Rollback of a model or a deployment", "Manual: <code>make rollback</code>, the rollback workflow, or <code>kubectl rollout undo</code>"],
        ["Adding new questions to real papers", "Manual review by a teacher"],
    ]))

    # 15
    s.append("<h2>15. Limitations</h2>")
    s.append("""<ul>
<li>A mastery AUC of 0.73 is moderate. It is good enough to rank skills for practice, but not for high-stakes decisions, so the profiles
are advice for the teacher.</li>
<li>The training data and answer sheet images are synthetic. Short written answers are not graded automatically yet.</li>
<li>In Kubeflow's local mode (KFP 2.18) the outputs of container components are not registered, so our local run needed a small wrapper
and the conditional publish step did not run locally. On a Kubeflow cluster the same compiled pipeline should run unchanged, but we did
not have a cluster to test it.</li>
<li>The Airflow image calls the pipeline with Airflow's own Python. For the demo we put the project's virtual environment on <code>PATH</code>.</li>
<li>Prometheus counters are kept per gunicorn worker, so totals change slightly between scrapes.</li>
<li>Live data is stored on the instance disk. Running more than one instance or using Kubernetes in production would need S3 or a database.</li>
</ul>""")

    # 16
    s.append("<h2>16. Individual contributions</h2>")
    s.append(table(["Member", "Roll no.", "Main responsibilities"], [
        ["Muhammad Touseef", "i248024", "Data and ML: curriculum, question bank, simulation, validation, features, models, MLflow, DVC"],
        ["Abdul Rehman", "24L-8010", "MLOps and automation: Feast, Optuna, Airflow, Kubeflow, monitoring, tests, CI"],
        ["Tausif Ul Rahman", "23L-8072", "Deployment and reliability: Flask API and dashboard, BentoML, Docker, Compose, Kubernetes, AWS (EC2, ECR, S3, CloudWatch, IAM/OIDC), CI/CD deployment, security"],
    ]))
    s.append("<p>We reviewed each other's work, and each of us can run and explain every part of the system.</p>")

    # 17
    s.append("<h2>17. Requirement checklist</h2>")
    s.append(table(["Requirement", "Where to find it"], [
        ["Reproducible pipeline", "<code>dvc.yaml</code>, <code>dvc repro</code>, section 4"],
        ["Data and code versions can be identified and restored", "<code>dvc.lock</code>, DagsHub remote, MLflow <code>data_version</code> and <code>git_commit</code>"],
        ["Experiments tracked in MLflow", "DagsHub MLflow, section 5"],
        ["Tests in GitHub Actions; quality gate blocks deployment", "CI runs, approval gate, gate-fail branch in Airflow"],
        ["Flask REST API in Docker", "curl screenshot, Swagger at /docs"],
        ["Deployed to AWS and returns a valid prediction", f"{link(LIVE + '/health')}, <code>POST /predict</code>, section 3"],
        ["Kubernetes deployment and scaling", "section 11"],
        ["Airflow and Kubeflow", "DAG runs, retry, KFP run (section 7)"],
        ["Grafana, Prometheus, alerting, retraining, promotion and rollback", "section 12"],
        ["Security", "OIDC, minimum permissions, hashed keys, sign-in, scans (section 13)"],
        ["README reproduces the main workflow", "<code>README.md</code>: Quick start, AWS, cleanup"],
    ]))
    return "\n".join(s)


def main() -> None:
    out = ROOT / "docs" / "report" / "MasteryLoop_Report.html"
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>MasteryLoop Project Report</title>"
                   f"<style>{CSS}</style></head><body>{build()}</body></html>", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
