"""Two candidate rework-time regressors, the selection by MAPE, and prediction."""
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline

import config
from modeling.evaluation import evaluate_regressor
from modeling.features import build_preprocessor, prepare_frame, split_features_target

NUMERIC = list(config.REWORK_NUMERIC_FEATURES)
CATEGORICAL = list(config.REWORK_CATEGORICAL_FEATURES)


def _estimator(name):
    if name == "linear_regression":
        return LinearRegression()
    if name == "random_forest_regressor":
        return RandomForestRegressor(n_estimators=config.FOREST_TREES,
                                     min_samples_leaf=config.FOREST_MIN_LEAF,
                                     random_state=config.RANDOM_STATE, n_jobs=-1)
    raise ValueError(f"Unknown rework candidate: {name}")


def _xy(frame):
    X, y = split_features_target(frame, config.REWORK_FEATURES, config.REWORK_TARGET)
    return prepare_frame(X, NUMERIC, CATEGORICAL), y.astype(float)


def train_rework_candidates(train_frame):
    X, y = _xy(train_frame)
    candidates = {}
    for name in config.REWORK_CANDIDATES:
        pipeline = Pipeline([
            ("prepare", build_preprocessor(NUMERIC, CATEGORICAL)),
            ("regress", _estimator(name)),
        ])
        pipeline.fit(X, y)
        candidates[name] = pipeline
    return candidates


def select_rework_model(candidates, eval_frame):
    X, y = _xy(eval_frame)
    metrics_by_name = {}
    best_name = None
    for name, model in candidates.items():
        metrics_by_name[name] = evaluate_regressor(model, X, y)
        if best_name is None or metrics_by_name[name]["mape"] < metrics_by_name[best_name]["mape"]:
            best_name = name
    best = metrics_by_name[best_name]["mape"]
    if best > config.MAX_REWORK_MAPE:
        raise ValueError(f"Best rework model {best_name} reached MAPE {best}, "
                         f"above the maximum {config.MAX_REWORK_MAPE}")
    return best_name, metrics_by_name


def predict_rework_minutes(model, feature_row):
    row = prepare_frame(feature_row, NUMERIC, CATEGORICAL)
    return round(float(model.predict(row)[0]), 2)
