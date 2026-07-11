"""Data models for the tie-out eval harness.

The domain mirrors a construction/industrial pay application review
(AIA G702/G703 style): a GMP contract carries a Schedule of Values (SOV),
and each month the contractor submits a pay app billed against those lines.
The reviewer's job is to tie the pay app out against the contract and the
prior certified amounts, line by line.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ErrorType(str, Enum):
    """Taxonomy of seeded (and detectable) pay-app errors."""

    OVERBILLING = "overbilling"                # billed beyond scheduled value
    MATH_ERROR = "math_error"                  # arithmetic doesn't tie out
    MISSING_BACKUP = "missing_backup"          # large draw without lien waiver/backup
    RETAINAGE_ERROR = "retainage_error"        # retainage held at wrong rate
    DUPLICATE_BILLING = "duplicate_billing"    # previously certified work re-billed
    UNAPPROVED_LINE = "unapproved_line"        # line item not in the contract SOV


ALL_ERROR_TYPES = [e.value for e in ErrorType]


class SOVLine(BaseModel):
    """One line of the contract's Schedule of Values."""

    line_no: str
    description: str
    scheduled_value: float
    prior_certified: float = 0.0  # total certified through the previous pay app


class Contract(BaseModel):
    contract_id: str
    project_name: str
    contractor: str
    owner: str
    gmp_sum: float
    retainage_pct: float = 10.0
    backup_threshold: float = 50_000.0  # draws above this require backup docs
    sov: list[SOVLine]


class PayAppLine(BaseModel):
    """One line of the submitted pay application (G703 continuation sheet)."""

    line_no: str
    description: str
    scheduled_value: float
    previous_billed: float
    this_period: float
    total_completed: float           # should equal previous_billed + this_period
    percent_complete: float          # should equal total_completed / scheduled_value
    balance_to_finish: float         # should equal scheduled_value - total_completed
    retainage: float                 # should equal total_completed * retainage_pct
    backup_provided: bool = True     # lien waiver / vendor invoice attached


class PayApp(BaseModel):
    payapp_id: str
    contract_id: str
    application_no: int
    period_ending: str
    lines: list[PayAppLine]
    total_this_period: float
    total_retainage: float
    current_payment_due: float


class SeededError(BaseModel):
    """Ground-truth record of one error injected into a pay app."""

    error_type: ErrorType
    line_no: str
    dollar_impact: float = 0.0
    explanation: str


class GroundTruth(BaseModel):
    payapp_id: str
    errors: list[SeededError]


class Finding(BaseModel):
    """One issue reported by an agent under evaluation."""

    payapp_id: str
    line_no: str
    error_type: ErrorType
    dollar_impact: float = 0.0
    explanation: str = ""


class AgentRun(BaseModel):
    """Everything an agent produced for one dataset pass."""

    agent_name: str
    model: Optional[str] = None
    findings: list[Finding] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Scoring output
# ---------------------------------------------------------------------------

class MatchedFinding(BaseModel):
    line_no: str
    error_type: ErrorType
    status: str  # "tp" | "fp" | "fn"
    dollar_impact: float = 0.0
    agent_explanation: str = ""
    truth_explanation: str = ""


class InvoiceResult(BaseModel):
    payapp_id: str
    application_no: int
    period_ending: str
    total_this_period: float
    n_seeded: int
    n_caught: int
    n_false_positives: int
    dollars_at_risk: float
    dollars_caught: float
    details: list[MatchedFinding]


class ClassMetrics(BaseModel):
    error_type: str
    tp: int = 0
    fp: int = 0
    fn: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0


class EvalResults(BaseModel):
    agent_name: str
    model: Optional[str] = None
    dataset_seed: int
    n_invoices: int
    generated_at: str
    overall: ClassMetrics
    by_class: list[ClassMetrics]
    dollars_at_risk: float
    dollars_caught: float
    dollar_recall: float
    invoices: list[InvoiceResult]
