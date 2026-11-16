.PHONY: install pipeline pipeline-quick test lint serve docker-build docker-run rollback drift-demo \
	stack-up stack-down stack-prod monitor k8s-up k8s-down

export MLFLOW_DISABLE_AGENT_HINT=1

install:
	pip install -r requirements.txt

pipeline:            ## full reproducible pipeline (DVC)
	dvc repro

pipeline-quick:      ## small, fast version for CI
	python -m src.data.simulate --n-students 250
	python -m src.data.ingest
	python -m src.data.validate
	python -m src.features.build
	python -m feature_store.materialize
	python -m src.models.tune
	python -m src.models.train
	python -m src.grading.train_marks --make-data --n-train 40 --n-test 20
	python -m src.grading.train_marks

test:
	pytest -q

lint:
	ruff check src tests scripts feature_store pipelines

serve:
	python -m src.serving.app

docker-build:
	docker build -f docker/Dockerfile -t masteryloop-api:local .

docker-run:
	docker run --rm -p 5000:5000 masteryloop-api:local

rollback:            ## restore the previous production mastery model
	python -m src.models.train --rollback

mlflow-ui:
	mlflow ui --backend-store-uri sqlite:///mlflow.db -p 5001

stack-up:            ## API + MLflow + Prometheus + Alertmanager + Grafana
	docker compose up -d --build

stack-down:
	docker compose down

stack-prod:          ## production-like stack: needs MASTERYLOOP_API_KEY and GRAFANA_PASSWORD
	docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

monitor:             ## drift + live performance check -> reports/monitoring.json
	python -m src.monitoring.monitor

drift-demo:          ## simulate a weaker cohort as live data, then run the monitor
	python -m src.data.simulate --n-students 200 --seed 102 --prefix W --cohort-shift -1.2 --out data/live/attempts_live.csv
	python -m src.monitoring.monitor

k8s-up:              ## Docker Desktop Kubernetes: namespace, 3 replicas, service on localhost:8080
	kubectl apply -f k8s/namespace.yaml -f k8s/api-deployment.yaml -f k8s/api-service.yaml

k8s-down:
	kubectl delete namespace masteryloop
