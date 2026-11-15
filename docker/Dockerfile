# MasteryLoop API image. Build from the repo root:
#   docker build -f docker/Dockerfile -t masteryloop-api .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=5000

# fonts for math symbols in generated papers
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-serve.txt .
RUN pip install -r requirements-serve.txt

COPY src/ src/
COPY feature_store/ feature_store/
COPY configs/ configs/
COPY data/curriculum/ data/curriculum/
COPY data/question_bank/ data/question_bank/
COPY models/production/ models/production/

# run as a non-root user
RUN useradd --create-home --uid 1001 app && mkdir -p artifacts data/live && chown -R app /app/artifacts /app/data/live
USER app

EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5000/health').status==200 else 1)"

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "60", "src.serving.app:create_app()"]
