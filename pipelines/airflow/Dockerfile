# Airflow with the project's ML stack in a separate virtualenv (no dependency clashes).
# Built by `docker compose --profile airflow up -d --build` from the repo root.
FROM apache/airflow:2.10.3-python3.12

USER root
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core git \
    && rm -rf /var/lib/apt/lists/* && mkdir -p /opt/ml-venv && chown airflow: /opt/ml-venv
USER airflow
COPY requirements-serve.txt requirements.txt /tmp/req/
RUN python -m venv /opt/ml-venv && /opt/ml-venv/bin/pip install --no-cache-dir -r /tmp/req/requirements.txt kfp==2.18.0
ENV MASTERYLOOP_DIR=/opt/masteryloop MASTERYLOOP_PYTHON=/opt/ml-venv/bin/python
