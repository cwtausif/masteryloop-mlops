"""Run the pipeline on this laptop without a Kubeflow cluster (KFP local mode, needs Docker).

    docker build -f docker/Dockerfile.ml -t masteryloop-ml:local .
    python pipelines/kubeflow/run_local.py

Same pipeline definition, same containers; outputs land in ./local_outputs.
"""
import sys
from pathlib import Path

from kfp import local

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_definition import masteryloop_pipeline  # noqa: E402

if __name__ == "__main__":
    local.init(runner=local.DockerRunner(), pipeline_root=str(Path("local_outputs").resolve()))
    run = masteryloop_pipeline(mlflow_uri=sys.argv[1] if len(sys.argv) > 1 else "")
    print("pipeline finished:", run)
