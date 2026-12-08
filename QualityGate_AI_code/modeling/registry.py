"""Saves and loads the trained pipelines and writes the model metrics."""
import json
from pathlib import Path

import joblib

import config


def _model_path(name):
    return Path(config.MODEL_DIRECTORY) / f"{name}.joblib"


def save_model(model, name):
    path = _model_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    return path


def load_model(name):
    path = _model_path(name)
    if not path.exists():
        raise FileNotFoundError(f"Model {name} not found - run run_model_training.py first")
    return joblib.load(path)


def write_metrics(metrics, path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return target
