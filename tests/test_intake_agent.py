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
    """Verify Gemini Vision/PDF extraction sends PNG, PDF, and JPEG parts and parses JSON."""
    generate_all_inputs(output_dir=tmp_path, overwrite=True)
    input_paths = resolve_input_paths({"input_dir": str(tmp_path)})

    fake_payload = {
        "user_query": "Test user query",
        "user_intents": ["determine_primary_secondary_cob"],
        "claims": [
            {
                "claim_id": "CLM-PRIYA-PT-002",
                "patient_name": "Priya Sen",
                "provider_name": "SpineCare Physiotherapy Clinic",
                "facility_city": "Mumbai",
                "service_dates": ["09 Nov 2026"],
                "category": "opd_pt",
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
        ],
        "raw_notes": ["No codes printed on invoice"],
    }

    captured_calls = []

    class _FakeModels:
        def generate_content(self, **kwargs):
            captured_calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(fake_payload))

    class _FakeClient:
        def __init__(self, api_key: str):
            self.api_key = api_key
            self.models = _FakeModels()

    with patch("google.genai.Client", _FakeClient):
        result = extract_with_gemini(input_paths, api_key="test-key-123", model_name="gemini-2.5-flash")

    assert result.extraction_mode == "gemini"
    assert result.model_name == "gemini-2.5-flash"
    assert len(result.claims) == 1
    assert result.claims[0].total_billed_inr == Decimal("30000.00")
    assert result.claims[0].missing_codes == ["icd10", "cpt"]

    assert len(captured_calls) == 1
    contents = captured_calls[0]["contents"]
    mime_types = [
        getattr(getattr(part, "inline_data", None), "mime_type", None)
        for part in contents
        if hasattr(part, "inline_data") and part.inline_data is not None
    ]
    assert set(mime_types) == {"image/png", "application/pdf", "image/jpeg"}
