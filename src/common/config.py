"""Config loading helpers shared by every module."""
from __future__ import annotations

from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


@cache
def load_yaml(name: str) -> dict:
    with open(ROOT / "configs" / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def pipeline_cfg() -> dict:
    return load_yaml("pipeline_config.yaml")


def model_cfg() -> dict:
    return load_yaml("model_params.yaml")


def path(rel: str) -> Path:
    """Resolve a repo-relative path from the config."""
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
