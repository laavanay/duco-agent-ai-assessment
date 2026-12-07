"""Unit and integration tests for the Multi-Modal Intake & Coding Reflection Agent."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.agents.intake_agent import (
    build_intake_graph,
    coding_validator_node,
    extract_with_gemini,
    resolve_input_paths,
)
from src.mock_data.generate_inputs import generate_all_inputs
from src.schemas.models import ClaimCategory, ClaimItem


def test_intake_cyclic_coding_reflection_loop(tmp_path: Path):
    """Verify coding_validator catches Priya's missing codes and Aarav's missing ICD-10s."""
    generate_all_inputs(output_dir=tmp_path, overwrite=True)

    graph = build_intake_graph()
    final_state = graph.invoke(
        {
            "input_dir": str(tmp_path),
            "use_mock_extraction": True,
            "max_iterations": 3,
            "execution_trace": [],
        }
    )

    assert final_state["coding_passed"] is True
    assert final_state["coding_iterations"] == 1
    assert final_state["coding_feedback"] == []

    claims_by_patient = {c["patient_name"]: c for c in final_state["claims"]}
    aarav = claims_by_patient["Aarav Sen"]
    priya = claims_by_patient["Priya Sen"]

    assert Decimal(str(aarav["total_billed_inr"])) == Decimal("450000.00")
    assert set(aarav["cpt_codes"]) == {"29888", "29881"}
    assert set(aarav["icd10_codes"]) == {"S83.511A", "S83.241A"}
    assert set(aarav["inferred_icd10_codes"]) == {"S83.511A", "S83.241A"}
    assert aarav["mri_evidence_linked"] is True
    assert aarav["medical_necessity_verified"] is True

    assert Decimal(str(priya["total_billed_inr"])) == Decimal("30000.00")
    assert priya["icd10_codes"] == ["M54.50"]
    assert set(priya["cpt_codes"]) == {"97161", "97110"}
    assert priya["inferred_icd10_codes"] == ["M54.50"]
    assert set(priya["inferred_cpt_codes"]) == {"97161", "97110"}
    assert priya["medical_necessity_verified"] is True

    trace = final_state["execution_trace"]
    validator_events = [e for e in trace if e["node"] == "coding_validator"]
    assert len(validator_events) == 2
    assert validator_events[0]["status"] == "fail"
    assert validator_events[1]["status"] == "ok"
    tool_events = [e for e in trace if e["event_type"] == "tool_call"]
    assert len(tool_events) >= 4


def test_missing_api_key_raises_when_live_mode(tmp_path: Path, monkeypatch):
    generate_all_inputs(output_dir=tmp_path, overwrite=True)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("USE_MOCK_EXTRACTION", "false")

    graph = build_intake_graph()
    with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
        graph.invoke(
            {
                "input_dir": str(tmp_path),
                "use_mock_extraction": False,
                "execution_trace": [],
            }
        )


def test_max_iterations_guard_terminates_cleanly():
    """Verify uncodable clinical text loops at most max_iterations and exits safely."""
    uncodable_claim = ClaimItem(
        claim_id="CLM-UNKNOWN-999",
        patient_name="Unknown Patient",
        provider_name="General Clinic",
        category=ClaimCategory.OTHER,
        clinical_description="Unmapped miscellaneous wellness visit without keywords",
        total_billed_inr=Decimal("1000.00"),
        icd10_codes=[],
        cpt_codes=[],
        missing_codes=["icd10", "cpt"],
    )

    from langgraph.graph import END, StateGraph
    from src.agents.intake_agent import clinical_code_enrichment_node, _route_standalone_intake
    from src.schemas.models import AgentState

    g = StateGraph(AgentState)
    g.add_node("coding_validator", coding_validator_node)
    g.add_node("clinical_code_enrichment", clinical_code_enrichment_node)
    g.set_entry_point("coding_validator")
    g.add_conditional_edges(
        "coding_validator",
        _route_standalone_intake,
        {"clinical_code_enrichment": "clinical_code_enrichment", END: END},
    )
    g.add_edge("clinical_code_enrichment", "coding_validator")
    compiled = g.compile()

    result = compiled.invoke(
        {
            "claims": [uncodable_claim.model_dump(mode="json")],
            "coding_iterations": 0,
            "max_iterations": 3,
            "execution_trace": [],
        }
    )
    assert result["coding_iterations"] == 3
    assert result["coding_passed"] is False


def test_extract_with_gemini_multimodal_payload(tmp_path: Path):
    """Verify per-document Gemini Vision/PDF extraction, code cleaning, and MRI linking."""
    generate_all_inputs(output_dir=tmp_path, overwrite=True)
    input_paths = resolve_input_paths({"input_dir": str(tmp_path)})

    pt_payload = {
        "claim_id": "CLM-PRIYA-PT-002",
        "patient_name": "Priya",
        "provider_name": "SpineCare Physiotherapy Clinic",
        "facility_city": "Mumbai",
        "service_dates": ["09 Nov 2026"],
        "category": "Physical Therapy",
        "clinical_description": "Chronic lower back stiffness; PT evaluation and exercises",
        "handwritten_notes": "Pending insurance submission.",
        "source_files": ["priya_pt_invoice.png"],
        "line_items": [
            {
                "service_date": "09 Nov 2026",
                "description": "PT Evaluation",
                "cpt_code": None,
                "billed_inr": "30000",
            }
        ],
        "total_billed_inr": "30000",
        "icd10_codes": [],
        "cpt_codes": [],
        "missing_codes": ["icd10", "cpt"],
        "confidence": 0.81,
        "mri_evidence_linked": False,
        "mri_findings": [],
        "is_post_service": True,
    }
    est_payload = {
        "claim_id": "CLM-AARAV-ACL-001",
        "patient_name": "Aarav",
        "provider_name": "Apollo Spectra Orthopedics, Mumbai",
        "facility_city": "Mumbai",
        "service_dates": ["04 Dec 2026"],
        "category": "Arthroscopic Surgery",
        "clinical_description": "ACL reconstruction and medial meniscectomy",
        "handwritten_notes": None,
        "source_files": ["surgeon_estimate.jpg"],
        "line_items": [
            {
                "service_date": "04 Dec 2026",
                "description": "ACL reconstruction",
                "cpt_code": "CPT 29888",
                "billed_inr": "350000",
            },
            {
                "service_date": "04 Dec 2026",
                "description": "Meniscectomy",
                "cpt_code": "CPT 29881",
                "billed_inr": "100000",
            },
        ],
        "total_billed_inr": "450000",
        "icd10_codes": [],
        "cpt_codes": ["CPT 29888", "CPT 29881"],
        "missing_codes": ["icd10"],
        "confidence": 0.94,
        "mri_evidence_linked": False,
        "mri_findings": [],
        "is_post_service": False,
    }
    mri_payload = {
        "patient_name": "Aarav Sen",
        "facility_name": "Kokilaben Diagnostics, Mumbai",
        "study_date": "02 Dec 2026",
        "mri_findings": [
            "Complete tear of the anterior cruciate ligament (ACL)",
            "Bucket-handle medial meniscus tear",
        ],
        "icd10_codes_printed": [],
        "confidence": 0.96,
    }

    captured_calls = []

    class _FakeModels:
        def generate_content(self, **kwargs):
            captured_calls.append(kwargs)
            idx = len(captured_calls)
            if idx == 1:
                return SimpleNamespace(text=json.dumps(pt_payload))
            if idx == 2:
                return SimpleNamespace(text=json.dumps(est_payload))
            return SimpleNamespace(text=json.dumps(mri_payload))

    class _FakeClient:
        def __init__(self, api_key: str, **_kwargs):
            self.api_key = api_key
            self.models = _FakeModels()

    with patch("google.genai.Client", _FakeClient):
        result = extract_with_gemini(input_paths, api_key="test-key-123", model_name="gemini-2.5-flash")

    assert result.extraction_mode == "gemini"
    assert result.model_name == "gemini-2.5-flash"
    assert len(result.claims) == 2
    assert len(captured_calls) == 3

    by_patient = {c.patient_name: c for c in result.claims}
    aarav = by_patient["Aarav Sen"]
    priya = by_patient["Priya Sen"]

    assert aarav.total_billed_inr == Decimal("450000.00")
    assert aarav.cpt_codes == ["29888", "29881"]
    assert aarav.icd10_codes == []
    assert aarav.mri_evidence_linked is True
    assert len(aarav.mri_findings) == 2

    assert priya.total_billed_inr == Decimal("30000.00")
    assert priya.icd10_codes == []
    assert priya.cpt_codes == []
    assert priya.missing_codes == ["icd10", "cpt"]

    sent_mimes = []
    for call in captured_calls:
        for part in call["contents"]:
            if hasattr(part, "inline_data") and part.inline_data is not None:
                sent_mimes.append(part.inline_data.mime_type)
    assert sent_mimes == ["image/png", "image/jpeg", "application/pdf"]


def test_extract_with_gemini_retries_transient_503(tmp_path: Path):
    """Verify transient 503 UNAVAILABLE errors retry cleanly and succeed."""
    generate_all_inputs(output_dir=tmp_path, overwrite=True)
    input_paths = resolve_input_paths({"input_dir": str(tmp_path)})

    pt_payload = {
        "claim_id": "CLM-PRIYA-PT-002",
        "patient_name": "Priya Sen",
        "provider_name": "SpineCare Physiotherapy Clinic",
        "category": "opd_pt",
        "clinical_description": "Chronic lower back stiffness",
        "total_billed_inr": "30000",
        "icd10_codes": [],
        "cpt_codes": [],
        "missing_codes": ["icd10", "cpt"],
        "is_post_service": True,
    }
    est_payload = {
        "claim_id": "CLM-AARAV-ACL-001",
        "patient_name": "Aarav Sen",
        "provider_name": "Apollo Spectra Orthopedics",
        "category": "inpatient_surgical",
        "clinical_description": "ACL reconstruction",
        "total_billed_inr": "450000",
        "icd10_codes": [],
        "cpt_codes": ["29888", "29881"],
        "missing_codes": ["icd10"],
        "is_post_service": False,
    }
    mri_payload = {
        "patient_name": "Aarav Sen",
        "facility_name": "Kokilaben Diagnostics",
        "mri_findings": ["Complete ACL tear"],
        "icd10_codes_printed": [],
    }

    attempts = {"count": 0}

    class _FlakyModels:
        def generate_content(self, **_kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("503 UNAVAILABLE: model experiencing high demand")
            idx = attempts["count"] - 1
            if idx == 1:
                return SimpleNamespace(text=json.dumps(pt_payload))
            if idx == 2:
                return SimpleNamespace(text=json.dumps(est_payload))
            return SimpleNamespace(text=json.dumps(mri_payload))

    class _FlakyClient:
        def __init__(self, api_key: str, **_kwargs):
            self.models = _FlakyModels()

    with (
        patch("google.genai.Client", _FlakyClient),
        patch("src.agents.intake_agent.time.sleep", return_value=None),
    ):
        result = extract_with_gemini(input_paths, api_key="test-key-123")

    assert attempts["count"] == 4
    assert len(result.claims) == 2
    assert "retries=1" in result.raw_notes[0]
