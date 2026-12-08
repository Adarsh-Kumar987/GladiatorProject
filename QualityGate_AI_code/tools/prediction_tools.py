"""Runs the three models on a checked NCR and derives the risk band."""
import config
from data_pipeline.cleaning import clean_note
from modeling.disposition_model import predict_disposition
from modeling.features import ncr_feature_row, rework_feature_row
from modeling.note_model import classify_note
from modeling.rework_model import predict_rework_minutes

HIGH_RISK_EXCEPTIONS = ["SUSPICIOUS_DESCRIPTION", "UNAPPROVED_SUPPLIER", "CRITICAL_CHARACTERISTIC", "REPEAT_DEFECT"]


def risk_band(exceptions, rework_overrun, narrative_mismatch):
    if any(name in HIGH_RISK_EXCEPTIONS for name in exceptions) or (rework_overrun and narrative_mismatch):
        return config.RISK_HIGH
    if rework_overrun or narrative_mismatch or "LATE_DETECTION" in exceptions:
        return config.RISK_MEDIUM
    return config.RISK_LOW


def predict_ncr_outcomes(disposition_model, rework_model, note_model, ncr, check, supplier):
    disposition = predict_disposition(disposition_model, ncr_feature_row(check, supplier))
    if check["defective_quantity"] == 0:
        predicted_minutes = 0.0
    else:
        predicted_minutes = float(predict_rework_minutes(rework_model, rework_feature_row(check)))
    standard_minutes = float(check["standard_rework_minutes"])
    rework_overrun = bool(standard_minutes > 0 and
                          predicted_minutes > round(standard_minutes * config.REWORK_OVERRUN_RATIO, 2))
    if "SUSPICIOUS_DESCRIPTION" in check["exceptions"]:
        note_type, note_confidence = config.UNCLEAR_TYPE, 0.0
    else:
        note = classify_note(note_model, clean_note(ncr.get("description")))
        note_type, note_confidence = note["defect_type"], float(note["confidence"])
    narrative_mismatch = bool(note_type != config.UNCLEAR_TYPE and check["defect_types"]
                              and note_type not in check["defect_types"])
    return {
        "predicted_disposition": disposition["predicted_disposition"],
        "confidence": float(disposition["confidence"]),
        "probabilities": disposition["probabilities"],
        "agrees_with_rules": disposition["predicted_disposition"] == check["rule_action"],
        "predicted_minutes": predicted_minutes,
        "standard_minutes": standard_minutes,
        "rework_overrun": rework_overrun,
        "note_type": note_type,
        "note_confidence": note_confidence,
        "narrative_mismatch": narrative_mismatch,
        "risk_band": risk_band(check["exceptions"], rework_overrun, narrative_mismatch),
    }
