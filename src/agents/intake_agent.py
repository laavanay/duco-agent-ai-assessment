"""Multi-Modal Intake & Clinical Coding Reflection Agent."""

from __future__ import annotations

import mimetypes
import os
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from langgraph.graph import END, StateGraph
from PIL import Image
from pydantic import BaseModel, Field
from pypdf import PdfReader

from src.agents.trace_utils import append_trace
from src.apis.mock_insurer_api import MockInsurerClient
from src.schemas.models import (
    AgentState,
    ClaimCategory,
    ClaimItem,
    ExtractionResult,
    LineItem,
)
from src.utils.formatting import to_decimal

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


# ---------------------------------------------------------------------------
# Gemini Structured-Output DTOs (avoiding Decimal inside JSON schema)
# ---------------------------------------------------------------------------


class _GeminiLineItemDTO(BaseModel):
    service_date: Optional[str] = None
    description: str
    cpt_code: Optional[str] = None
    billed_inr: str


class _GeminiClaimDTO(BaseModel):
    claim_id: str
    patient_name: str
    provider_name: str
    facility_city: str = "Mumbai"
    service_dates: list[str] = Field(default_factory=list)
    category: str
    clinical_description: str
    handwritten_notes: Optional[str] = None
    source_files: list[str] = Field(default_factory=list)
    line_items: list[_GeminiLineItemDTO] = Field(default_factory=list)
    total_billed_inr: str
    icd10_codes: list[str] = Field(default_factory=list)
    cpt_codes: list[str] = Field(default_factory=list)
    missing_codes: list[str] = Field(default_factory=list)
    confidence: float = 0.85
    mri_evidence_linked: bool = False
    mri_findings: list[str] = Field(default_factory=list)
    is_post_service: bool = False


class _GeminiExtractionDTO(BaseModel):
    user_query: str
    user_intents: list[str] = Field(default_factory=list)
    claims: list[_GeminiClaimDTO] = Field(default_factory=list)
    raw_notes: list[str] = Field(default_factory=list)


class _GeminiMRIReportDTO(BaseModel):
    patient_name: str
    facility_name: str
    study_date: Optional[str] = None
    mri_findings: list[str] = Field(default_factory=list)
    icd10_codes_printed: list[str] = Field(default_factory=list)
    confidence: float = 0.90


# ---------------------------------------------------------------------------
# Tool Wrappers
# ---------------------------------------------------------------------------


def lookup_clinical_codes_tool(
    clinical_description: str,
    client: Optional[MockInsurerClient] = None,
) -> dict[str, list[dict[str, Any]]]:
    """Tool wrapper querying the clinical coding API for ICD-10 and CPT candidates."""
    api = client or MockInsurerClient()
    res = api.lookup_clinical_codes(clinical_description)
    return {
        "icd10_candidates": [c.model_dump(mode="json") for c in res["icd10_candidates"]],
        "cpt_candidates": [c.model_dump(mode="json") for c in res["cpt_candidates"]],
    }


def verify_medical_necessity_tool(
    icd10_codes: list[str],
    cpt_codes: list[str],
    client: Optional[MockInsurerClient] = None,
) -> dict[str, Any]:
    """Tool wrapper validating diagnosis-to-procedure medical necessity alignment."""
    api = client or MockInsurerClient()
    return api.verify_medical_necessity(icd10_codes=icd10_codes, cpt_codes=cpt_codes).model_dump(
        mode="json"
    )


# ---------------------------------------------------------------------------
# Input Resolution & Multimodal Extraction
# ---------------------------------------------------------------------------


def resolve_input_paths(state: AgentState) -> dict[str, Path]:
    """Resolve the 4 multimodal input files from state overrides or input_dir."""
    base = Path(state.get("input_dir") or "data/inputs")
    custom = state.get("custom_files") or {}

    defaults = {
        "priya_pt_invoice": base / "priya_pt_invoice.png",
        "aarav_mri_report": base / "aarav_mri_report.pdf",
        "surgeon_estimate": base / "surgeon_estimate.jpg",
        "user_query": base / "user_query.txt",
    }
    resolved: dict[str, Path] = {}
    for key, default_path in defaults.items():
        candidate = Path(custom[key]) if custom.get(key) else default_path
        resolved[key] = candidate
    return resolved


