"""Turns the six raw text extracts into typed, de-duplicated tables."""
import math
import re
from datetime import datetime

import pandas as pd

import config

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _missing(value):
    """True for None and for a pandas gap (NaN / NA)."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- value parsers
def normalise_missing(frame, missing_tokens):
    """Strip every value; a value whose lower-case form is a missing token becomes None."""
    tokens = {str(token).strip().lower() for token in missing_tokens}
    result = frame.copy().astype(object)

    def fix(value):
        if _missing(value):
            return None
        text = str(value).strip()
        return None if text.lower() in tokens else text

    for column in result.columns:
        result[column] = result[column].map(fix).astype(object)
    return result


def standardise_label(value, aliases):
    """Map a spelling through an alias table after normalising case and separators."""
    if _missing(value):
        return None
    key = re.sub(r"[\s\-_]+", " ", str(value).lower()).strip()
    if key in aliases:
        return aliases[key]
    raise ValueError(f"Unknown label: {value}")


def parse_date(value, plant):
    """Read a date in the plant's notation (ISO from any plant); YYYY-MM-DD or None."""
    if _missing(value):
        return None
    text = str(value).strip()
    try:
        if _ISO_DATE.match(text):
            return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")
        date_format = config.SOURCE_DATE_FORMATS.get(plant) if plant is not None else None
        if date_format is None:
            return None
        return datetime.strptime(text, date_format).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None


def parse_amount(value):
    """Read an Indian money amount (Rs, INR, rupee sign, lakh, k ...) as a float."""
    if _missing(value):
        return None
    text = str(value).lower()
    for marker in sorted(config.CURRENCY_MARKERS, key=len, reverse=True):
        text = text.replace(str(marker).lower(), "")
    text = text.strip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    multiplier = 1.0
    words = sorted(config.AMOUNT_MULTIPLIERS, key=len, reverse=True)
    pattern = r"^(.*?\d)\s*(" + "|".join(re.escape(str(word).lower()) for word in words) + r")$"
    match = re.match(pattern, text)
    if match:
        text = match.group(1)
        multiplier = float(config.AMOUNT_MULTIPLIERS[match.group(2)])
    text = text.replace(",", "").replace(" ", "")
    try:
        amount = float(text)
    except ValueError:
        return None
    if math.isnan(amount) or math.isinf(amount):
        return None
    amount *= multiplier
    if negative:
        amount = -amount
    return round(amount, 2)


def parse_number(value, integer=False):
    """The first number in the text, commas removed; with integer=True a whole number or None."""
    if _missing(value):
        return None
    match = _NUMBER.search(str(value).replace(",", ""))
    if not match:
        return None
    number = float(match.group(0))
    if integer:
        if not number.is_integer():
            return None
        return int(number)
    return number


def parse_flag(value):
    """TRUE_TOKENS -> 1, FALSE_TOKENS -> 0, anything else None."""
    if _missing(value):
        return None
    text = str(value).strip().lower()
    if text in {str(token).lower() for token in config.TRUE_TOKENS}:
        return 1
    if text in {str(token).lower() for token in config.FALSE_TOKENS}:
        return 0
    return None


def parse_rate(value):
    """2.4% and 0.024 both become 0.024."""
    number = parse_number(value)
    if number is None:
        return None
    if "%" in str(value):
        number = number / 100
    return round(number, 4)


def parse_time(value):
    """A clock time (09:10, 9.10, 0910, 0910 hrs) as minutes after midnight, or None."""
    if _missing(value):
        return None
    match = re.fullmatch(config.TIME_PATTERN, str(value).strip().lower())
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        return None
    return hours * 60 + minutes


