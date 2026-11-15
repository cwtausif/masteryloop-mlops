# Image for pipeline steps (Kubeflow components). Build from the repo root:
#   docker build -f docker/Dockerfile.ml -t masteryloop-ml:local .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 MLFLOW_DISABLE_AGENT_HINT=1
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-serve.txt requirements.txt ./
RUN pip install -r requirements.txt boto3

COPY src/ src/
COPY configs/ configs/
COPY feature_store/ feature_store/
COPY data/curriculum/ data/curriculum/
COPY data/question_bank/ data/question_bank/
COPY dvc.yaml ./

RUN useradd --create-home --uid 1001 ml && chown -R ml /app
USER ml
CMD ["python", "-m", "src.pipeline.steps", "--help"]
