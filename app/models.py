from __future__ import annotations
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict, field_validator


# ---------- Limits ----------
MAX_COMPLAINT_LEN = 4000
MAX_TICKET_ID_LEN = 200
MAX_HISTORY_LEN = 50


# ---------- Enums ----------

class Language(str, Enum):
    en = "en"
    bn = "bn"
    mixed = "mixed"


class Channel(str, Enum):
    in_app_chat = "in_app_chat"
    call_center = "call_center"
    email = "email"
    merchant_portal = "merchant_portal"
    field_agent = "field_agent"


class UserType(str, Enum):
    customer = "customer"
    merchant = "merchant"
    agent = "agent"
    unknown = "unknown"


class TxType(str, Enum):
    transfer = "transfer"
    payment = "payment"
    cash_in = "cash_in"
    cash_out = "cash_out"
    settlement = "settlement"
    refund = "refund"


class TxStatus(str, Enum):
    completed = "completed"
    failed = "failed"
    pending = "pending"
    reversed = "reversed"


class EvidenceVerdict(str, Enum):
    consistent = "consistent"
    inconsistent = "inconsistent"
    insufficient_data = "insufficient_data"


class CaseType(str, Enum):
    wrong_transfer = "wrong_transfer"
    payment_failed = "payment_failed"
    refund_request = "refund_request"
    duplicate_payment = "duplicate_payment"
    merchant_settlement_delay = "merchant_settlement_delay"
    agent_cash_in_issue = "agent_cash_in_issue"
    phishing_or_social_engineering = "phishing_or_social_engineering"
    other = "other"


class Severity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Department(str, Enum):
    customer_support = "customer_support"
    dispute_resolution = "dispute_resolution"
    payments_ops = "payments_ops"
    merchant_operations = "merchant_operations"
    agent_operations = "agent_operations"
    fraud_risk = "fraud_risk"


# ---------- Request ----------

class TxEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    transaction_id: str = Field(min_length=1, max_length=200)
    timestamp: str = Field(min_length=1, max_length=64)
    type: TxType
    amount: float
    counterparty: str = Field(default="", max_length=200)
    status: TxStatus

    @field_validator("amount")
    @classmethod
    def _amount_finite(cls, v: float) -> float:
        if v != v or v in (float("inf"), float("-inf")):  # NaN / inf
            raise ValueError("amount must be a finite number")
        return v


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ticket_id: str = Field(min_length=1, max_length=MAX_TICKET_ID_LEN)
    complaint: str = Field(min_length=1, max_length=MAX_COMPLAINT_LEN)
    language: Optional[Language] = None
    channel: Optional[Channel] = None
    user_type: Optional[UserType] = None
    campaign_context: Optional[str] = Field(default=None, max_length=200)
    transaction_history: list[TxEntry] = Field(default_factory=list, max_length=MAX_HISTORY_LEN)
    metadata: Optional[dict] = None

    @field_validator("complaint")
    @classmethod
    def _complaint_not_whitespace(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("complaint must not be empty or whitespace")
        return v

    @field_validator("ticket_id")
    @classmethod
    def _ticket_id_not_whitespace(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("ticket_id must not be empty or whitespace")
        return v


# ---------- Response ----------

class AnalyzeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket_id: str
    relevant_transaction_id: Optional[str] = None
    evidence_verdict: EvidenceVerdict
    case_type: CaseType
    severity: Severity
    department: Department
    agent_summary: str = Field(min_length=1, max_length=1000)
    recommended_next_action: str = Field(min_length=1, max_length=1000)
    customer_reply: str = Field(min_length=1, max_length=2000)
    human_review_required: bool
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    reason_codes: Optional[list[str]] = Field(default=None, max_length=20)


class HealthResponse(BaseModel):
    status: str = "ok"