def days_between(start, end):
    """end minus start in days, or None when either is missing."""
    if _missing(start) or _missing(end):
        return None
    return (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days


# ---------------------------------------------------------------- helpers
def _non_negative_int(value):
    number = parse_number(value, integer=True)
    if number is None or number < 0:
        return None
    return number


def _drop_duplicates(frame, key):
    before = len(frame)
    frame = frame.drop_duplicates(subset=[key], keep="first")
    return frame, before - len(frame)


def _label_column(frame, column, aliases):
    frame[column] = frame[column].map(lambda value: standardise_label(value, aliases)).astype(object)


def _dates(frame, column):
    frame[column] = [parse_date(value, plant) for value, plant in zip(frame[column], frame["plant"])]


def _as_int(series):
    return pd.array([None if _missing(value) else int(value) for value in series], dtype="Int64")


def _as_float(series):
    return pd.Series([float("nan") if _missing(value) else float(value) for value in series],
                     index=series.index, dtype="float64")


# ---------------------------------------------------------------- table cleaners
def clean_dispositions(raw_frame):
    counts = {"rows_raw": int(len(raw_frame))}
    frame = normalise_missing(raw_frame, config.MISSING_TOKENS)
    frame, counts["duplicates_removed"] = _drop_duplicates(frame, "ncr_ref")

    _label_column(frame, "plant", config.PLANT_ALIASES)
    _label_column(frame, "part_family", config.PART_FAMILY_ALIASES)
    _label_column(frame, "primary_exception", config.EXCEPTION_ALIASES)
    _label_column(frame, "criticality", config.CRITICALITY_ALIASES)
    _label_column(frame, "disposition", config.DISPOSITION_ALIASES)
    before = len(frame)
    frame = frame[frame["disposition"].notna()].copy()
    counts["missing_target_removed"] = before - len(frame)

    _dates(frame, "received_on")
    _dates(frame, "raised_on")
    for column in ("lot_qty", "supplier_ppm_6m", "prior_ncrs_90d"):
        frame[column] = frame[column].map(_non_negative_int).astype(object)
    frame["lot_value"] = frame["lot_value"].map(parse_amount).astype(object)
    frame["defect_rate"] = frame["defect_rate"].map(parse_rate).astype(object)
    frame["max_excess_pct"] = frame["max_excess_pct"].map(parse_number).astype(object)
    frame["reworkable"] = frame["reworkable"].map(parse_flag).astype(object)

    detect = []
    for received, raised in zip(frame["received_on"], frame["raised_on"]):
        days = days_between(received, raised)
        detect.append(days if days is not None and days >= 0 else None)
    frame["days_to_detect"] = detect

    estimates = []
    for quantity, rate in zip(frame["lot_qty"], frame["defect_rate"]):
        if _missing(quantity) or _missing(rate):
            estimates.append(None)
        else:
            estimates.append(min(int(quantity), math.ceil(round(quantity * rate, 6))))
    frame["defective_est"] = estimates

    for column in ("lot_qty", "supplier_ppm_6m", "prior_ncrs_90d", "reworkable",
                   "days_to_detect", "defective_est"):
        frame[column] = _as_int(frame[column])
    for column in ("lot_value", "defect_rate", "max_excess_pct"):
        frame[column] = _as_float(frame[column])

    frame = frame[list(config.DISPOSITION_CLEAN_COLUMNS)].reset_index(drop=True)
    counts["rows_clean"] = int(len(frame))
    return frame, counts


def clean_rework(raw_frame):
    counts = {"rows_raw": int(len(raw_frame))}
    frame = normalise_missing(raw_frame, config.MISSING_TOKENS)
    frame, counts["duplicates_removed"] = _drop_duplicates(frame, "job_ref")

    _label_column(frame, "plant", config.PLANT_ALIASES)
    _label_column(frame, "part_family", config.PART_FAMILY_ALIASES)
    _label_column(frame, "defect_type", config.DEFECT_TYPE_ALIASES)
    _dates(frame, "done_on")
    frame["pieces"] = frame["pieces"].map(_non_negative_int).astype(object)
    frame["excess_pct"] = frame["excess_pct"].map(parse_number).astype(object)
    frame["start_time"] = frame["start_time"].map(parse_time).astype(object)
    frame["end_time"] = frame["end_time"].map(parse_time).astype(object)

    minutes = []
    for start, end in zip(frame["start_time"], frame["end_time"]):
        if not _missing(start) and not _missing(end) and end > start:
            minutes.append(end - start)
        else:
            minutes.append(None)
    frame["rework_minutes"] = minutes
    before = len(frame)
    frame = frame[frame["rework_minutes"].notna()].copy()
    counts["missing_target_removed"] = before - len(frame)

    for column in ("pieces", "start_time", "end_time", "rework_minutes"):
        frame[column] = _as_int(frame[column])
    frame["excess_pct"] = _as_float(frame["excess_pct"])

    frame = frame[list(config.REWORK_CLEAN_COLUMNS)].reset_index(drop=True)
    counts["rows_clean"] = int(len(frame))
    return frame, counts


def clean_note(text):
    """Lower-case, digit runs to the number token, other symbols to spaces, whitespace collapsed."""
    if _missing(text):
        return ""
    result = str(text).lower()
    result = re.sub(config.TEXT_NUMBER_PATTERN, f" {config.TEXT_NUMBER_TOKEN} ", result)
    result = re.sub(r"[^a-z0-9]+", " ", result)
    return re.sub(r"\s+", " ", result).strip()


def clean_notes(raw_frame):
    counts = {"rows_raw": int(len(raw_frame))}
    frame = normalise_missing(raw_frame, config.MISSING_TOKENS)
    frame, counts["duplicates_removed"] = _drop_duplicates(frame, "note_id")

    _label_column(frame, "plant", config.PLANT_ALIASES)
    _label_column(frame, "defect_type", config.DEFECT_TYPE_ALIASES)
    before = len(frame)
    frame = frame[frame["defect_type"].notna()].copy()
    counts["missing_target_removed"] = before - len(frame)

    _dates(frame, "written_on")
    frame["note_text"] = frame["note"].map(clean_note)
    before = len(frame)
    frame = frame[frame["note_text"] != ""].copy()
    counts["empty_text_removed"] = before - len(frame)

    frame = frame[list(config.NOTE_CLEAN_COLUMNS)].reset_index(drop=True)
    counts["rows_clean"] = int(len(frame))
    return frame, counts
