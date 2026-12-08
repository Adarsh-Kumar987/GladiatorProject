"""Three candidate disposition classifiers, the selection by macro F1, and prediction."""
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline

import config
from modeling.evaluation import evaluate_classifier
from modeling.features import build_preprocessor, prepare_frame, split_features_target

NUMERIC = list(config.DISPOSITION_NUMERIC_FEATURES)
CATEGORICAL = list(config.DISPOSITION_CATEGORICAL_FEATURES)


def _estimator(name):
    if name == "logistic_regression":
        return LogisticRegression(max_iter=config.LOGISTIC_MAX_ITER, class_weight="balanced",
                                  random_state=config.RANDOM_STATE)
    if name == "random_forest":
        return RandomForestClassifier(n_estimators=config.FOREST_TREES,
                                      min_samples_leaf=config.FOREST_MIN_LEAF,
                                      class_weight="balanced", random_state=config.RANDOM_STATE,
                                      n_jobs=-1)
    if name == "neural_network":
        return MLPClassifier(hidden_layer_sizes=config.MLP_HIDDEN_LAYERS, activation="relu",
                             max_iter=config.MLP_MAX_ITER, random_state=config.RANDOM_STATE)
    raise ValueError(f"Unknown disposition candidate: {name}")


def _xy(frame):
    X, y = split_features_target(frame, config.DISPOSITION_FEATURES, config.DISPOSITION_TARGET)
    return prepare_frame(X, NUMERIC, CATEGORICAL), y.astype(str)


def train_disposition_candidates(train_frame):
    X, y = _xy(train_frame)
    candidates = {}
    for name in config.DISPOSITION_CANDIDATES:
        pipeline = Pipeline([
            ("prepare", build_preprocessor(NUMERIC, CATEGORICAL)),
            ("classify", _estimator(name)),
        ])
        pipeline.fit(X, y)
        candidates[name] = pipeline
    return candidates


def select_disposition_model(candidates, eval_frame):
    X, y = _xy(eval_frame)
    metrics_by_name = {}
    best_name = None
    for name, model in candidates.items():
        metrics_by_name[name] = evaluate_classifier(model, X, y)
        if best_name is None or metrics_by_name[name]["macro_f1"] > metrics_by_name[best_name]["macro_f1"]:
            best_name = name
    best = metrics_by_name[best_name]["macro_f1"]
    if best < config.MIN_DISPOSITION_MACRO_F1:
        raise ValueError(f"Best disposition model {best_name} reached macro F1 {best}, "
                         f"below the minimum {config.MIN_DISPOSITION_MACRO_F1}")
    return best_name, metrics_by_name


def predict_disposition(model, feature_row):
    row = prepare_frame(feature_row, NUMERIC, CATEGORICAL)
    probabilities = model.predict_proba(row)[0]
    classes = [str(label) for label in model.classes_]
    best_index = 0
    for index, value in enumerate(probabilities):
        if value > probabilities[best_index]:
            best_index = index
    by_class = dict(zip(classes, probabilities))
    return {
        "predicted_disposition": classes[best_index],
        "confidence": round(float(probabilities[best_index]), 4),
        "probabilities": {label: round(float(by_class.get(label, 0.0)), 4)
                          for label in config.DISPOSITION_LABELS},
    }
