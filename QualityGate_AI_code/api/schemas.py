"""Pydantic request and response models of the REST service."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

import config


class SignInRequest(BaseModel):
    username: str
    password: str


class SignInResponse(BaseModel):
    token: str
    username: str
    full_name: str
    role: str
    supplier_id: Optional[str] = None
    expires_at: str


class QueueRow(BaseModel):
    ncr_id: str
    supplier_id: str
    lot_id: str
    part_no: str
    status: str
    raised_date: str
    lot_value: float
    defective_quantity: int
    primary_exception: str
    exceptions: list[str]
    rule_action: str


class NcrDetail(BaseModel):
    ncr: dict
    check: dict
    prediction: dict
    status_history: list[dict]


class LotHistory(BaseModel):
    lot: dict
    part: dict
    supplier: dict
    ncrs: list[dict]


class MeasurementIn(BaseModel):
    char_id: str
    measured_value: float
    defect_count: int


class NcrRaise(BaseModel):
    lot_id: str
    sample_size: int
    description: str = Field(min_length=5, max_length=1000)
    lines: list[MeasurementIn]


class RaiseResponse(BaseModel):
    ncr_id: str
    status: str
    exceptions: list[str]
    rule_action: str
    defective_quantity: int
    disposition_cost: Optional[float] = None


class SupplierNcr(BaseModel):
    ncr_id: str
    lot_id: str
    part_no: str
    raised_date: str
    status: str
    disposition_cost: Optional[float] = None


class SupplierResponseIn(BaseModel):
    root_cause: str = Field(min_length=config.MIN_RESPONSE_CHARACTERS, max_length=2000)
    corrective_action: str = Field(min_length=config.MIN_RESPONSE_CHARACTERS, max_length=2000)


class SupplierResponseOut(BaseModel):
    response_id: int
    ncr_id: str
    redacted: list[str]


class AssessmentResponse(BaseModel):
    assessment_id: str
    ncr_id: str
    status: str
    opened_by: Optional[int] = None
    exceptions: list[str] = []
    rule_action: Optional[str] = None
    defective_quantity: Optional[int] = None
    disposition_costs: Optional[dict] = None
    risk_band: Optional[str] = None
    predicted_minutes: Optional[float] = None
    note_type: Optional[str] = None
    model_disposition: Optional[str] = None
    model_confidence: Optional[float] = None
    recommended_action: Optional[str] = None
    recommendation_source: Optional[str] = None
    recommendation_reason: Optional[str] = None
    evidence_summary: Optional[str] = None
    risk_summary: Optional[str] = None
    policy_summary: Optional[str] = None
    cited_chunks: list[str] = []
    decision: Optional[dict] = None


class DecisionRequest(BaseModel):
    final_action: Literal["USE_AS_IS", "REWORK", "RETURN_TO_SUPPLIER", "SCRAP", "REINSPECT"]
    comment: str = Field(min_length=config.MIN_COMMENT_CHARACTERS)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=config.CHAT_MAX_CHARACTERS)


class ChatResponse(BaseModel):
    turn_id: int
    answer: str
    answer_type: str
    cited_chunks: list[str]
    redacted: list[str]
