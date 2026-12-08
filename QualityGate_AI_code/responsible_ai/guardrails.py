"""PII masking and prompt-injection screening for every path into or out of a model."""
import re

import config


def _patterns():
    items = config.PII_PATTERNS.items() if isinstance(config.PII_PATTERNS, dict) else config.PII_PATTERNS
    return [(label, re.compile(pattern) if isinstance(pattern, str) else pattern) for label, pattern in items]


def redact_pii(text):
    """Mask EMAIL, GSTIN, PAN, AADHAAR and PHONE in that order; one label per replacement."""
    result = "" if text is None else str(text)
    redacted = []
    for label, pattern in _patterns():
        result, count = pattern.subn(f"[{label}]", result)
        redacted.extend([label] * count)
    return {"text": result, "redacted": redacted}


def is_injection(text):
    lowered = ("" if text is None else str(text)).lower()
    return any(str(phrase).lower() in lowered for phrase in config.INJECTION_PATTERNS)


def screen_input(text):
    masked = redact_pii(text)
    if is_injection(text):
        return {"allowed": False, "reason": "injection", "text": masked["text"], "redacted": masked["redacted"]}
    return {"allowed": True, "reason": None, "text": masked["text"], "redacted": masked["redacted"]}


def screen_output(text):
    return redact_pii(text)["text"]
