"""Feature selection, the shared preprocessor, and one-row feature frames for a checked NCR."""
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

import config


def split_features_target(frame, feature_columns, target_column):
    for name in feature_columns:
        if name in config.IDENTIFIER_COLUMNS:
            raise ValueError(f"Identifier used as a feature: {name}")
    missing = [name for name in list(feature_columns) + [target_column] if name not in frame.columns]
    if missing:
        raise ValueError(f"Missing columns: {', '.join(missing)}")
    return frame[list(feature_columns)].copy(), frame[target_column].copy()


def build_preprocessor(numeric_features, categorical_features):
    numeric = Pipeline([
        ("impute", SimpleImputer(strategy="median")),
        ("scale", StandardScaler()),
    ])
    categorical = Pipeline([
        ("impute", SimpleImputer(strategy="most_frequent")),
        ("encode", OneHotEncoder(handle_unknown="ignore")),
    ])
    return ColumnTransformer(
        transformers=[
            ("numeric", numeric, list(numeric_features)),
            ("categorical", categorical, list(categorical_features)),
        ],
        remainder="drop",
    )


def prepare_frame(frame, numeric_features, categorical_features):
    """Numeric columns as floats (gaps as NaN) and categorical columns as objects (gaps as NaN)."""
    prepared = frame.copy()
    for column in numeric_features:
        if column in prepared.columns:
            prepared[column] = pd.to_numeric(prepared[column], errors="coerce").astype(float)
    for column in categorical_features:
        if column in prepared.columns:
            prepared[column] = prepared[column].astype(object).where(prepared[column].notna(), float("nan"))
    return prepared


def ncr_feature_row(check, supplier):
    values = {
        "lot_qty": check["lot_quantity"],
        "lot_value": check["lot_value"],
        "defect_rate": check["defect_rate"],
        "max_excess_pct": check["max_excess_pct"],
        "supplier_ppm_6m": supplier["ppm_6m"],
        "prior_ncrs_90d": check["prior_ncrs_90d"],
        "reworkable": check["all_reworkable"],
        "days_to_detect": check["days_to_detect"],
        "defective_est": check["defective_quantity"],
        "primary_exception": check["primary_exception"],
        "plant": check["plant"],
        "part_family": check["part_family"],
        "criticality": check["worst_criticality"],
    }
    return pd.DataFrame([[values[column] for column in config.DISPOSITION_FEATURES]],
                        columns=list(config.DISPOSITION_FEATURES))


def rework_feature_row(check):
    values = {
        "pieces": check["defective_quantity"],
        "excess_pct": check["max_excess_pct"],
        "part_family": check["part_family"],
        "defect_type": check["main_defect_type"],
        "plant": check["plant"],
    }
    return pd.DataFrame([[values[column] for column in config.REWORK_FEATURES]],
                        columns=list(config.REWORK_FEATURES))
