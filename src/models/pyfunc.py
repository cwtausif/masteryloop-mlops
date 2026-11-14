"""MLflow pyfunc wrapper so any MasteryModel can be logged, registered and loaded the same way."""
from __future__ import annotations

import mlflow.pyfunc


class MasteryPyfunc(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        import joblib

        self.model = joblib.load(context.artifacts["model"])

    def predict(self, context, model_input, params=None):
        return self.model.predict(model_input)
