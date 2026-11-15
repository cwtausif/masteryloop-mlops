"""MasteryLoop training pipeline for Kubeflow Pipelines (KFP v2).

    preprocess -> tune -> train_and_evaluate --(promoted == "true")--> publish_model

Each step is a container running src.pipeline.steps in the ML image (docker/Dockerfile.ml), so the
pipeline runs exactly the code the tests cover. Outputs flow as artifacts: the feature dataset feeds
tuning and training, the tuned parameters feed training, and publishing only happens if the candidate
passed the quality gate (the dsl.If condition).

    python pipelines/kubeflow/pipeline_definition.py      # writes compiled_pipeline.yaml
"""
import sys
from pathlib import Path

from kfp import compiler, dsl

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components.evaluate_component import publish_model  # noqa: E402
from components.preprocess_component import preprocess  # noqa: E402
from components.train_component import train_and_evaluate, tune  # noqa: E402


@dsl.pipeline(name="masteryloop-training",
              description="Ingest and validate data, tune, train and gate the mastery model, publish if promoted")
def masteryloop_pipeline(mlflow_uri: str = ""):
    prep = preprocess().set_display_name("A. Ingest, validate, features")
    tuned = tune(features=prep.outputs["features"], mlflow_uri=mlflow_uri).set_display_name("B. Tune (Optuna)")
    tuned.set_retry(num_retries=2)
    trained = train_and_evaluate(features=prep.outputs["features"], tuned_params=tuned.outputs["tuned_params"],
                                 mlflow_uri=mlflow_uri).set_display_name("C. Train, evaluate, gate")
    trained.set_retry(num_retries=2)
    for task in (prep, tuned, trained):
        task.set_cpu_limit("2").set_memory_limit("4G")
    with dsl.If(trained.outputs["promoted"] == "true", name="candidate-promoted"):
        publish_model(model=trained.outputs["model"], evaluation=trained.outputs["evaluation"]) \
            .set_display_name("D. Publish model")


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "compiled_pipeline.yaml"
    compiler.Compiler().compile(masteryloop_pipeline, str(out))
    print(f"compiled -> {out}")
