"""Step D: package and publish the promoted model (S3 when MODEL_BUCKET is set)."""
from kfp import dsl

from components.common import IMAGE, STEPS


@dsl.container_component
def publish_model(model: dsl.Input[dsl.Model], evaluation: dsl.Input[dsl.Artifact]):
    return dsl.ContainerSpec(image=IMAGE, command=STEPS,
                             args=["publish", "--model", model.path, "--report", evaluation.path])
