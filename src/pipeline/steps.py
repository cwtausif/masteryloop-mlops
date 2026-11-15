"""Pipeline steps as commands, so Kubeflow components and Airflow tasks run the same code.

Each step reads its inputs from given paths, runs the normal project code, and writes its outputs to
given paths (that is how Kubeflow passes artifacts between containers):

  python -m src.pipeline.steps prepare --out-features F --out-quality Q
  python -m src.pipeline.steps tune    --features F --out-params P
  python -m src.pipeline.steps train   --features F --params P --out-model M --out-report R --out-promoted D
  python -m src.pipeline.steps publish --model M --report R

`--mlflow-uri` on tune/train sends runs to a tracking server (DagsHub or the compose MLflow).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from src.common.config import ROOT, path, pipeline_cfg


def _copy(src: str | Path, dst: str | Path) -> None:
    if Path(src).resolve() == Path(dst).resolve():
        return  # already in place (e.g. running the steps by hand inside the repo)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def prepare(out_features: str, out_quality: str) -> None:
    """Ingest base + live data, validate (stop on failure), build features."""
    from src.data import ingest, validate
    from src.features import build

    cfg = pipeline_cfg()["data"]
    if cfg["source"] == "simulated" and not (ROOT / cfg["simulated_path"]).exists():
        from src.data import simulate

        sys.argv = ["simulate"]
        simulate.main()
    ingest.main()
    report = validate.validate(validate.load_raw())
    _write_json(out_quality, report)
    if not report["passed"]:
        raise SystemExit(f"data validation failed: {report['errors']}")
    build.main()
    _copy(ROOT / cfg["processed_path"], out_features)


def tune(features: str, out_params: str) -> None:
    from src.models import tune as tune_mod

    _copy(features, path(pipeline_cfg()["data"]["processed_path"]))
    tune_mod.main()
    _copy(ROOT / tune_mod.TUNED_PATH, out_params)


def train(features: str, params: str, out_model: str, out_report: str, out_promoted: str) -> None:
    from src.models import train as train_mod

    _copy(features, path(pipeline_cfg()["data"]["processed_path"]))
    _copy(params, path(train_mod.TUNED_PATH))
    report = train_mod.main()
    _copy(ROOT / pipeline_cfg()["registry"]["report_path"], out_report)
    if report["promoted"]:
        _copy(ROOT / train_mod.PROD, out_model)
    else:
        Path(out_model).parent.mkdir(parents=True, exist_ok=True)
        Path(out_model).write_bytes(b"")  # nothing promoted; empty artifact keeps the graph valid
    Path(out_promoted).parent.mkdir(parents=True, exist_ok=True)
    Path(out_promoted).write_text("true" if report["promoted"] else "false", encoding="utf-8")


def publish(model: str, report: str) -> dict:
    """Make the promoted model available to the API: S3 if MODEL_BUCKET is set, else the local folder."""
    rep = json.loads(Path(report).read_text(encoding="utf-8"))
    if not rep.get("promoted"):
        return {"published": False, "reason": "candidate was not promoted"}
    bucket = os.environ.get("MODEL_BUCKET")
    if bucket:
        import boto3

        key = f"models/mastery/{rep['evaluated_at'].replace(':', '')}/mastery_model.joblib"
        s3 = boto3.client("s3")
        s3.upload_file(model, bucket, key)
        s3.upload_file(model, bucket, "models/mastery/production/mastery_model.joblib")
        out = {"published": True, "target": f"s3://{bucket}/{key}"}
    else:
        _copy(model, ROOT / "models/production/mastery_model.joblib")
        out = {"published": True, "target": "models/production/mastery_model.joblib"}
    print(json.dumps(out))
    return out


def _write_json(target: str, obj: dict) -> None:
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m src.pipeline.steps")
    sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--out-features", required=True)
    p.add_argument("--out-quality", required=True)
    t = sub.add_parser("tune")
    t.add_argument("--features", required=True)
    t.add_argument("--out-params", required=True)
    t.add_argument("--mlflow-uri", default="")
    r = sub.add_parser("train")
    for a in ("--features", "--params", "--out-model", "--out-report", "--out-promoted"):
        r.add_argument(a, required=True)
    r.add_argument("--mlflow-uri", default="")
    pub = sub.add_parser("publish")
    pub.add_argument("--model", required=True)
    pub.add_argument("--report", required=True)
    a = ap.parse_args(argv)
    if getattr(a, "mlflow_uri", ""):
        os.environ["MLFLOW_TRACKING_URI"] = a.mlflow_uri
    if a.step == "prepare":
        prepare(a.out_features, a.out_quality)
    elif a.step == "tune":
        tune(a.features, a.out_params)
    elif a.step == "train":
        train(a.features, a.params, a.out_model, a.out_report, a.out_promoted)
    else:
        publish(a.model, a.report)


if __name__ == "__main__":
    main()
