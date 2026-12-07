"""Unit tests for schemas, INR formatting, mock inputs, and mock insurer APIs."""

from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

from src.apis.mock_insurer_api import MockInsurerClient, app
from src.mock_data.generate_inputs import (
    FORBIDDEN_PRIYA_CODE_TOKENS,
    USER_QUERY_TRANSCRIPT,
    generate_all_inputs,
)
from src.schemas.models import MemberRole
from src.utils.formatting import format_inr, to_decimal


def test_format_inr_indian_grouping():
    assert format_inr(Decimal("450000")) == "₹4,50,000"
    assert format_inr(Decimal("30000")) == "₹30,000"
    assert format_inr(Decimal("10000000")) == "₹1,00,00,000"
    assert format_inr(Decimal("4250.50")) == "₹4,250.50"
    assert format_inr(Decimal("-9150")) == "-₹9,150"
    assert to_decimal("₹4,50,000") == Decimal("450000.00")


def test_generate_mock_inputs(tmp_path: Path):
    paths = generate_all_inputs(output_dir=tmp_path, overwrite=True)
    assert set(paths.keys()) == {
        "priya_pt_invoice",
        "aarav_mri_report",
        "surgeon_estimate",
        "user_query",
    }

    with Image.open(paths["priya_pt_invoice"]) as img:
        assert img.format == "PNG"
        assert img.size == (1240, 1754)

    with Image.open(paths["surgeon_estimate"]) as img:
        assert img.format == "JPEG"
        assert img.size == (1300, 1680)

    reader = PdfReader(str(paths["aarav_mri_report"]))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "kokilaben diagnostics" in text.lower()
    assert "Complete tear of the anterior cruciate ligament (ACL)" in text
    assert "Bucket-handle medial meniscus tear" in text
    for forbidden in ("S83.511A", "S83.241A"):
        assert forbidden not in text

    query_text = paths["user_query"].read_text(encoding="utf-8")
    assert query_text == USER_QUERY_TRANSCRIPT


def test_forbidden_code_guard():
    assert "ICD" in FORBIDDEN_PRIYA_CODE_TOKENS
    assert "CPT" in FORBIDDEN_PRIYA_CODE_TOKENS
    assert "97161" in FORBIDDEN_PRIYA_CODE_TOKENS


def test_mock_insurer_client_policies():
    client = MockInsurerClient()
    aarav_policies = client.get_member_policies("Aarav Sen")
    assert len(aarav_policies) == 2
    by_ins = {p.insurer_id: p for p in aarav_policies}
    assert by_ins["INS2"].member_role == MemberRole.PRIMARY
    assert by_ins["INS2"].policy_number == "POL-INS2-AARAV-4429"
    assert by_ins["INS1"].member_role == MemberRole.DEPENDENT

    priya_policies = client.get_member_policies("Priya Sen")
    assert len(priya_policies) == 2
    p_by_ins = {p.insurer_id: p for p in priya_policies}
    assert p_by_ins["INS1"].member_role == MemberRole.PRIMARY
    assert p_by_ins["INS1"].policy_number == "POL-INS1-PRIYA-8841"
    assert p_by_ins["INS2"].member_role == MemberRole.DEPENDENT


def test_clinical_code_lookup_and_medical_necessity():
    client = MockInsurerClient()
    pt_codes = client.lookup_clinical_codes(
        "Patient reports chronic lower back stiffness; PT evaluation + 5x therapeutic exercises done"
    )
    icd_set = {c.code for c in pt_codes["icd10_candidates"]}
    cpt_set = {c.code for c in pt_codes["cpt_candidates"]}
    assert "M54.50" in icd_set
    assert {"97161", "97110"}.issubset(cpt_set)

    verified = client.verify_medical_necessity(["M54.50"], ["97161", "97110"])
    assert verified.verified is True

    mismatch = client.verify_medical_necessity(["M54.50"], ["29888"])
    assert mismatch.verified is False


def test_preauth_and_fastapi_endpoints():
    client = MockInsurerClient()
    surgery_req = client.check_preauth_requirements("INS2", ["29888", "29881"], Decimal("450000"))
    assert surgery_req.required is True
    assert surgery_req.turnaround_sla_hours == 48
    assert any("MPPR" in flag for flag in surgery_req.denial_risk_flags)

    pt_req = client.check_preauth_requirements("INS1", ["97161", "97110"], Decimal("30000"))
    assert pt_req.required is False

    http_client = TestClient(app)
    assert http_client.get("/health").json() == {"status": "ok"}
    resp = http_client.get("/policies/Aarav%20Sen")
    assert resp.status_code == 200
    assert len(resp.json()) == 2

    resp_lookup = http_client.post(
        "/codes/lookup",
        json={"clinical_description": "Complete ACL tear and bucket-handle medial meniscus tear"},
    )
    assert resp_lookup.status_code == 200
    data = resp_lookup.json()
    assert any(c["code"] == "S83.511A" for c in data["icd10_candidates"])
    assert any(c["code"] == "S83.241A" for c in data["icd10_candidates"])
