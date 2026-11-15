"""Step A: ingest base + live data, validate, build features."""
from kfp import dsl

from components.common import IMAGE, STEPS


@dsl.container_component
def preprocess(features: dsl.Output[dsl.Dataset], quality_report: dsl.Output[dsl.Artifact]):
    return dsl.ContainerSpec(image=IMAGE, command=STEPS,
                             args=["prepare", "--out-features", features.path, "--out-quality", quality_report.path])
