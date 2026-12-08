"""The state carried through one assessment run."""
import operator
from typing import Annotated, TypedDict


class AssessmentState(TypedDict, total=False):
    assessment_id: str
    ncr_id: str
    opened_by: int
    status: str
    failure_reason: str
    ncr: dict
    lot: dict
    part: dict
    supplier: dict
    check: dict
    prediction: dict
    policy_hits: list[dict]
    evidence_summary: str
    risk_summary: str
    policy_summary: str
    recommendation: dict
    decision: dict
    supplier_notice: str
    disposition_cost: float
    llm_calls: Annotated[list, operator.add]
