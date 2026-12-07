"""Domain schemas and LangGraph state types for DuCO-Agent."""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Any, Optional, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class MemberRole(str, Enum):
    """Subscriber relationship on an insurance policy."""

    PRIMARY = "primary"
    DEPENDENT = "dependent"


class ClaimCategory(str, Enum):
    """Clinical category driving sub-limits and pre-authorization checks."""

    INPATIENT_SURGICAL = "inpatient_surgical"
    OPD_PT = "opd_pt"
    DIAGNOSTIC = "diagnostic"
    OTHER = "other"


class COBOrderRole(str, Enum):
    """Coordination of Benefits payer rank."""

    PRIMARY = "primary"
    SECONDARY = "secondary"


class Policy(BaseModel):
    """Corporate health insurance policy parameters in INR."""

    model_config = ConfigDict(extra="forbid")

    insurer_id: str
    insurer_name: str
    plan_name: str
    policy_number: str
    member_name: str
    member_role: MemberRole
    primary_policyholder: str
    sum_insured_inr: Decimal
    annual_deductible_inr: Decimal
    coinsurance_pct: Decimal
    annual_oop_max_inr: Decimal
    pt_opd_sublimit_inr: Decimal
    preauth_threshold_inr: Decimal
    cob_rule: str = "traditional_deductible_rollover"
    claims_email: str = ""
    claims_address: str = ""


class CodeCandidate(BaseModel):
    """Candidate ICD-10 or CPT clinical code returned by the coding API."""

    model_config = ConfigDict(extra="forbid")

    code_type: str  # "ICD-10" or "CPT"
    code: str
    description: str
    medical_necessity_notes: str
    confidence: float = Field(ge=0.0, le=1.0)


class LineItem(BaseModel):
    """Single itemized billing line from an invoice or hospital estimate."""

    model_config = ConfigDict(extra="forbid")

    service_date: Optional[str] = None
    description: str
    cpt_code: Optional[str] = None
    billed_inr: Decimal


class ClaimItem(BaseModel):
    """Structured clinical and billing claim record for one patient episode."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    patient_name: str
    provider_name: str
    facility_city: str = "Mumbai"
    service_dates: list[str] = Field(default_factory=list)
    category: ClaimCategory
    clinical_description: str
    handwritten_notes: Optional[str] = None
    source_files: list[str] = Field(default_factory=list)
    line_items: list[LineItem] = Field(default_factory=list)
    total_billed_inr: Decimal
    icd10_codes: list[str] = Field(default_factory=list)
    cpt_codes: list[str] = Field(default_factory=list)
    inferred_icd10_codes: list[str] = Field(default_factory=list)
    inferred_cpt_codes: list[str] = Field(default_factory=list)
    code_reasoning: list[str] = Field(default_factory=list)
    missing_codes: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    medical_necessity_verified: bool = False
    mri_evidence_linked: bool = False
    mri_findings: list[str] = Field(default_factory=list)
    is_post_service: bool = False


class ExtractionResult(BaseModel):
    """Output of the multimodal document intake parser."""

    model_config = ConfigDict(extra="forbid")

    user_query: str
    user_intents: list[str] = Field(default_factory=list)
    claims: list[ClaimItem] = Field(default_factory=list)
    extraction_mode: str = "gemini"  # "gemini" or "mock"
    model_name: Optional[str] = None
    raw_notes: list[str] = Field(default_factory=list)


class PreAuthRequirement(BaseModel):
    """Insurer pre-authorization mandate and denial risk check."""

    model_config = ConfigDict(extra="forbid")

    insurer_id: str
    insurer_name: str
    plan_name: str
    required: bool
    reason: str
    required_documents: list[str] = Field(default_factory=list)
    turnaround_sla_hours: int
    denial_risk_flags: list[str] = Field(default_factory=list)


class MedicalNecessityResult(BaseModel):
    """Result of validating diagnosis-to-procedure alignment."""

    model_config = ConfigDict(extra="forbid")

    verified: bool
    matched_pairs: list[str] = Field(default_factory=list)
    missing_pairs: list[str] = Field(default_factory=list)
    rationale: str


class COBWaterfallStep(BaseModel):
    """Single deterministic calculation step in the COB waterfall."""

    model_config = ConfigDict(extra="forbid")

    stage: str
    description: str
    amount_inr: Decimal
    formula_note: str


class ClaimCOBResult(BaseModel):
    """Complete deterministic Coordination of Benefits breakdown for a claim."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    patient_name: str
    category: ClaimCategory
    total_billed_inr: Decimal

    primary_insurer_id: str
    primary_insurer_name: str
    primary_plan_name: str
    primary_policy_number: str

    secondary_insurer_id: str
    secondary_insurer_name: str
    secondary_plan_name: str
    secondary_policy_number: str

    order_rationale: str

    primary_allowed_inr: Decimal
    primary_sublimit_excess_inr: Decimal
    primary_deductible_applied_inr: Decimal
    primary_coinsurance_inr: Decimal
    primary_paid_inr: Decimal
    remaining_balance_inr: Decimal

    secondary_eligible_inr: Decimal
    secondary_deductible_credit_inr: Decimal
    secondary_deductible_applied_inr: Decimal
    secondary_coinsurance_inr: Decimal
    secondary_paid_inr: Decimal

    final_patient_oop_inr: Decimal
    single_coverage_oop_inr: Decimal
    cob_savings_inr: Decimal
    cob_savings_pct: Decimal

    primary_preauth_required: bool
    secondary_preauth_required: bool
    preauth_requirements: list[PreAuthRequirement] = Field(default_factory=list)

    mppr_advisory_applicable: bool = False
    mppr_estimated_reduction_inr: Decimal = Decimal("0.00")
    optimization_notes: list[str] = Field(default_factory=list)
    steps: list[COBWaterfallStep] = Field(default_factory=list)


