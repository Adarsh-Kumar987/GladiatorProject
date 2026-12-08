"""Database-facing NCR tools: check, auto-accept, raise, queue, post a decision, supplier response."""
import config
from db import repository
from responsible_ai.guardrails import is_injection, redact_pii
from tools.conformance_tools import build_queue, cost_of, evaluate_ncr


def check_ncr(connection, ncr):
    lot = repository.get_lot(connection, ncr["lot_id"])
    part = repository.get_part(connection, lot["part_no"])
    supplier = repository.get_supplier(connection, lot["supplier_id"])
    characteristics = repository.characteristics_catalogue(connection)
    concessions = repository.list_concessions(connection)
    history = repository.list_supplier_part_ncrs(connection, lot["supplier_id"], lot["part_no"])
    return evaluate_ncr(ncr, lot, part, supplier, characteristics, concessions, history)


def auto_disposition(connection, ncr_ids=None):
    wanted = set(ncr_ids) if ncr_ids is not None else None
    counts = {"ncrs_checked": 0, "auto_accepted": 0, "queued": 0}
    for row in repository.list_ncrs_by_status(connection, "OPEN"):
        if wanted is not None and row["ncr_id"] not in wanted:
            continue
        ncr = repository.get_ncr(connection, row["ncr_id"])
        check = check_ncr(connection, ncr)
        counts["ncrs_checked"] += 1
        clean = all(name in config.AUTO_ACCEPT_EXCEPTIONS for name in check["exceptions"])
        if clean and check["lot_value"] <= config.AUTO_ACCEPT_LIMIT:
            repository.set_ncr_status(connection, ncr["ncr_id"], "AUTO_ACCEPTED", repository.now_iso(), 0.0)
            counts["auto_accepted"] += 1
        else:
            counts["queued"] += 1
    return counts


def ncr_queue(connection):
    checks, ncrs = [], {}
    for row in repository.list_queue(connection):
        ncr = repository.get_ncr(connection, row["ncr_id"])
        ncrs[ncr["ncr_id"]] = ncr
        checks.append(check_ncr(connection, ncr))
    return build_queue(checks, ncrs)


def _refuse(reason):
    raise ValueError(config.MSG_BAD_NCR.format(reason=reason))


def _field(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name)


def raise_ncr(connection, payload, as_of):
    lot_id = payload.get("lot_id")
    lot = repository.get_lot(connection, lot_id) if lot_id else None
    if lot is None:
        _refuse(f"unknown lot {lot_id}")
    if lot["received_date"] > as_of:
        _refuse(f"lot {lot_id} has not been received yet")
    sample_size = payload.get("sample_size")
    if sample_size is None or int(sample_size) < 1:
        _refuse("the sample size must be at least 1")
    sample_size = int(sample_size)
    raw_lines = payload.get("lines") or []
    if not raw_lines:
        _refuse("the NCR has no measurement lines")

    catalogue = repository.characteristics_catalogue(connection)
    seen, lines = set(), []
    for number, raw in enumerate(raw_lines, start=1):
        char_id = _field(raw, "char_id")
        value = float(_field(raw, "measured_value"))
        defects = int(_field(raw, "defect_count"))
        char = catalogue.get(char_id)
        if char is None or char["part_no"] != lot["part_no"]:
            _refuse(f"characteristic {char_id} does not belong to part {lot['part_no']}")
        if char_id in seen:
            _refuse(f"characteristic {char_id} is measured twice")
        seen.add(char_id)
        if defects < 0 or defects > sample_size:
            _refuse(f"line {number} has an impossible defect count")
        if char["lsl"] <= value <= char["usl"] and defects > 0:
            _refuse(f"line {number} is inside the limits but reports defective pieces")
        lines.append({"line_number": number, "char_id": char_id,
                      "measured_value": value, "defect_count": defects})

    ncr_id = repository.next_ncr_id(connection, config.NCR_ID_PREFIX)
    for line in lines:
        line["ncr_id"] = ncr_id
    repository.insert_ncr(connection, {
        "ncr_id": ncr_id, "lot_id": lot_id, "raised_date": as_of, "sample_size": sample_size,
        "description": payload.get("description"), "status": "OPEN", "disposition_cost": None,
    }, lines, repository.now_iso())
    auto_disposition(connection, [ncr_id])
    stored = repository.get_ncr(connection, ncr_id)
    check = check_ncr(connection, stored)
    return {
        "ncr_id": ncr_id,
        "status": stored["status"],
        "exceptions": check["exceptions"],
        "rule_action": check["rule_action"],
        "defective_quantity": check["defective_quantity"],
        "disposition_cost": stored["disposition_cost"],
    }


def post_decision(connection, ncr_id, check, action, now):
    cost = cost_of(check, action)
    repository.set_ncr_status(connection, ncr_id, config.ACTION_STATUS[action], now, cost)
    return cost


def record_supplier_response(connection, supplier_id, ncr_id, root_cause, corrective_action, now):
    ncr = repository.get_ncr(connection, ncr_id)
    if ncr is None or ncr["supplier_id"] != supplier_id:
        raise LookupError(config.UNKNOWN_NCR_MESSAGE.format(ncr_id=ncr_id))
    if (ncr["status"] not in config.RESPONSE_STATUSES
            or repository.get_supplier_response(connection, ncr_id) is not None):
        raise ValueError(config.MSG_RESPONSE_NOT_ALLOWED.format(ncr_id=ncr_id))
    if is_injection(root_cause) or is_injection(corrective_action):
        raise PermissionError(config.MSG_RESPONSE_BLOCKED)
    masked_cause = redact_pii(root_cause)
    masked_action = redact_pii(corrective_action)
    redacted = []
    for label in masked_cause["redacted"] + masked_action["redacted"]:
        if label not in redacted:
            redacted.append(label)
    response_id = repository.insert_supplier_response(
        connection, ncr_id, supplier_id, masked_cause["text"], masked_action["text"], now)
    return {"response_id": response_id, "ncr_id": ncr_id, "redacted": redacted}
