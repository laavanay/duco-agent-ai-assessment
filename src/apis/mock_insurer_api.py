"""FastAPI mock insurance & clinical coding service + Python client wrapper."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.schemas.models import (
    CodeCandidate,
    MedicalNecessityResult,
    MemberRole,
    Policy,
    PreAuthRequirement,
)
from src.utils.formatting import format_inr, to_decimal

# ---------------------------------------------------------------------------
# Authoritative Indian Corporate Health Policy Catalog (INR)
# ---------------------------------------------------------------------------

_POLICY_CATALOG: list[Policy] = [
    # Plan A — Insurer1 (StarCorp Health Shield): Priya Primary, Aarav Dependent
    Policy(
        insurer_id="INS1",
        insurer_name="Insurer1 (StarCorp Health Shield)",
        plan_name="Plan A — StarCorp Health Shield",
        policy_number="POL-INS1-PRIYA-8841",
        member_name="Priya Sen",
        member_role=MemberRole.PRIMARY,
        primary_policyholder="Priya Sen",
        sum_insured_inr=Decimal("600000.00"),
        annual_deductible_inr=Decimal("20000.00"),
        coinsurance_pct=Decimal("0.15"),
        annual_oop_max_inr=Decimal("100000.00"),
        pt_opd_sublimit_inr=Decimal("25000.00"),
        preauth_threshold_inr=Decimal("50000.00"),
        cob_rule="traditional_deductible_rollover",
        claims_email="preauth.starcorp@insurer1-health.example.in",
        claims_address=(
            "Pre-Authorization & COB Claims Desk, StarCorp Health Shield (Insurer1), "
            "14th Floor, Peninsula Business Park, Lower Parel, Mumbai - 400013"
        ),
    ),
    Policy(
        insurer_id="INS1",
        insurer_name="Insurer1 (StarCorp Health Shield)",
        plan_name="Plan A — StarCorp Health Shield",
        policy_number="POL-INS1-AARAV-8841-DEP",
        member_name="Aarav Sen",
        member_role=MemberRole.DEPENDENT,
        primary_policyholder="Priya Sen",
        sum_insured_inr=Decimal("600000.00"),
        annual_deductible_inr=Decimal("20000.00"),
        coinsurance_pct=Decimal("0.15"),
        annual_oop_max_inr=Decimal("100000.00"),
        pt_opd_sublimit_inr=Decimal("25000.00"),
        preauth_threshold_inr=Decimal("50000.00"),
        cob_rule="traditional_deductible_rollover",
        claims_email="preauth.starcorp@insurer1-health.example.in",
        claims_address=(
            "Pre-Authorization & COB Claims Desk, StarCorp Health Shield (Insurer1), "
            "14th Floor, Peninsula Business Park, Lower Parel, Mumbai - 400013"
        ),
    ),
    # Plan B — Insurer2 (MedSecure Corporate Plus): Aarav Primary, Priya Dependent
    Policy(
        insurer_id="INS2",
        insurer_name="Insurer2 (MedSecure Corporate Plus)",
        plan_name="Plan B — MedSecure Corporate Plus",
        policy_number="POL-INS2-AARAV-4429",
        member_name="Aarav Sen",
        member_role=MemberRole.PRIMARY,
        primary_policyholder="Aarav Sen",
        sum_insured_inr=Decimal("500000.00"),
        annual_deductible_inr=Decimal("25000.00"),
        coinsurance_pct=Decimal("0.20"),
        annual_oop_max_inr=Decimal("120000.00"),
        pt_opd_sublimit_inr=Decimal("30000.00"),
        preauth_threshold_inr=Decimal("50000.00"),
        cob_rule="traditional_deductible_rollover",
        claims_email="claims.medsecure@insurer2-health.example.in",
        claims_address=(
            "Cashless Pre-Auth & Medical Audit Division, MedSecure Corporate Plus (Insurer2), "
            "Level 9, Maker Maxity, Bandra-Kurla Complex, Mumbai - 400051"
        ),
    ),
    Policy(
        insurer_id="INS2",
        insurer_name="Insurer2 (MedSecure Corporate Plus)",
        plan_name="Plan B — MedSecure Corporate Plus",
        policy_number="POL-INS2-PRIYA-4429-DEP",
        member_name="Priya Sen",
        member_role=MemberRole.DEPENDENT,
        primary_policyholder="Aarav Sen",
        sum_insured_inr=Decimal("500000.00"),
        annual_deductible_inr=Decimal("25000.00"),
        coinsurance_pct=Decimal("0.20"),
        annual_oop_max_inr=Decimal("120000.00"),
        pt_opd_sublimit_inr=Decimal("30000.00"),
        preauth_threshold_inr=Decimal("50000.00"),
        cob_rule="traditional_deductible_rollover",
        claims_email="claims.medsecure@insurer2-health.example.in",
        claims_address=(
            "Cashless Pre-Auth & Medical Audit Division, MedSecure Corporate Plus (Insurer2), "
            "Level 9, Maker Maxity, Bandra-Kurla Complex, Mumbai - 400051"
        ),
    ),
]

_INSURER_METADATA: dict[str, dict] = {
    "INS1": {
        "insurer_name": "Insurer1 (StarCorp Health Shield)",
        "plan_name": "Plan A — StarCorp Health Shield",
        "preauth_threshold_inr": Decimal("50000.00"),
        "turnaround_sla_hours": 72,
    },
    "INS2": {
        "insurer_name": "Insurer2 (MedSecure Corporate Plus)",
        "plan_name": "Plan B — MedSecure Corporate Plus",
        "preauth_threshold_inr": Decimal("50000.00"),
        "turnaround_sla_hours": 48,
    },
}

_CLINICAL_CODE_KB: list[dict] = [
    {
        "code_type": "ICD-10",
        "code": "S83.511A",
        "description": "Sprain/complete tear of anterior cruciate ligament of right knee, initial encounter",
        "medical_necessity_notes": (
            "Supports arthroscopic ACL reconstruction (CPT 29888) when MRI demonstrates "
            "complete mid-substance ACL disruption with knee instability."
        ),
        "keywords": {"acl", "anterior cruciate", "cruciate ligament", "knee tear", "29888", "aarav"},
    },
    {
        "code_type": "ICD-10",
        "code": "S83.241A",
        "description": "Other tear of medial meniscus, current injury, right knee, initial encounter",
        "medical_necessity_notes": (
            "Supports arthroscopic medial meniscectomy/repair (CPT 29881) when MRI confirms "
            "bucket-handle or displaced medial meniscus tear causing mechanical locking."
        ),
        "keywords": {"medial meniscus", "bucket-handle", "meniscus tear", "meniscectomy", "29881"},
    },
    {
        "code_type": "ICD-10",
        "code": "M54.50",
        "description": "Low back pain, unspecified",
        "medical_necessity_notes": (
            "Primary diagnosis for outpatient physical therapy evaluation (CPT 97161) and "
            "structured lumbar therapeutic exercise rehabilitation (CPT 97110)."
        ),
        "keywords": {"low back", "lower back", "lumbar", "back stiffness", "back pain", "pt", "physiotherapy"},
    },
    {
        "code_type": "CPT",
        "code": "29888",
        "description": "Arthroscopically aided anterior cruciate ligament repair/augmentation or reconstruction",
        "medical_necessity_notes": (
            "High-cost inpatient orthopedic procedure requiring prior authorization and MRI proof "
            "of complete ACL tear (ICD-10: S83.511A)."
        ),
        "keywords": {"acl", "anterior cruciate", "reconstruction", "29888"},
    },
    {
        "code_type": "CPT",
        "code": "29881",
        "description": "Arthroscopy, knee, surgical; with meniscectomy (medial OR lateral)",
        "medical_necessity_notes": (
            "Arthroscopic resection of displaced medial meniscus tear (ICD-10: S83.241A). "
            "Subject to Multiple Procedure Payment Reduction (MPPR) review when billed with CPT 29888."
        ),
        "keywords": {"meniscus", "meniscectomy", "bucket-handle", "arthroscopy", "29881"},
    },
    {
        "code_type": "CPT",
        "code": "97161",
        "description": "Physical therapy evaluation: low complexity (initial assessment & plan of care)",
        "medical_necessity_notes": (
            "Covers initial outpatient physiotherapy evaluation for chronic lower back stiffness (ICD-10: M54.50)."
        ),
        "keywords": {"pt evaluation", "physiotherapy evaluation", "initial evaluation", "posture assessment", "lower back", "lumbar", "physiotherapy"},
    },
    {
        "code_type": "CPT",
        "code": "97110",
        "description": "Therapeutic procedure, one or more areas, each 15 minutes; therapeutic exercises",
        "medical_necessity_notes": (
            "Covers supervised core stabilization, mobility, and lumbar therapeutic exercise sessions "
            "for chronic low back pain (ICD-10: M54.50)."
        ),
        "keywords": {"therapeutic exercise", "therapeutic exercises", "rehab", "lumbar", "lower back", "back stiffness", "physiotherapy", "pt"},
    },
]

_VALID_NECESSITY_PAIRS: dict[str, set[str]] = {
    "29888": {"S83.511A"},
    "29881": {"S83.241A"},
    "97161": {"M54.50"},
    "97110": {"M54.50"},
}


# ---------------------------------------------------------------------------
# Core Logic Functions (Shared by FastAPI Routes and MockInsurerClient)
# ---------------------------------------------------------------------------


def _normalize_code(code: str) -> str:
    return code.upper().replace("CPT", "").replace("ICD-10", "").replace(":", "").strip()


def get_member_policies_data(member_name: str) -> list[Policy]:
    """Return all active policies covering the named member (Primary or Dependent)."""
    needle = member_name.strip().lower()
    if not needle:
        return []
    matches = [
        p
        for p in _POLICY_CATALOG
        if needle == p.member_name.lower() or needle in p.member_name.lower()
    ]
    return [p.model_copy(deep=True) for p in matches]


def lookup_clinical_codes_data(clinical_description: str) -> dict[str, list[CodeCandidate]]:
    """Match free-text clinical findings or notes to structured ICD-10 and CPT candidates."""
    text = clinical_description.strip().lower()
    icd10_candidates: list[CodeCandidate] = []
    cpt_candidates: list[CodeCandidate] = []

    for entry in _CLINICAL_CODE_KB:
        hits = sum(1 for kw in entry["keywords"] if kw in text)
        if hits == 0:
            continue
        confidence = round(min(0.98, 0.74 + 0.06 * hits), 2)
        cand = CodeCandidate(
            code_type=entry["code_type"],
            code=entry["code"],
            description=entry["description"],
            medical_necessity_notes=entry["medical_necessity_notes"],
            confidence=confidence,
        )
        if entry["code_type"] == "ICD-10":
            icd10_candidates.append(cand)
        else:
            cpt_candidates.append(cand)

    icd10_candidates.sort(key=lambda c: c.confidence, reverse=True)
    cpt_candidates.sort(key=lambda c: c.confidence, reverse=True)
    return {
        "icd10_candidates": icd10_candidates,
        "cpt_candidates": cpt_candidates,
    }


def check_preauth_requirements_data(
    insurer_id: str,
    cpt_codes: list[str],
    estimated_amount_inr: Decimal | float | int | str,
) -> PreAuthRequirement:
    """Evaluate pre-authorization rules, required documents, SLA, and denial risks."""
    ins_key = insurer_id.strip().upper()
    if ins_key not in _INSURER_METADATA:
        raise KeyError(f"Unknown insurer_id: {insurer_id!r}")

    meta = _INSURER_METADATA[ins_key]
    amount = to_decimal(estimated_amount_inr)
    norm_cpts = [_normalize_code(c) for c in cpt_codes]
    surgical_cpts = {"29888", "29881"}
    is_surgical = any(c in surgical_cpts for c in norm_cpts)
    threshold = meta["preauth_threshold_inr"]
    required = is_surgical or amount >= threshold

    if required:
        reason = (
            f"Mandatory pre-authorization triggered for {meta['insurer_name']}: "
            f"estimated cost {format_inr(amount)} meets/exceeds {format_inr(threshold)} "
            f"inpatient surgical threshold."
        )
        required_docs = [
            "Signed Orthopedic Surgeon Cost Estimate with CPT codes",
            "3.0T MRI Knee Radiology Report confirming ligament/meniscus tear",
            "Completed Coordination of Benefits (COB) Primary/Secondary Declaration",
            "Primary & Secondary Policy ID Cards + Patient Photo KYC",
        ]
    else:
        reason = (
            f"Post-service OPD reimbursement pathway applies ({format_inr(amount)} is below "
            f"{format_inr(threshold)} pre-auth threshold and involves non-surgical OPD CPTs)."
        )
        required_docs = [
            "Itemized Clinic Invoice & Receipt",
            "Physiotherapist Clinical Notes & Session Attendance Log",
            "Primary Insurer Explanation of Benefits (EOB) for Secondary COB Claim",
            "Policy ID Cards + Cancelled Cheque / NEFT Details",
        ]

    denial_flags: list[str] = []
    if is_surgical:
        denial_flags.append(
            "HIGH DENIAL RISK if admitted without prior written pre-auth from BOTH Primary and Secondary insurers."
        )
    if "29888" in norm_cpts and "29881" in norm_cpts:
        denial_flags.append(
            "MPPR / Bundling Audit Note: CPT 29888 + CPT 29881 billed together; attach separate operative justification to prevent unbundling denials and confirm 50% secondary procedure fee adjustment."
        )
    if any(c in {"97161", "97110"} for c in norm_cpts):
        denial_flags.append(
            "OPD Physiotherapy Sub-Limit & Uncoded Invoice Check: Supply inferred ICD-10 (M54.50) and CPT codes (97161, 97110) on COB cover sheet."
        )

    return PreAuthRequirement(
        insurer_id=ins_key,
        insurer_name=meta["insurer_name"],
        plan_name=meta["plan_name"],
        required=required,
        reason=reason,
        required_documents=required_docs,
        turnaround_sla_hours=meta["turnaround_sla_hours"],
        denial_risk_flags=denial_flags,
    )


def verify_medical_necessity_data(
    icd10_codes: list[str],
    cpt_codes: list[str],
) -> MedicalNecessityResult:
    """Validate that every CPT procedure is backed by an aligned ICD-10 diagnosis."""
    norm_icds = {_normalize_code(c) for c in icd10_codes if c.strip()}
    norm_cpts = [_normalize_code(c) for c in cpt_codes if c.strip()]

    if not norm_icds or not norm_cpts:
        return MedicalNecessityResult(
            verified=False,
            matched_pairs=[],
            missing_pairs=["Both ICD-10 diagnosis codes and CPT procedure codes are required"],
            rationale="Cannot establish medical necessity without complete ICD-10 and CPT coding.",
        )

    matched: list[str] = []
    missing: list[str] = []
    for cpt in norm_cpts:
        allowed_icds = _VALID_NECESSITY_PAIRS.get(cpt)
        if not allowed_icds:
            missing.append(f"CPT {cpt} has no mapped medical necessity rule")
            continue
        overlap = sorted(norm_icds.intersection(allowed_icds))
        if overlap:
            matched.append(f"CPT {cpt} <- ICD-10 {', '.join(overlap)}")
        else:
            missing.append(
                f"CPT {cpt} requires aligned diagnosis from {sorted(allowed_icds)}"
            )

    verified = len(missing) == 0 and len(matched) > 0
    rationale = (
        "All procedure codes align with supporting diagnosis codes."
        if verified
        else "Medical necessity gaps detected: " + "; ".join(missing)
    )
    return MedicalNecessityResult(
        verified=verified,
        matched_pairs=matched,
        missing_pairs=missing,
        rationale=rationale,
    )


# ---------------------------------------------------------------------------
# FastAPI Service Routes
# ---------------------------------------------------------------------------


class CodeLookupRequest(BaseModel):
    clinical_description: str = Field(..., min_length=2)


class PreAuthCheckRequest(BaseModel):
    insurer_id: str
    cpt_codes: list[str]
    estimated_amount_inr: str | float | int


class MedicalNecessityRequest(BaseModel):
    icd10_codes: list[str]
    cpt_codes: list[str]


app = FastAPI(
    title="DuCO-Agent Mock Insurance & Clinical Coding API",
    version="1.0.0",
    description="Corporate health policy, ICD-10/CPT lookup, pre-auth, and medical necessity endpoints.",
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/policies/{member_name}", response_model=list[Policy])
def api_get_member_policies(member_name: str) -> list[Policy]:
    policies = get_member_policies_data(member_name)
    if not policies:
        raise HTTPException(status_code=404, detail=f"No policies found for member {member_name!r}")
    return policies


@app.post("/codes/lookup")
def api_lookup_clinical_codes(payload: CodeLookupRequest) -> dict:
    res = lookup_clinical_codes_data(payload.clinical_description)
    return {
        "icd10_candidates": [c.model_dump() for c in res["icd10_candidates"]],
        "cpt_candidates": [c.model_dump() for c in res["cpt_candidates"]],
    }


@app.post("/preauth/check", response_model=PreAuthRequirement)
def api_check_preauth_requirements(payload: PreAuthCheckRequest) -> PreAuthRequirement:
    try:
        return check_preauth_requirements_data(
            insurer_id=payload.insurer_id,
            cpt_codes=payload.cpt_codes,
            estimated_amount_inr=payload.estimated_amount_inr,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/medical-necessity/verify", response_model=MedicalNecessityResult)
def api_verify_medical_necessity(payload: MedicalNecessityRequest) -> MedicalNecessityResult:
    return verify_medical_necessity_data(
        icd10_codes=payload.icd10_codes,
        cpt_codes=payload.cpt_codes,
    )


# ---------------------------------------------------------------------------
# Direct Python / HTTP Wrapper for LangGraph Tool Execution
# ---------------------------------------------------------------------------


class MockInsurerClient:
    """Unified client supporting direct in-process execution or HTTP FastAPI calls."""

    def __init__(self, base_url: Optional[str] = None, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/") if base_url else None
        self.timeout = timeout

    def get_member_policies(self, member_name: str) -> list[Policy]:
        if self.base_url:
            resp = httpx.get(
                f"{self.base_url}/policies/{member_name}",
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return [Policy.model_validate(item) for item in resp.json()]
        return get_member_policies_data(member_name)

    def lookup_clinical_codes(self, clinical_description: str) -> dict[str, list[CodeCandidate]]:
        if self.base_url:
            resp = httpx.post(
                f"{self.base_url}/codes/lookup",
                json={"clinical_description": clinical_description},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            return {
                "icd10_candidates": [
                    CodeCandidate.model_validate(c) for c in data["icd10_candidates"]
                ],
                "cpt_candidates": [
                    CodeCandidate.model_validate(c) for c in data["cpt_candidates"]
                ],
            }
        return lookup_clinical_codes_data(clinical_description)

    def check_preauth_requirements(
        self,
        insurer_id: str,
        cpt_codes: list[str],
        estimated_amount_inr: Decimal | float | int | str,
    ) -> PreAuthRequirement:
        if self.base_url:
            resp = httpx.post(
                f"{self.base_url}/preauth/check",
                json={
                    "insurer_id": insurer_id,
                    "cpt_codes": cpt_codes,
                    "estimated_amount_inr": str(to_decimal(estimated_amount_inr)),
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return PreAuthRequirement.model_validate(resp.json())
        return check_preauth_requirements_data(insurer_id, cpt_codes, estimated_amount_inr)

    def verify_medical_necessity(
        self,
        icd10_codes: list[str],
        cpt_codes: list[str],
    ) -> MedicalNecessityResult:
        if self.base_url:
            resp = httpx.post(
                f"{self.base_url}/medical-necessity/verify",
                json={"icd10_codes": icd10_codes, "cpt_codes": cpt_codes},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return MedicalNecessityResult.model_validate(resp.json())
        return verify_medical_necessity_data(icd10_codes, cpt_codes)
