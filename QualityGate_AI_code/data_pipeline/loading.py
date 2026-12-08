"""Reads a raw extract as text and checks its columns."""
from pathlib import Path

import pandas as pd


def load_raw_csv(file_path, expected_columns):
    """Read every value as text; refuse a missing file or a missing column."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Raw file not found: {file_path}")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    missing = [column for column in expected_columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{path.name} is missing columns: {', '.join(missing)}")
    return frame[list(expected_columns)].copy()