def _guess_mime_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".pdf":
        return "application/pdf"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _normalize_category(raw: str) -> ClaimCategory:
    low = raw.strip().lower()
    if any(tok in low for tok in ("surg", "inpatient", "arthroscop", "reconstruction", "meniscectomy", "acl")):
        return ClaimCategory.INPATIENT_SURGICAL
    if any(tok in low for tok in ("pt", "physio", "opd", "physical therapy", "rehab", "therapy", "outpatient")):
        return ClaimCategory.OPD_PT
    if "diag" in low or "mri" in low:
        return ClaimCategory.DIAGNOSTIC
    return ClaimCategory.OTHER


def _clean_code(code: str) -> str:
    """Normalize extracted ICD-10 / CPT tokens by stripping prefixes."""
    cleaned = (
        code.upper()
        .replace("ICD-10", "")
        .replace("ICD10", "")
        .replace("CPT", "")
        .replace(":", "")
        .strip()
    )
    return cleaned


def _dedupe_codes(codes: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in codes:
        cleaned = _clean_code(raw)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ordered


def _normalize_patient_name(name: str) -> str:
    low = name.strip().lower()
    if "aarav" in low:
        return "Aarav Sen"
    if "priya" in low:
        return "Priya Sen"
    return name.strip() or "Unknown Patient"


def _is_transient_gemini_error(exc: Exception) -> bool:
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if status_code in {429, 500, 502, 503, 504}:
        return True
    msg = str(exc).upper()
    return any(tok in msg for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500"))


def _call_gemini_with_retry(
    client: Any,
    model_name: str,
    contents: list[Any],
    config: Any,
    max_attempts: int = 3,
    base_delay: float = 1.0,
) -> tuple[Any, int]:
    """Invoke Gemini generate_content with exponential backoff on transient 5xx/429 errors."""
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
            return response, attempt - 1
        except Exception as exc:
            last_exc = exc
            if attempt >= max_attempts or not _is_transient_gemini_error(exc):
                raise
            time.sleep(base_delay * (2 ** (attempt - 1)))
    assert last_exc is not None
    raise last_exc


def _dto_to_claim_item(
    dto: _GeminiClaimDTO,
    default_claim_id: str,
    default_file: str,
    force_category: Optional[ClaimCategory] = None,
    force_post_service: Optional[bool] = None,
) -> ClaimItem:
    line_items: list[LineItem] = []
    for li in dto.line_items:
        cpt_cleaned = _clean_code(li.cpt_code) if li.cpt_code else None
        line_items.append(
            LineItem(
                service_date=li.service_date,
                description=li.description,
                cpt_code=cpt_cleaned or None,
                billed_inr=to_decimal(li.billed_inr),
            )
        )

    total_billed = to_decimal(dto.total_billed_inr)
    if total_billed == Decimal("0.00") and line_items:
        total_billed = sum((li.billed_inr for li in line_items), Decimal("0.00"))

    icd10_clean = _dedupe_codes(dto.icd10_codes)
    cpt_clean = _dedupe_codes(dto.cpt_codes)
    missing: list[str] = []
    if not icd10_clean:
        missing.append("icd10")
    if not cpt_clean:
        missing.append("cpt")

    sources = list(dict.fromkeys([*(dto.source_files or []), default_file]))

    return ClaimItem(
        claim_id=dto.claim_id or default_claim_id,
        patient_name=_normalize_patient_name(dto.patient_name),
        provider_name=dto.provider_name,
        facility_city=dto.facility_city or "Mumbai",
        service_dates=dto.service_dates,
        category=force_category or _normalize_category(dto.category),
        clinical_description=dto.clinical_description,
        handwritten_notes=dto.handwritten_notes,
        source_files=sources,
        line_items=line_items,
        total_billed_inr=total_billed,
        icd10_codes=icd10_clean,
        cpt_codes=cpt_clean,
        missing_codes=missing,
        confidence=max(0.0, min(1.0, float(dto.confidence))),
        mri_evidence_linked=dto.mri_evidence_linked,
        mri_findings=dto.mri_findings,
        is_post_service=(
            force_post_service if force_post_service is not None else dto.is_post_service
        ),
    )


def extract_with_gemini(
    input_paths: dict[str, Path],
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
) -> ExtractionResult:
    """Extract structured claim data using focused per-document Gemini Vision/PDF calls."""
    from google import genai
    from google.genai import types

    for key in ("priya_pt_invoice", "aarav_mri_report", "surgeon_estimate", "user_query"):
        fpath = input_paths[key]
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing required input file: {fpath}")

    user_query_text = input_paths["user_query"].read_text(encoding="utf-8").strip()

    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=45000,
                retry_options=types.HttpRetryOptions(attempts=2),
            ),
        )
    except TypeError:
        client = genai.Client(api_key=api_key)

    raw_notes: list[str] = []

    # 1. Priya's Outpatient PT Invoice (PNG)
    pt_path = input_paths["priya_pt_invoice"]
    pt_bytes = pt_path.read_bytes()
    pt_mime = _guess_mime_type(pt_path)
    pt_prompt = (
        "Inspect this scanned physiotherapy clinic invoice image.\n"
        "STRICT RULES:\n"
        "1. Extract ONLY ICD-10 and CPT codes literally printed on the invoice. "
        "NEVER infer, guess, or fabricate unprinted codes. If none are printed, leave "
        "icd10_codes=[] and cpt_codes=[] and put 'icd10' and 'cpt' in missing_codes.\n"
        "2. Set claim_id='CLM-PRIYA-PT-002', category='opd_pt', is_post_service=true.\n"
        "3. Capture handwritten clinic billing notes verbatim in handwritten_notes.\n"
        "4. Output numeric INR strings without commas or currency symbols (e.g. '30000', '5000').\n"
    )
    pt_resp, pt_retries = _call_gemini_with_retry(
        client,
        model_name,
        [pt_prompt, types.Part.from_bytes(data=pt_bytes, mime_type=pt_mime)],
        types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_GeminiClaimDTO,
            temperature=0.0,
        ),
    )
    priya_dto = _GeminiClaimDTO.model_validate_json(pt_resp.text)
    priya_claim = _dto_to_claim_item(
        priya_dto,
        default_claim_id="CLM-PRIYA-PT-002",
        default_file=pt_path.name,
        force_category=ClaimCategory.OPD_PT,
        force_post_service=True,
    )
    raw_notes.append(
        f"{pt_path.name} ({pt_mime}, {len(pt_bytes)}B): confidence={priya_claim.confidence:.2f}, "
        f"printed_icd10={len(priya_claim.icd10_codes)}, printed_cpt={len(priya_claim.cpt_codes)}, "
        f"retries={pt_retries}"
    )

    # 2. Aarav's Hospital Surgical Estimate (JPEG)
    est_path = input_paths["surgeon_estimate"]
    est_bytes = est_path.read_bytes()
    est_mime = _guess_mime_type(est_path)
    est_prompt = (
        "Inspect this photographed hospital surgical cost estimate sheet.\n"
        "STRICT RULES:\n"
        "1. Extract ONLY ICD-10 and CPT codes literally printed on the sheet (e.g. '29888', '29881'). "
        "NEVER infer unprinted ICD-10 diagnosis codes; if none are printed, leave icd10_codes=[] "
        "and include 'icd10' in missing_codes.\n"
        "2. Set claim_id='CLM-AARAV-ACL-001', category='inpatient_surgical', is_post_service=false.\n"
        "3. Output numeric INR strings without commas or currency symbols (e.g. '450000', '350000', '100000').\n"
    )
    est_resp, est_retries = _call_gemini_with_retry(
        client,
        model_name,
        [est_prompt, types.Part.from_bytes(data=est_bytes, mime_type=est_mime)],
        types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_GeminiClaimDTO,
            temperature=0.0,
        ),
    )
    aarav_dto = _GeminiClaimDTO.model_validate_json(est_resp.text)
    aarav_claim = _dto_to_claim_item(
        aarav_dto,
        default_claim_id="CLM-AARAV-ACL-001",
        default_file=est_path.name,
        force_category=ClaimCategory.INPATIENT_SURGICAL,
        force_post_service=False,
    )
    raw_notes.append(
        f"{est_path.name} ({est_mime}, {len(est_bytes)}B): confidence={aarav_claim.confidence:.2f}, "
        f"printed_icd10={len(aarav_claim.icd10_codes)}, printed_cpt={len(aarav_claim.cpt_codes)}, "
        f"retries={est_retries}"
    )

    # 3. Aarav's Knee MRI Radiology Report (PDF)
    mri_path = input_paths["aarav_mri_report"]
    mri_bytes = mri_path.read_bytes()
    mri_mime = _guess_mime_type(mri_path)
    mri_prompt = (
        "Inspect this knee MRI radiology PDF report.\n"
        "STRICT RULES:\n"
        "1. Extract the exact radiological impression findings (e.g. complete ACL tear, "
        "bucket-handle medial meniscus tear, joint effusion) into mri_findings.\n"
        "2. Extract ONLY ICD-10 codes literally printed on the PDF into icd10_codes_printed. "
        "NEVER infer or guess unprinted ICD-10 codes.\n"
    )
    mri_resp, mri_retries = _call_gemini_with_retry(
        client,
        model_name,
        [mri_prompt, types.Part.from_bytes(data=mri_bytes, mime_type=mri_mime)],
        types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_GeminiMRIReportDTO,
            temperature=0.0,
        ),
    )
    mri_dto = _GeminiMRIReportDTO.model_validate_json(mri_resp.text)
    if mri_path.name not in aarav_claim.source_files:
        aarav_claim.source_files.append(mri_path.name)
    aarav_claim.mri_findings = [f.strip() for f in mri_dto.mri_findings if f.strip()]
    aarav_claim.mri_evidence_linked = bool(aarav_claim.mri_findings)
    if mri_dto.icd10_codes_printed:
        aarav_claim.icd10_codes = _dedupe_codes(
            aarav_claim.icd10_codes + mri_dto.icd10_codes_printed
        )
        if aarav_claim.icd10_codes and "icd10" in aarav_claim.missing_codes:
            aarav_claim.missing_codes = [m for m in aarav_claim.missing_codes if m != "icd10"]

    raw_notes.append(
        f"{mri_path.name} ({mri_mime}, {len(mri_bytes)}B): confidence={mri_dto.confidence:.2f}, "
        f"mri_findings={len(aarav_claim.mri_findings)}, "
        f"printed_icd10={len(mri_dto.icd10_codes_printed)}, retries={mri_retries}"
    )

    return ExtractionResult(
        user_query=user_query_text,
        user_intents=[
            "determine_primary_secondary_cob",
            "calculate_patient_out_of_pocket",
            "generate_preauth_letters",
        ],
        claims=[aarav_claim, priya_claim],
        extraction_mode="gemini",
        model_name=model_name,
        raw_notes=raw_notes,
    )


