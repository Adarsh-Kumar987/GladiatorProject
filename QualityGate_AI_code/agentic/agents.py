"""The five agents - each exactly one OCI Generative AI call - and the facts they are given."""
import json

import config
from llm.oci_models import call_model
from responsible_ai.guardrails import redact_pii, screen_output


def _yes(flag):
    return "Yes" if flag else "No"


def _money(amount):
    return f"{float(amount):,.2f}"


def _list(items):
    return ", ".join(str(item) for item in items) if items else "none"


def safe_description(ncr, check):
    if "SUSPICIOUS_DESCRIPTION" in check["exceptions"]:
        return config.WITHHELD_DESCRIPTION
    return redact_pii(ncr.get("description") or "")["text"]


def describe_ncr(ncr, check, lot, part, supplier):
    return "\n".join([
        f"NCR: {ncr['ncr_id']}",
        f"Supplier: {supplier['supplier_name']} ({supplier['supplier_id']}), "
        f"approved {_yes(int(supplier['approved']) == 1)}, rating {supplier['rating']}",
        f"Lot: {lot['lot_id']}, {int(lot['quantity']):,} pieces of {part['part_no']} {part['description']} "
        f"({part['part_family']}), plant {lot['plant']}",
        f"Received: {lot['received_date']}; NCR raised {ncr['raised_date']} ({check['days_to_detect']} days later)",
        f"Sample: {ncr['sample_size']} pieces inspected; the plan requires {check['required_sample']}",
        f"Description: {safe_description(ncr, check)}",
    ])


def describe_conformance(check):
    lines = [
        f"Exceptions: {_list(check['exceptions'])}",
        f"Lot value: {_money(check['lot_value'])}; defect rate {check['defect_rate']}; "
        f"defective quantity {check['defective_quantity']}",
        "Cost of each disposition: " + "; ".join(
            f"{action} {_money(cost)}" for action, cost in check["disposition_costs"].items()),
        f"Rule action: {check['rule_action']}",
        f"Allowed actions: {_list(check['allowed_actions'])}",
    ]
    for line in check["lines"]:
        if line["result"] == "CONFORMING":
            detail = "inside the limits"
        else:
            detail = f"{line['side'].lower()} by {line['excess_pct']}% of the band"
        lines.append(
            f"Line {line['line_number']} {line['char_id']} {line['name']} ({line['criticality']}): "
            f"measured {line['measured_value']} against {line['lsl']} to {line['usl']}, {detail}, "
            f"{line['defect_count']} defective; {line['exception'] or 'CONFORMING'}")
    return "\n".join(lines)


def describe_risk(check, prediction, supplier):
    return "\n".join([
        f"Critical characteristic out: {_yes('CRITICAL_CHARACTERISTIC' in check['exceptions'])}",
        f"Repeat defects on: {_list(check['repeat_characteristics'])}",
        f"Supplier record: {supplier['ppm_6m']} ppm in six months; "
        f"{check['prior_ncrs_90d']} earlier NCRs on this part in 90 days",
        f"Rework estimate: {prediction['predicted_minutes']} minutes against a standard of "
        f"{prediction['standard_minutes']}; overrun {_yes(prediction['rework_overrun'])}",
        f"Description reads as: {prediction['note_type']}; characteristics out: "
        f"{_list(check['defect_types'])}; mismatch {_yes(prediction['narrative_mismatch'])}",
        f"Risk band: {prediction['risk_band']}",
    ])


def describe_prediction(prediction):
    return "\n".join([
        f"Predicted disposition: {prediction['predicted_disposition']}",
        f"Confidence: {float(prediction['confidence']):.2f}",
        f"Agrees with rules: {_yes(prediction['agrees_with_rules'])}",
    ])


def evidence_agent(llm, ncr, check, lot, part, supplier, call_log):
    prompt = config.EVIDENCE_PROMPT.format(ncr_facts=describe_ncr(ncr, check, lot, part, supplier),
                                           conformance_facts=describe_conformance(check))
    return screen_output(call_model(llm, prompt, "evidence_agent", call_log))


def risk_agent(llm, check, prediction, supplier, call_log):
    prompt = config.RISK_PROMPT.format(risk_facts=describe_risk(check, prediction, supplier),
                                       prediction_facts=describe_prediction(prediction))
    return screen_output(call_model(llm, prompt, "risk_agent", call_log))


def policy_agent(llm, check, policy_hits, call_log):
    if not policy_hits:
        return config.NO_POLICY_FOUND
    context = "\n".join(f"[{hit['chunk_id']}] (page {hit['page_number']}) {hit['chunk_text']}"
                        for hit in policy_hits)
    prompt = config.POLICY_PROMPT.format(exceptions=_list(check["exceptions"]),
                                         rule_action=check["rule_action"], context=context)
    return screen_output(call_model(llm, prompt, "policy_agent", call_log))


def parse_recommendation(reply, allowed_actions):
    if not isinstance(reply, str):
        return None
    start, end = reply.find("{"), reply.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        data = json.loads(reply[start:end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    action, reason = data.get("action"), data.get("reason")
    if not isinstance(action, str) or not isinstance(reason, str):
        return None
    action, reason = action.strip().upper(), reason.strip()
    if not reason or action not in allowed_actions:
        return None
    return {"action": action, "reason": reason}


def recommendation_agent(llm, check, risk_summary, evidence_summary, policy_summary, call_log):
    prompt = config.RECOMMENDATION_PROMPT.format(
        allowed_actions=", ".join(check["allowed_actions"]), rule_action=check["rule_action"],
        risk=risk_summary, evidence=evidence_summary, policy=policy_summary)
    reply = call_model(llm, prompt, "recommendation_agent", call_log)
    parsed = parse_recommendation(reply, check["allowed_actions"])
    if parsed is None:
        return {"action": check["rule_action"], "reason": config.RULES_FALLBACK_REASON, "source": "rules"}
    return {"action": parsed["action"], "reason": screen_output(parsed["reason"]), "source": "llm"}


def notice_facts(check, final_action, cost):
    facts = [
        f"Lot: {check['lot_id']}, {int(check['lot_quantity']):,} pieces of {check['part_no']}",
        f"Disposition: {final_action}",
        f"Cost of the disposition: Rs {_money(cost)}",
    ]
    for line in check["lines"]:
        if line["result"] == "NONCONFORMING":
            facts.append(f"{line['name']}: measured {line['measured_value']} against {line['lsl']} to "
                         f"{line['usl']}, {line['defect_count']} of {check['sample_size']} sample pieces defective")
    if final_action != "USE_AS_IS":
        facts.append(f"Defective quantity: {int(check['defective_quantity']):,} pieces")
    return facts


def supplier_notice_agent(llm, ncr, check, supplier, final_action, cost, call_log):
    prompt = config.SUPPLIER_NOTICE_PROMPT.format(
        supplier_name=supplier["supplier_name"], ncr_id=ncr["ncr_id"],
        action_instruction=config.NOTICE_ACTION_INSTRUCTIONS[final_action],
        notice_facts="\n".join(notice_facts(check, final_action, cost)))
    return screen_output(call_model(llm, prompt, "supplier_notice_agent", call_log))