class FamilyCOBSummary(BaseModel):
    """Aggregated family-level financial totals across all claims."""

    model_config = ConfigDict(extra="forbid")

    total_billed_inr: Decimal
    insurer1_total_paid_inr: Decimal
    insurer2_total_paid_inr: Decimal
    total_insurance_paid_inr: Decimal
    total_single_coverage_oop_inr: Decimal
    total_final_patient_oop_inr: Decimal
    total_cob_savings_inr: Decimal
    total_cob_savings_pct: Decimal
    insurer1_remaining_si_inr: Decimal
    insurer2_remaining_si_inr: Decimal
    claim_count: int


class AuditFinding(BaseModel):
    """Structured reflection finding raised by a Critic or Reviewer node."""

    model_config = ConfigDict(extra="forbid")

    scope: str
    severity: str  # "error" or "warning"
    rule_id: str
    message: str


class LetterDraft(BaseModel):
    """Generated clinical Pre-Authorization or COB reimbursement letter."""

    model_config = ConfigDict(extra="forbid")

    letter_id: str
    title: str
    insurer_id: str
    insurer_name: str
    plan_name: str
    patient_name: str
    payer_role: COBOrderRole
    markdown_content: str
    pdf_filename: str
    md_filename: str
    pdf_path: Optional[str] = None
    md_path: Optional[str] = None


class ComplianceAudit(BaseModel):
    """Compliance rubric verification result for a generated letter."""

    model_config = ConfigDict(extra="forbid")

    letter_id: str
    passed: bool
    checks_passed: list[str] = Field(default_factory=list)
    missing_elements: list[str] = Field(default_factory=list)


class TraceEvent(BaseModel):
    """Auditable LangGraph execution trace event."""

    model_config = ConfigDict(extra="forbid")

    step: int
    timestamp: str
    node: str
    event_type: str  # "node_enter", "tool_call", "reflection", "critique", "retry", "output"
    status: str = "ok"  # "ok", "fail", "warning"
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class AgentState(TypedDict, total=False):
    """Shared LangGraph state flowing across all cyclic agentic loops."""

    input_dir: str
    output_dir: str
    custom_files: dict[str, str]
    use_mock_extraction: bool

    user_query: str
    user_intents: list[str]
    claims: list[dict[str, Any]]
    extraction_result: dict[str, Any]

    coding_iterations: int
    coding_passed: bool
    coding_feedback: list[str]

    policies_by_member: dict[str, list[dict[str, Any]]]
    preauth_requirements: dict[str, list[dict[str, Any]]]
    cob_results: list[dict[str, Any]]
    family_summary: dict[str, Any]
    cob_iterations: int
    cob_passed: bool
    audit_feedback: list[dict[str, Any]]

    letter_drafts: list[dict[str, Any]]
    audio_script: str
    audio_tts_text: str
    compliance_iterations: int
    compliance_passed: bool
    compliance_audits: list[dict[str, Any]]
    compliance_feedback: list[str]

    output_artifacts: dict[str, Any]
    max_iterations: int
    execution_trace: list[dict[str, Any]]

    # Optional test-injection hooks for verifying cyclic critic self-correction
    inject_cob_fault: Optional[str]
    inject_compliance_fault: Optional[str]
    skip_audio: bool
    allow_offline_audio_fallback: bool