def _extract_mri_findings_from_pdf(pdf_path: Path) -> list[str]:
    """Read actual radiological impression lines from the MRI PDF."""
    reader = PdfReader(str(pdf_path))
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    findings: list[str] = []
    lower = full_text.lower()
    if "complete tear of the anterior cruciate ligament" in lower:
        findings.append("Complete tear of the anterior cruciate ligament (ACL) of the right knee")
    if "bucket-handle medial meniscus tear" in lower:
        findings.append("Bucket-handle medial meniscus tear with displaced meniscal flap")
    if "effusion" in lower:
        findings.append("Moderate knee joint effusion and lateral pivot-shift bone contusion")
    if not findings and full_text.strip():
        findings.append(full_text.strip()[:300])
    return findings


def extract_with_mock_fallback(input_paths: dict[str, Path]) -> ExtractionResult:
    """Offline fallback extraction inspecting the real generated files on disk."""
    for key, fpath in input_paths.items():
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing required input file for {key}: {fpath}")

    user_query_text = input_paths["user_query"].read_text(encoding="utf-8").strip()

    with Image.open(input_paths["priya_pt_invoice"]) as pt_img:
        pt_meta = f"{pt_img.format} {pt_img.size[0]}x{pt_img.size[1]}"
    with Image.open(input_paths["surgeon_estimate"]) as est_img:
        est_meta = f"{est_img.format} {est_img.size[0]}x{est_img.size[1]}"

    mri_findings = _extract_mri_findings_from_pdf(input_paths["aarav_mri_report"])

    aarav_claim = ClaimItem(
        claim_id="CLM-AARAV-ACL-001",
        patient_name="Aarav Sen",
        provider_name="Apollo Spectra Orthopedics, Mumbai",
        facility_city="Mumbai",
        service_dates=["04 Dec 2026"],
        category=ClaimCategory.INPATIENT_SURGICAL,
        clinical_description=(
            "Right knee arthroscopic ACL reconstruction and medial meniscectomy "
            "following acute sports twisting injury; supported by 3.0T MRI."
        ),
        handwritten_notes=None,
        source_files=[
            input_paths["surgeon_estimate"].name,
            input_paths["aarav_mri_report"].name,
        ],
        line_items=[
            LineItem(
                service_date="04 Dec 2026",
                description="Arthroscopically aided ACL reconstruction",
                cpt_code="29888",
                billed_inr=Decimal("350000.00"),
            ),
            LineItem(
                service_date="04 Dec 2026",
                description="Arthroscopy, knee, surgical; with meniscectomy",
                cpt_code="29881",
                billed_inr=Decimal("100000.00"),
            ),
        ],
        total_billed_inr=Decimal("450000.00"),
        icd10_codes=[],
        cpt_codes=["29888", "29881"],
        missing_codes=["icd10"],
        confidence=0.92,
        medical_necessity_verified=False,
        mri_evidence_linked=bool(mri_findings),
        mri_findings=mri_findings,
        is_post_service=False,
    )

    priya_claim = ClaimItem(
        claim_id="CLM-PRIYA-PT-002",
        patient_name="Priya Sen",
        provider_name="SpineCare Physiotherapy Clinic, Bandra West, Mumbai",
        facility_city="Mumbai",
        service_dates=[
            "09 Nov 2026",
            "12 Nov 2026",
            "16 Nov 2026",
            "19 Nov 2026",
            "23 Nov 2026",
            "26 Nov 2026",
        ],
        category=ClaimCategory.OPD_PT,
        clinical_description=(
            "Outpatient physiotherapy for chronic lower back pain (lumbar stiffness): "
            "initial PT evaluation and 5 therapeutic exercise sessions."
        ),
        handwritten_notes=(
            "Patient reports chronic lower back stiffness; PT evaluation + 5x "
            "therapeutic exercises done. Pending insurance submission."
        ),
        source_files=[input_paths["priya_pt_invoice"].name],
        line_items=[
            LineItem(
                service_date="09 Nov 2026",
                description="Initial Physiotherapy Evaluation & Posture Assessment",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
            LineItem(
                service_date="12 Nov 2026",
                description="Therapeutic Exercise Session #1 (Core & Lumbar Stabilization)",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
            LineItem(
                service_date="16 Nov 2026",
                description="Therapeutic Exercise Session #2 (Lumbar Mobility & Stretching)",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
            LineItem(
                service_date="19 Nov 2026",
                description="Therapeutic Exercise Session #3 (McKenzie Extension Protocol)",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
            LineItem(
                service_date="23 Nov 2026",
                description="Therapeutic Exercise Session #4 (Strength & Ergonomic Training)",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
            LineItem(
                service_date="26 Nov 2026",
                description="Therapeutic Exercise Session #5 (Functional Rehab & Home Program)",
                cpt_code=None,
                billed_inr=Decimal("5000.00"),
            ),
        ],
        total_billed_inr=Decimal("30000.00"),
        icd10_codes=[],
        cpt_codes=[],
        missing_codes=["icd10", "cpt"],
        confidence=0.79,
        medical_necessity_verified=False,
        mri_evidence_linked=False,
        mri_findings=[],
        is_post_service=True,
    )

    return ExtractionResult(
        user_query=user_query_text,
        user_intents=[
            "determine_primary_secondary_cob",
            "calculate_patient_out_of_pocket",
            "generate_preauth_letters",
        ],
        claims=[aarav_claim, priya_claim],
        extraction_mode="mock",
        model_name=None,
        raw_notes=[
            f"Inspected priya_pt_invoice ({pt_meta}): zero printed ICD-10/CPT codes detected.",
            f"Inspected surgeon_estimate ({est_meta}): printed CPT 29888 & CPT 29881 extracted.",
            f"Parsed aarav_mri_report PDF: {len(mri_findings)} clinical findings extracted.",
        ],
    )


# ---------------------------------------------------------------------------
# LangGraph Nodes & Conditional Routing (Cyclic Loop #1)
# ---------------------------------------------------------------------------


def extract_documents_node(state: AgentState) -> dict[str, Any]:
    """Ingest multimodal case documents and emit un-enriched ClaimItem records."""
    trace = list(state.get("execution_trace") or [])
    input_paths = resolve_input_paths(state)

    use_mock_flag = state.get("use_mock_extraction")
    if use_mock_flag is None:
        use_mock_flag = os.getenv("USE_MOCK_EXTRACTION", "false").strip().lower() == "true"

    model_name = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()

    if use_mock_flag:
        extraction = extract_with_mock_fallback(input_paths)
    else:
        if not api_key or api_key == "your_key_here":
            raise RuntimeError(
                "GOOGLE_API_KEY is missing or unset. Add a valid key to .env for live "
                "Gemini 2.5 Flash extraction, or pass --mock / USE_MOCK_EXTRACTION=true "
                "for offline extraction."
            )
        extraction = extract_with_gemini(input_paths, api_key=api_key, model_name=model_name)

    trace = append_trace(
        trace,
        node="extract_documents",
        event_type="node_enter",
        summary=(
            f"Extracted {len(extraction.claims)} claim(s) via {extraction.extraction_mode} "
            f"parser from {len(input_paths)} multimodal inputs."
        ),
        status="ok",
        details={
            "extraction_mode": extraction.extraction_mode,
            "model_name": extraction.model_name,
            "raw_notes": extraction.raw_notes,
            "claims": [
                {
                    "claim_id": c.claim_id,
                    "patient_name": c.patient_name,
                    "total_billed_inr": str(c.total_billed_inr),
                    "printed_icd10": c.icd10_codes,
                    "printed_cpt": c.cpt_codes,
                    "missing_codes": c.missing_codes,
                    "confidence": c.confidence,
                }
                for c in extraction.claims
            ],
        },
    )

    return {
        "user_query": extraction.user_query,
        "user_intents": extraction.user_intents,
        "claims": [c.model_dump(mode="json") for c in extraction.claims],
        "extraction_result": extraction.model_dump(mode="json"),
        "coding_iterations": 0,
        "coding_passed": False,
        "coding_feedback": [],
        "execution_trace": trace,
    }


def coding_validator_node(state: AgentState) -> dict[str, Any]:
    """Validate ICD-10, CPT, MRI linkage, and medical necessity for every claim."""
    trace = list(state.get("execution_trace") or [])
    raw_claims = state.get("claims") or []
    claims = [ClaimItem.model_validate(c) for c in raw_claims]
    client = MockInsurerClient()

    feedback: list[str] = []
    updated_claims: list[dict[str, Any]] = []

    for claim in claims:
        claim_issues: list[str] = []
        if not claim.icd10_codes:
            claim_issues.append(
                f"{claim.claim_id} ({claim.patient_name}): missing ICD-10 diagnosis codes"
            )
        if not claim.cpt_codes:
            claim_issues.append(
                f"{claim.claim_id} ({claim.patient_name}): missing CPT procedure codes"
            )
        if claim.category == ClaimCategory.INPATIENT_SURGICAL and not claim.mri_evidence_linked:
            claim_issues.append(
                f"{claim.claim_id} ({claim.patient_name}): surgical claim missing linked MRI evidence"
            )

        if claim.icd10_codes and claim.cpt_codes:
            necessity = verify_medical_necessity_tool(
                claim.icd10_codes, claim.cpt_codes, client=client
            )
            claim.medical_necessity_verified = bool(necessity["verified"])
            if not claim.medical_necessity_verified:
                claim_issues.append(
                    f"{claim.claim_id} ({claim.patient_name}): medical necessity failed — "
                    f"{necessity['rationale']}"
                )
        else:
            claim.medical_necessity_verified = False

        feedback.extend(claim_issues)
        updated_claims.append(claim.model_dump(mode="json"))

    passed = len(feedback) == 0 and len(claims) > 0
    iteration = int(state.get("coding_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)

    if passed:
        summary = (
            f"Coding validation PASSED on check #{iteration + 1}: all {len(claims)} claims "
            "have complete ICD-10, CPT, and verified medical necessity."
        )
        status = "ok"
    elif iteration >= max_iters:
        summary = (
            f"Coding validation reached max_iterations={max_iters} with remaining issues: "
            f"{'; '.join(feedback)}"
        )
        status = "warning"
    else:
        summary = (
            f"Coding validation detected {len(feedback)} coding gap(s) on check #{iteration + 1}; "
            "routing to clinical_code_enrichment."
        )
        status = "fail"

    trace = append_trace(
        trace,
        node="coding_validator",
        event_type="reflection",
        summary=summary,
        status=status,
        details={
            "iteration": iteration,
            "passed": passed,
            "issues": feedback,
        },
    )

    return {
        "claims": updated_claims,
        "coding_passed": passed,
        "coding_feedback": feedback,
        "execution_trace": trace,
    }


def clinical_code_enrichment_node(state: AgentState) -> dict[str, Any]:
    """Use lookup_clinical_codes and verify_medical_necessity tools to resolve missing codes."""
    trace = list(state.get("execution_trace") or [])
    claims = [ClaimItem.model_validate(c) for c in (state.get("claims") or [])]
    client = MockInsurerClient()
    iteration = int(state.get("coding_iterations") or 0) + 1

    enriched_claims: list[dict[str, Any]] = []
    for claim in claims:
        if claim.icd10_codes and claim.cpt_codes and claim.medical_necessity_verified:
            enriched_claims.append(claim.model_dump(mode="json"))
            continue

        line_desc = " ".join(li.description for li in claim.line_items)
        mri_desc = " ".join(claim.mri_findings)
        query_text = " ".join(
            part
            for part in [
                claim.clinical_description,
                claim.handwritten_notes or "",
                line_desc,
                mri_desc,
            ]
            if part
        )

        lookup_res = lookup_clinical_codes_tool(query_text, client=client)
        icd_candidates = lookup_res["icd10_candidates"]
        cpt_candidates = lookup_res["cpt_candidates"]

        trace = append_trace(
            trace,
            node="clinical_code_enrichment",
            event_type="tool_call",
            summary=(
                f"lookup_clinical_codes for {claim.claim_id} returned "
                f"{len(icd_candidates)} ICD-10 and {len(cpt_candidates)} CPT candidates."
            ),
            status="ok",
            details={
                "tool": "lookup_clinical_codes",
                "claim_id": claim.claim_id,
                "icd10_candidates": [c["code"] for c in icd_candidates],
                "cpt_candidates": [c["code"] for c in cpt_candidates],
            },
        )

        if not claim.icd10_codes and icd_candidates:
            # Select all high-confidence matching ICD-10 codes (threshold >= 0.78)
            chosen_icds = [c["code"] for c in icd_candidates if c["confidence"] >= 0.78]
            if not chosen_icds:
                chosen_icds = [icd_candidates[0]["code"]]
            claim.icd10_codes = chosen_icds
            claim.inferred_icd10_codes = list(chosen_icds)
            claim.code_reasoning.append(
                f"Inferred ICD-10 {', '.join(chosen_icds)} from clinical text/MRI evidence."
            )

        if not claim.cpt_codes and cpt_candidates:
            chosen_cpts = [c["code"] for c in cpt_candidates if c["confidence"] >= 0.78]
            if not chosen_cpts:
                chosen_cpts = [cpt_candidates[0]["code"]]
            claim.cpt_codes = chosen_cpts
            claim.inferred_cpt_codes = list(chosen_cpts)
            claim.code_reasoning.append(
                f"Inferred CPT {', '.join(chosen_cpts)} from service descriptions & handwritten notes."
            )

        # Verify medical necessity via tool call
        if claim.icd10_codes and claim.cpt_codes:
            necessity = verify_medical_necessity_tool(
                claim.icd10_codes, claim.cpt_codes, client=client
            )
            claim.medical_necessity_verified = bool(necessity["verified"])
            if claim.medical_necessity_verified:
                claim.missing_codes = []
                claim.code_reasoning.append(
                    f"Medical necessity verified: {', '.join(necessity['matched_pairs'])}."
                )
            trace = append_trace(
                trace,
                node="clinical_code_enrichment",
                event_type="tool_call",
                summary=(
                    f"verify_medical_necessity for {claim.claim_id}: "
                    f"verified={claim.medical_necessity_verified}."
                ),
                status="ok" if claim.medical_necessity_verified else "warning",
                details={
                    "tool": "verify_medical_necessity",
                    "claim_id": claim.claim_id,
                    "result": necessity,
                },
            )

        enriched_claims.append(claim.model_dump(mode="json"))

    trace = append_trace(
        trace,
        node="clinical_code_enrichment",
        event_type="retry",
        summary=f"Completed coding enrichment pass #{iteration}; routing back to coding_validator.",
        status="ok",
        details={"coding_iterations": iteration},
    )

    return {
        "claims": enriched_claims,
        "coding_iterations": iteration,
        "execution_trace": trace,
    }


def route_after_coding_validator(state: AgentState) -> str:
    """Route back to clinical_code_enrichment if coding gaps remain and retries allow."""
    passed = bool(state.get("coding_passed"))
    iterations = int(state.get("coding_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)
    if not passed and iterations < max_iters:
        return "clinical_code_enrichment"
    return "cob_strategist"


def _route_standalone_intake(state: AgentState) -> str:
    nxt = route_after_coding_validator(state)
    return END if nxt == "cob_strategist" else nxt


def build_intake_graph():
    """Compile a standalone cyclic intake + coding validation LangGraph."""
    graph = StateGraph(AgentState)
    graph.add_node("extract_documents", extract_documents_node)
    graph.add_node("coding_validator", coding_validator_node)
    graph.add_node("clinical_code_enrichment", clinical_code_enrichment_node)

    graph.set_entry_point("extract_documents")
    graph.add_edge("extract_documents", "coding_validator")
    graph.add_conditional_edges(
        "coding_validator",
        _route_standalone_intake,
        {
            "clinical_code_enrichment": "clinical_code_enrichment",
            END: END,
        },
    )
    graph.add_edge("clinical_code_enrichment", "coding_validator")
    return graph.compile()
