"""Shared settings for the MasteryLoop Kubeflow components."""
import os

# The ML image built from docker/Dockerfile.ml. Override at compile time for a registry image, e.g.
#   ML_IMAGE=<account>.dkr.ecr.<region>.amazonaws.com/masteryloop-ml:<tag> python pipelines/kubeflow/pipeline_definition.py
IMAGE = os.environ.get("ML_IMAGE", "masteryloop-ml:local")
STEPS = ["python", "-m", "src.pipeline.steps"]
