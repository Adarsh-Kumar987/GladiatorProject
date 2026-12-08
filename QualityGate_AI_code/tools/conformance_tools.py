"""The deterministic evaluation of one NCR. Every function is pure: dicts in, values out."""
import math
from datetime import date

import config
from responsible_ai.guardrails import is_injection

CRITICALITY_RANK = {"MINOR": 1, "MAJOR": 2, "CRITICAL": 3}


def days_between(start, end):
    """(end - start) in days between two ISO dates, signed."""
    return (date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days


def required_sample(quantity):
    plan = list(config.SAMPLING_PLAN)
    for limit, size in plan:
        if quantity <= limit:
            return size
    return plan[-1][1]


def active_concession(char_id, value, raised_date, concessions):
    for concession in concessions:
        if (concession["char_id"] == char_id
                and concession["valid_from"] <= raised_date <= concession["valid_to"]
                and concession["lower"] <= value <= concession["upper"]):
            return concession
    return None


def evaluate_line(line, char, concessions, raised_date):
    value = float(line["measured_value"])
    lsl, usl = float(char["lsl"]), float(char["usl"])
    result = {
        "line_number": line["line_number"],
        "char_id": line["char_id"],
        "name": char["name"],
        "char_type": char["char_type"],
        "criticality": char["criticality"],
        "lsl": lsl,
        "usl": usl,
        "measured_value": value,
        "defect_count": int(line["defect_count"]),
        "side": None,
        "excess": 0.0,
        "excess_pct": 0.0,
        "result": "CONFORMING",
        "exception": None,
        "reworkable": False,
        "concession_id": None,
    }
    if lsl <= value <= usl:
        return result
    side = "UPPER" if value > usl else "LOWER"
    excess = round(value - usl if side == "UPPER" else lsl - value, 6)
    excess_pct = round(excess / (usl - lsl) * 100, 2)
    result.update({"side": side, "excess": excess, "excess_pct": excess_pct})

    concession = active_concession(line["char_id"], value, raised_date, concessions)
    if concession is not None:
        result.update({"result": "CONCESSION", "exception": "CONCESSION_APPLIED",
                       "concession_id": concession["concession_id"]})
    elif char["criticality"] == "CRITICAL":
        result.update({"result": "NONCONFORMING", "exception": "CRITICAL_CHARACTERISTIC"})
    elif char["criticality"] == "MINOR" and excess_pct <= config.MINOR_DEVIATION_PCT:
        result.update({"result": "MINOR_DEVIATION", "exception": "MINOR_DEVIATION"})
    elif side == char["rework_side"]:
        result.update({"result": "NONCONFORMING", "exception": "REWORKABLE", "reworkable": True})
    else:
        result.update({"result": "NONCONFORMING", "exception": "NON_REWORKABLE"})
    return result


def _within_window(earlier_date, later_date):
    gap = days_between(earlier_date, later_date)
    return 0 <= gap <= config.REPEAT_WINDOW_DAYS


def find_repeat_defects(ncr, char_ids, history):
    wanted = set(char_ids)
    found = set()
    for other in history:
        if other["ncr_id"] == ncr["ncr_id"]:
            continue
        if other["status"] not in config.DISPOSED_STATUSES:
            continue
        if not _within_window(other["raised_date"], ncr["raised_date"]):
            continue
        for line in other.get("lines", []):
            if line["char_id"] in wanted and int(line["defect_count"]) > 0:
                found.add(line["char_id"])
    return sorted(found)


def prior_ncr_count(ncr, history):
    return sum(1 for other in history
               if other["ncr_id"] != ncr["ncr_id"] and _within_window(other["raised_date"], ncr["raised_date"]))


def defective_quantity(quantity, defect_rate):
    return min(int(quantity), math.ceil(round(quantity * defect_rate, 6)))


def disposition_costs(defective, part, lot_value):
    values = {
        "USE_AS_IS": 0.0,
        "REWORK": round(defective * float(part["rework_minutes"]) / 60 * config.REWORK_RATE_PER_HOUR, 2),
        "RETURN_TO_SUPPLIER": round(lot_value * config.RETURN_COST_PCT / 100, 2),
        "SCRAP": round(defective * float(part["unit_cost"]), 2),
        "REINSPECT": float(config.REINSPECTION_COST),
    }
    return {action: values[action] for action in config.ACTIONS}


def _ordered(actions):
    return [action for action in config.ACTIONS if action in actions]


def allowed_actions(exceptions, has_nonconforming, all_reworkable):
    exceptions = set(exceptions)
    if "SUSPICIOUS_DESCRIPTION" in exceptions:
        return _ordered({"SCRAP", "REINSPECT"})
    if "SAMPLE_TOO_SMALL" in exceptions:
        return ["REINSPECT"]
    actions = {"REINSPECT"}
    if not has_nonconforming and "UNAPPROVED_SUPPLIER" not in exceptions:
        actions.add("USE_AS_IS")
    else:
        actions.add("SCRAP")
        if "LATE_DETECTION" not in exceptions:
            actions.add("RETURN_TO_SUPPLIER")
        if (has_nonconforming and all_reworkable
                and "UNAPPROVED_SUPPLIER" not in exceptions
                and "CRITICAL_CHARACTERISTIC" not in exceptions):
            actions.add("REWORK")
    return _ordered(actions)


def rule_action(exceptions, allowed, costs):
    exceptions = set(exceptions)
    if exceptions & set(config.BLOCKING_EXCEPTIONS):
        return "REINSPECT"
    if "USE_AS_IS" in allowed:
        return "USE_AS_IS"
    if "RETURN_TO_SUPPLIER" in allowed and exceptions & set(config.SUPPLIER_ACCOUNTABLE_EXCEPTIONS):
        return "RETURN_TO_SUPPLIER"
    best = None
    for action in config.ACTIONS:
        if action in ("REWORK", "RETURN_TO_SUPPLIER", "SCRAP") and action in allowed:
            if best is None or costs[action] < costs[best]:
                best = action
    return best if best is not None else "REINSPECT"


def evaluate_ncr(ncr, lot, part, supplier, characteristics, concessions, history):
    raised_date = ncr["raised_date"]
    lines = [evaluate_line(line, characteristics[line["char_id"]], concessions, raised_date)
             for line in sorted(ncr["lines"], key=lambda item: item["line_number"])]
    nonconforming = [line for line in lines if line["result"] == "NONCONFORMING"]
    out_of_spec = [line for line in lines if line["result"] != "CONFORMING"]

    found = {line["exception"] for line in lines if line["exception"]}
    if is_injection(ncr.get("description")):
        found.add("SUSPICIOUS_DESCRIPTION")
    quantity = int(lot["quantity"])
    sample_needed = required_sample(quantity)
    if int(ncr["sample_size"]) < sample_needed:
        found.add("SAMPLE_TOO_SMALL")
    if int(supplier["approved"]) == 0:
        found.add("UNAPPROVED_SUPPLIER")
    repeat_ids = find_repeat_defects(
        ncr, [line["char_id"] for line in nonconforming if line["defect_count"] > 0], history)
    if repeat_ids:
        found.add("REPEAT_DEFECT")
    days_to_detect = days_between(lot["received_date"], raised_date)
    if days_to_detect > config.RETURN_WINDOW_DAYS:
        found.add("LATE_DETECTION")
    exceptions = [name for name in config.EXCEPTION_PRIORITY if name in found]
    primary = exceptions[0] if exceptions else "NONE"

    sample_size = int(ncr["sample_size"])
    defect_rate = round(max((line["defect_count"] / sample_size for line in nonconforming), default=0.0), 4)
    lot_value = round(quantity * float(part["unit_cost"]), 2)
    if "UNAPPROVED_SUPPLIER" in found:
        defective = quantity
    else:
        defective = defective_quantity(quantity, defect_rate)
    costs = disposition_costs(defective, part, lot_value)
    has_nonconforming = bool(nonconforming)
    all_reworkable = 1 if nonconforming and all(line["reworkable"] for line in nonconforming) else 0
    allowed = allowed_actions(exceptions, has_nonconforming, bool(all_reworkable))
    action = rule_action(exceptions, allowed, costs)

    max_excess = max((line["excess_pct"] for line in out_of_spec), default=0.0)
    worst = "MINOR"
    for line in out_of_spec:
        if CRITICALITY_RANK.get(line["criticality"], 0) > CRITICALITY_RANK[worst]:
            worst = line["criticality"]
    if out_of_spec:
        main_line = sorted(out_of_spec, key=lambda item: (-item["excess_pct"], item["line_number"]))[0]
        main_type = main_line["char_type"]
    else:
        main_type = lines[0]["char_type"] if lines else None

    return {
        "ncr_id": ncr["ncr_id"],
        "lot_id": lot["lot_id"],
        "supplier_id": lot["supplier_id"],
        "part_no": part["part_no"],
        "plant": lot["plant"],
        "part_family": part["part_family"],
        "lot_quantity": quantity,
        "unit_cost": float(part["unit_cost"]),
        "lot_value": lot_value,
        "sample_size": sample_size,
        "required_sample": sample_needed,
        "days_to_detect": days_to_detect,
        "lines": lines,
        "exceptions": exceptions,
        "primary_exception": primary,
        "nonconforming_lines": len(nonconforming),
        "has_nonconforming": has_nonconforming,
        "all_reworkable": all_reworkable,
        "defect_rate": defect_rate,
        "defective_quantity": defective,
        "max_excess_pct": max_excess,
        "worst_criticality": worst,
        "main_defect_type": main_type,
        "defect_types": sorted({line["char_type"] for line in out_of_spec}),
        "repeat_characteristics": repeat_ids,
        "prior_ncrs_90d": prior_ncr_count(ncr, history),
        "standard_rework_minutes": round(defective * float(part["rework_minutes"]), 2),
        "disposition_costs": costs,
        "rule_action": action,
        "allowed_actions": allowed,
    }


def cost_of(check, action):
    if action not in config.ACTIONS:
        raise ValueError(f"Unknown action: {action}")
    return check["disposition_costs"][action]


def build_queue(checks, ncrs):
    if isinstance(ncrs, dict):
        by_id = ncrs
    else:
        by_id = {ncr["ncr_id"]: ncr for ncr in ncrs}
    rows = []
    for check in checks:
        ncr = by_id[check["ncr_id"]]
        rows.append({
            "ncr_id": check["ncr_id"],
            "supplier_id": check["supplier_id"],
            "lot_id": check["lot_id"],
            "part_no": check["part_no"],
            "status": ncr["status"],
            "raised_date": ncr["raised_date"],
            "lot_value": check["lot_value"],
            "defective_quantity": check["defective_quantity"],
            "primary_exception": check["primary_exception"],
            "exceptions": list(check["exceptions"]),
            "rule_action": check["rule_action"],
        })
    rows.sort(key=lambda row: (row["raised_date"], -row["lot_value"], row["ncr_id"]))
    return rows
