"""The eleven graph nodes: tools establish the facts, five agents interpret them."""
from langgraph.types import interrupt

from agentic.agents import (evidence_agent, policy_agent, recommendation_agent, risk_agent,
                            supplier_notice_agent)
from db import repository
from tools.conformance_tools import cost_of
from tools.ncr_store import check_ncr, post_decision
from tools.policy_tools import retrieve_policy as retrieve_policy_tool
from tools.prediction_tools import predict_ncr_outcomes


def route_after_load(state):
    return "end" if state.get("status") == "FAILED" else "continue"


def build_nodes(dependencies):
    connection = dependencies["connection"]
    llm = dependencies["llm"]
    embedder = dependencies["embedder"]
    index = dependencies["index"]

    def load_ncr(state):
        ncr_id = state["ncr_id"]
        ncr = repository.get_ncr(connection, ncr_id)
        if ncr is None:
            return {"status": "FAILED", "failure_reason": f"Unknown NCR: {ncr_id}"}
        if ncr["status"] != "OPEN":
            return {"status": "FAILED", "failure_reason": f"NCR {ncr_id} is {ncr['status']}, not OPEN"}
        repository.set_ncr_status(connection, ncr_id, "UNDER_REVIEW", repository.now_iso())
        ncr = repository.get_ncr(connection, ncr_id)
        lot = repository.get_lot(connection, ncr["lot_id"])
        return {
            "ncr": ncr,
            "lot": lot,
            "part": repository.get_part(connection, lot["part_no"]),
            "supplier": repository.get_supplier(connection, lot["supplier_id"]),
            "status": "RUNNING",
            "failure_reason": None,
        }

    def check_conformance(state):
        return {"check": check_ncr(connection, state["ncr"])}

    def predict_outcomes(state):
        return {"prediction": predict_ncr_outcomes(
            dependencies["disposition_model"], dependencies["rework_model"], dependencies["note_model"],
            state["ncr"], state["check"], state["supplier"])}

    def retrieve_policy(state):
        return {"policy_hits": retrieve_policy_tool(index, state["check"], embedder)}

    def write_evidence(state):
        calls = []
        summary = evidence_agent(llm, state["ncr"], state["check"], state["lot"], state["part"],
                                 state["supplier"], calls)
        return {"evidence_summary": summary, "llm_calls": calls}

    def assess_risk(state):
        calls = []
        summary = risk_agent(llm, state["check"], state["prediction"], state["supplier"], calls)
        return {"risk_summary": summary, "llm_calls": calls}

    def write_policy_summary(state):
        calls = []
        summary = policy_agent(llm, state["check"], state.get("policy_hits") or [], calls)
        return {"policy_summary": summary, "llm_calls": calls}

    def recommend(state):
        calls = []
        check, prediction = state["check"], state["prediction"]
        recommendation = recommendation_agent(llm, check, state["risk_summary"], state["evidence_summary"],
                                              state["policy_summary"], calls)
        repository.insert_assessment(connection, {
            "assessment_id": state["assessment_id"],
            "ncr_id": state["ncr_id"],
            "opened_by": state["opened_by"],
            "opened_at": repository.now_iso(),
            "status": "AWAITING_DECISION",
            "exceptions": check["exceptions"],
            "rule_action": check["rule_action"],
            "defective_quantity": check["defective_quantity"],
            "disposition_costs": check["disposition_costs"],
            "risk_band": prediction["risk_band"],
            "predicted_minutes": prediction["predicted_minutes"],
            "note_type": prediction["note_type"],
            "model_disposition": prediction["predicted_disposition"],
            "model_confidence": prediction["confidence"],
            "recommended_action": recommendation["action"],
            "recommendation_source": recommendation["source"],
            "recommendation_reason": recommendation["reason"],
            "evidence_summary": state["evidence_summary"],
            "risk_summary": state["risk_summary"],
            "policy_summary": state["policy_summary"],
            "cited_chunks": [hit["chunk_id"] for hit in state.get("policy_hits") or []],
        })
        repository.insert_llm_calls(connection, "assessment", state["assessment_id"],
                                    list(state.get("llm_calls") or []) + calls)
        return {"recommendation": recommendation, "status": "AWAITING_DECISION", "llm_calls": calls}

    def await_decision(state):
        decision = interrupt({
            "assessment_id": state["assessment_id"],
            "recommended_action": state["recommendation"]["action"],
            "allowed_actions": state["check"]["allowed_actions"],
        })
        return {"decision": decision}

    def draft_supplier_notice(state):
        calls = []
        final_action = state["decision"]["final_action"]
        cost = cost_of(state["check"], final_action)
        notice = supplier_notice_agent(llm, state["ncr"], state["check"], state["supplier"],
                                       final_action, cost, calls)
        return {"supplier_notice": notice, "llm_calls": calls}

    def record_outcome(state):
        decision = state["decision"]
        final_action = decision["final_action"]
        now = repository.now_iso()
        cost = post_decision(connection, state["ncr_id"], state["check"], final_action, now)
        repository.insert_decision(connection, {
            "assessment_id": state["assessment_id"],
            "decided_by": decision["decided_by"],
            "decided_at": now,
            "final_action": final_action,
            "agreed_with_recommendation": int(final_action == state["recommendation"]["action"]),
            "comment": decision.get("comment") or "",
            "disposition_cost": cost,
            "supplier_notice": state.get("supplier_notice") or "",
        })
        repository.set_assessment_status(connection, state["assessment_id"], "DECIDED")
        notice_calls = [call for call in state.get("llm_calls") or []
                        if call["purpose"] == "supplier_notice_agent"]
        if notice_calls:
            repository.insert_llm_calls(connection, "assessment", state["assessment_id"], notice_calls[-1:])
        return {"disposition_cost": cost, "status": "DECIDED"}

    return {
        "load_ncr": load_ncr,
        "check_conformance": check_conformance,
        "predict_outcomes": predict_outcomes,
        "retrieve_policy": retrieve_policy,
        "write_evidence": write_evidence,
        "assess_risk": assess_risk,
        "write_policy_summary": write_policy_summary,
        "recommend": recommend,
        "await_decision": await_decision,
        "draft_supplier_notice": draft_supplier_notice,
        "record_outcome": record_outcome,
    }
