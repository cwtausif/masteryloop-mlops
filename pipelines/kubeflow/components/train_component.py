"""Step B: hyperparameter search (Optuna), then training of every candidate."""
from kfp import dsl

from components.common import IMAGE, STEPS


@dsl.container_component
def tune(features: dsl.Input[dsl.Dataset], tuned_params: dsl.Output[dsl.Artifact], mlflow_uri: str):
    return dsl.ContainerSpec(image=IMAGE, command=STEPS,
                             args=["tune", "--features", features.path, "--out-params", tuned_params.path,
                                   "--mlflow-uri", mlflow_uri])


@dsl.container_component
def train_and_evaluate(features: dsl.Input[dsl.Dataset], tuned_params: dsl.Input[dsl.Artifact],
                       model: dsl.Output[dsl.Model], evaluation: dsl.Output[dsl.Artifact],
                       promoted: dsl.OutputPath(str), mlflow_uri: str):
    """Step C: compare candidates, apply the quality gate, register the winner in MLflow."""
    return dsl.ContainerSpec(image=IMAGE, command=STEPS,
                             args=["train", "--features", features.path, "--params", tuned_params.path,
                                   "--out-model", model.path, "--out-report", evaluation.path,
                                   "--out-promoted", promoted, "--mlflow-uri", mlflow_uri])
