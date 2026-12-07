"""Exhaustive tests for deterministic Decimal COB math, edge cases, and Critic loop."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.apis.mock_insurer_api import MockInsurerClient
from src.graph.workflow import export_mermaid_diagram, run_duco_workflow
from src.mock_data.generate_inputs import generate_all_inputs
from src.schemas.models import ClaimCategory, ClaimItem, LineItem, MemberRole, Policy
from src.tools.cob_calculator import (
    aggregate_family_cob,
    calculate_cob_waterfall,
    determine_birthday_rule_order,
    determine_cob_order,
)


def _make_aarav_claim(billed: Decimal = Decimal("450000.00")) -> ClaimItem:
    return ClaimItem(
        claim_id="CLM-AARAV-ACL-001",
        patient_name="Aarav Sen",
        provider_name="Apollo Spectra Orthopedics, Mumbai",
        category=ClaimCategory.INPATIENT_SURGICAL,
        clinical_description="ACL + Medial Meniscus surgery",
        line_items=[
            LineItem(description="ACL", cpt_code="29888", billed_inr=Decimal("350000.00")),
            LineItem(description="Meniscectomy", cpt_code="29881", billed_inr=Decimal("100000.00")),
        ],
        total_billed_inr=billed,
        icd10_codes=["S83.511A", "S83.241A"],
        cpt_codes=["29888", "29881"],
        medical_necessity_verified=True,
        mri_evidence_linked=True,
    )


def _make_priya_claim(billed: Decimal = Decimal("30000.00")) -> ClaimItem:
    return ClaimItem(
        claim_id="CLM-PRIYA-PT-002",
        patient_name="Priya Sen",
        provider_name="SpineCare Physiotherapy Clinic",
        category=ClaimCategory.OPD_PT,
        clinical_description="Chronic low back pain PT",
        total_billed_inr=billed,
        icd10_codes=["M54.50"],
        cpt_codes=["97161", "97110"],
        medical_necessity_verified=True,
        is_post_service=True,
    )


def test_exact_aarav_priya_and_family_cob_numbers():
    client = MockInsurerClient()
    a_pols = client.get_member_policies("Aarav Sen")
    p_pols = client.get_member_policies("Priya Sen")

    a_prim, a_sec, a_rat = determine_cob_order("Aarav Sen", a_pols)
    assert a_prim.insurer_id == "INS2"
    assert a_sec.insurer_id == "INS1"
    assert "Primary Policyholder" in a_rat

    p_prim, p_sec, _ = determine_cob_order("Priya Sen", p_pols)
    assert p_prim.insurer_id == "INS1"
    assert p_sec.insurer_id == "INS2"

    a_res = calculate_cob_waterfall(_make_aarav_claim(), a_prim, a_sec)
    assert a_res.primary_allowed_inr == Decimal("450000.00")
    assert a_res.primary_deductible_applied_inr == Decimal("25000.00")
    assert a_res.primary_coinsurance_inr == Decimal("85000.00")
    assert a_res.primary_paid_inr == Decimal("340000.00")
    assert a_res.remaining_balance_inr == Decimal("110000.00")
    assert a_res.secondary_deductible_credit_inr == Decimal("20000.00")
    assert a_res.secondary_deductible_applied_inr == Decimal("0.00")
    assert a_res.secondary_coinsurance_inr == Decimal("16500.00")
    assert a_res.secondary_paid_inr == Decimal("93500.00")
    assert a_res.final_patient_oop_inr == Decimal("16500.00")
    assert a_res.cob_savings_inr == Decimal("93500.00")
    assert a_res.cob_savings_pct == Decimal("85.00")
    assert a_res.mppr_advisory_applicable is True
    assert a_res.mppr_estimated_reduction_inr == Decimal("50000.00")

    p_res = calculate_cob_waterfall(_make_priya_claim(), p_prim, p_sec)
    assert p_res.primary_allowed_inr == Decimal("25000.00")
    assert p_res.primary_sublimit_excess_inr == Decimal("5000.00")
    assert p_res.primary_deductible_applied_inr == Decimal("20000.00")
    assert p_res.primary_coinsurance_inr == Decimal("750.00")
    assert p_res.primary_paid_inr == Decimal("4250.00")
    assert p_res.remaining_balance_inr == Decimal("25750.00")
    assert p_res.secondary_eligible_inr == Decimal("25750.00")
    assert p_res.secondary_deductible_credit_inr == Decimal("20000.00")
    assert p_res.secondary_deductible_applied_inr == Decimal("5000.00")
    assert p_res.secondary_coinsurance_inr == Decimal("4150.00")
    assert p_res.secondary_paid_inr == Decimal("16600.00")
    assert p_res.final_patient_oop_inr == Decimal("9150.00")
    assert p_res.cob_savings_inr == Decimal("16600.00")
    assert p_res.cob_savings_pct == Decimal("64.47")

    fam = aggregate_family_cob([a_res, p_res], a_pols + p_pols)
    assert fam.total_billed_inr == Decimal("480000.00")
    assert fam.insurer2_total_paid_inr == Decimal("356600.00")
    assert fam.insurer1_total_paid_inr == Decimal("97750.00")
    assert fam.total_insurance_paid_inr == Decimal("454350.00")
    assert fam.total_single_coverage_oop_inr == Decimal("135750.00")
    assert fam.total_final_patient_oop_inr == Decimal("25650.00")
    assert fam.total_cob_savings_inr == Decimal("110100.00")
    assert fam.total_cob_savings_pct == Decimal("81.10")
    assert fam.insurer2_remaining_si_inr == Decimal("143400.00")
    assert fam.insurer1_remaining_si_inr == Decimal("502250.00")
    assert (
        fam.insurer1_total_paid_inr
        + fam.insurer2_total_paid_inr
        + fam.total_final_patient_oop_inr
        == fam.total_billed_inr
    )


def test_deductible_rollover_and_sublimit_edge_cases():
    base_p = Policy(
        insurer_id="INS1",
        insurer_name="P1",
        plan_name="Plan 1",
        policy_number="P-1",
        member_name="Test",
        member_role=MemberRole.PRIMARY,
        primary_policyholder="Test",
        sum_insured_inr=Decimal("100000.00"),
        annual_deductible_inr=Decimal("0.00"),
        coinsurance_pct=Decimal("0.20"),
        annual_oop_max_inr=Decimal("30000.00"),
        pt_opd_sublimit_inr=Decimal("20000.00"),
        preauth_threshold_inr=Decimal("50000.00"),
    )
    base_s = base_p.model_copy(
        update={
            "insurer_id": "INS2",
            "policy_number": "P-2",
            "member_role": MemberRole.DEPENDENT,
            "annual_deductible_inr": Decimal("15000.00"),
            "pt_opd_sublimit_inr": Decimal("25000.00"),
        }
    )

    # Zero primary deductible -> full secondary deductible applies
    res_zero = calculate_cob_waterfall(_make_priya_claim(Decimal("50000.00")), base_p, base_s)
    assert res_zero.primary_deductible_applied_inr == Decimal("0.00")
    assert res_zero.secondary_deductible_credit_inr == Decimal("0.00")
    assert res_zero.secondary_deductible_applied_inr == Decimal("15000.00")
    assert res_zero.primary_paid_inr + res_zero.secondary_paid_inr + res_zero.final_patient_oop_inr == Decimal("50000.00")

    # OOP max & Sum Insured cap hit on huge bill
    huge_claim = _make_aarav_claim(Decimal("700000.00"))
    client = MockInsurerClient()
    a_pols = client.get_member_policies("Aarav Sen")
    a_prim, a_sec, _ = determine_cob_order("Aarav Sen", a_pols)
    res_huge = calculate_cob_waterfall(huge_claim, a_prim, a_sec)
    assert res_huge.primary_paid_inr == Decimal("500000.00")  # capped at INS2 SI
    assert res_huge.primary_paid_inr + res_huge.secondary_paid_inr + res_huge.final_patient_oop_inr == Decimal("700000.00")
    assert res_huge.primary_paid_inr + res_huge.secondary_paid_inr <= Decimal("700000.00")


@pytest.mark.parametrize(
    "billed",
    [
        Decimal("0.00"),
        Decimal("5000.00"),
        Decimal("19999.50"),
        Decimal("25000.00"),
        Decimal("30000.00"),
        Decimal("75000.00"),
        Decimal("250000.00"),
        Decimal("450000.00"),
        Decimal("600000.00"),
        Decimal("950000.00"),
    ],
)
def test_zero_over_insurance_invariant_parametrized(billed: Decimal):
    client = MockInsurerClient()
    a_pols = client.get_member_policies("Aarav Sen")
    p_pols = client.get_member_policies("Priya Sen")
    a_prim, a_sec, _ = determine_cob_order("Aarav Sen", a_pols)
    p_prim, p_sec, _ = determine_cob_order("Priya Sen", p_pols)

    for res in (
        calculate_cob_waterfall(_make_aarav_claim(billed), a_prim, a_sec),
        calculate_cob_waterfall(_make_priya_claim(billed), p_prim, p_sec),
    ):
        assert res.primary_paid_inr >= Decimal("0.00")
        assert res.secondary_paid_inr >= Decimal("0.00")
        assert res.final_patient_oop_inr >= Decimal("0.00")
        assert res.primary_paid_inr + res.secondary_paid_inr <= billed
        assert res.primary_paid_inr + res.secondary_paid_inr + res.final_patient_oop_inr == billed


def test_birthday_rule_helper():
    client = MockInsurerClient()
    pols = client.get_member_policies("Aarav Sen")
    p_a = pols[0].model_copy(update={"member_role": MemberRole.DEPENDENT, "primary_policyholder": "Parent A"})
    p_b = pols[1].model_copy(update={"member_role": MemberRole.DEPENDENT, "primary_policyholder": "Parent B"})

    # Parent B birthday earlier in calendar year (Feb 14 vs Aug 20)
    prim, sec, reason = determine_birthday_rule_order(
        p_a, date(1989, 8, 20), p_b, date(1990, 2, 14)
    )
    assert prim.primary_policyholder == "Parent B"
    assert sec.primary_policyholder == "Parent A"
    assert "Birthday Rule" in reason

    # Same month & day -> earlier effective date wins
    prim2, _, _ = determine_birthday_rule_order(
        p_a,
        date(1989, 5, 10),
        p_b,
        date(1992, 5, 10),
        effective_date_a=date(2024, 4, 1),
        effective_date_b=date(2022, 1, 1),
    )
    assert prim2.primary_policyholder == "Parent B"


@pytest.mark.parametrize("fault_type", ["wrong_order", "math_drift"])
def test_financial_critic_catches_fault_and_self_corrects(tmp_path: Path, fault_type: str):
    generate_all_inputs(output_dir=tmp_path, overwrite=True)
    final_state = run_duco_workflow(
        input_dir=tmp_path,
        output_dir=tmp_path / "out",
        use_mock_extraction=True,
        max_iterations=3,
        inject_cob_fault=fault_type,
        skip_audio=True,
    )

    assert final_state["cob_passed"] is True
    assert final_state["cob_iterations"] == 2
    assert final_state["audit_feedback"] == []

    summary = final_state["family_summary"]
    assert Decimal(str(summary["total_cob_savings_inr"])) == Decimal("110100.00")
    assert Decimal(str(summary["total_final_patient_oop_inr"])) == Decimal("25650.00")

    critic_events = [e for e in final_state["execution_trace"] if e["node"] == "financial_critic"]
    assert len(critic_events) == 2
    assert critic_events[0]["status"] == "fail"
    assert critic_events[1]["status"] == "ok"


def test_mermaid_graph_topology_export():
    mermaid = export_mermaid_diagram()
    for node_name in (
        "extract_documents",
        "coding_validator",
        "clinical_code_enrichment",
        "cob_strategist",
        "financial_critic",
        "generate_outputs",
        "compliance_reviewer",
        "finalize_artifacts",
    ):
        assert node_name in mermaid
