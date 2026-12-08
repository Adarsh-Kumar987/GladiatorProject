"""Builds and writes the data-quality report of the six cleaned tables."""
import json
from pathlib import Path

import pandas as pd


def build_quality_report(datasets):
    report = {}
    for name, (frame, counts, target) in datasets.items():
        removed = (counts.get("duplicates_removed", 0) + counts.get("missing_target_removed", 0)
                   + counts.get("empty_text_removed", 0))
        if counts["rows_raw"] != counts["rows_clean"] + removed:
            raise ValueError(f"{name} does not account for every raw row")
        gaps = frame.isna().sum()
        entry = {
            "counts": {key: int(value) for key, value in counts.items()},
            "missing_after_cleaning": {column: int(count) for column, count in gaps.items() if count > 0},
        }
        values = frame[target]
        if target == "rework_minutes" or pd.api.types.is_numeric_dtype(values):
            numbers = pd.to_numeric(values, errors="coerce").dropna().astype(float)
            entry["target_summary"] = {
                "min": float(numbers.min()),
                "mean": round(float(numbers.mean()), 2),
                "median": float(numbers.median()),
                "max": float(numbers.max()),
            }
        else:
            distribution = values.value_counts()
            entry["target_distribution"] = {str(label): int(distribution[label])
                                            for label in sorted(distribution.index)}
        report[name] = entry
    return report


def write_report(report, path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return target
