"""Metrics for the classifiers and the regressor."""
import math

import numpy as np
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score, mean_absolute_error,
                             mean_squared_error, r2_score)


def evaluate_classifier(model, X, y):
    predictions = model.predict(X)
    actual = [str(value) for value in y]
    predicted = [str(value) for value in predictions]
    labels = sorted(set(actual) | set(predicted))
    per_class = f1_score(actual, predicted, labels=labels, average=None, zero_division=0)
    return {
        "accuracy": round(float(accuracy_score(actual, predicted)), 4),
        "macro_f1": round(float(f1_score(actual, predicted, average="macro", zero_division=0)), 4),
        "per_class_f1": {label: round(float(score), 4) for label, score in zip(labels, per_class)},
        "confusion_matrix": {
            "labels": labels,
            "matrix": confusion_matrix(actual, predicted, labels=labels).tolist(),
        },
        "rows": int(len(actual)),
    }


def evaluate_regressor(model, X, y):
    actual = np.asarray(y, dtype=float)
    predicted = np.asarray(model.predict(X), dtype=float)
    nonzero = actual != 0
    if nonzero.any():
        mape = float(np.mean(np.abs(actual[nonzero] - predicted[nonzero]) / np.abs(actual[nonzero])) * 100)
    else:
        mape = 0.0
    return {
        "mae": round(float(mean_absolute_error(actual, predicted)), 4),
        "mape": round(mape, 4),
        "rmse": round(math.sqrt(float(mean_squared_error(actual, predicted))), 4),
        "r2": round(float(r2_score(actual, predicted)), 4),
        "rows": int(len(actual)),
    }
