"""COB Strategist & Financial Critic Reflection Loop Agents."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from src.agents.trace_utils import append_trace
from src.apis.mock_insurer_api import MockInsurerClient
from src.schemas.models import (
    AgentState,
    AuditFinding,
    ClaimCategory,
    ClaimCOBResult,
    ClaimItem,
    FamilyCOBSummary,
    MemberRole,
    Policy,
)
from src.tools.cob_calculator import (
    aggregate_family_cob,
    calculate_cob_waterfall,
    determine_cob_order,
)
from src.utils.formatting import format_inr

_ZERO = Decimal("0.00")


def cob_strategist_node(state: AgentState) -> dict[str, Any]:
    """Query insurer policies & pre-auth rules, then execute deterministic COB math."""
    trace = list(state.get("execution_trace") or [])
    claims = [ClaimItem.model_validate(c) for c in (state.get("claims") or [])]
    client = MockInsurerClient()
    iteration = int(state.get("cob_iterations") or 0)
    prior_feedback = state.get("audit_feedback") or []

    if prior_feedback:
        trace = append_trace(
            trace,
            node="cob_strategist",
            event_type="retry",
            summary=(
                f"COB Strategist remediation pass #{iteration + 1} addressing "
                f"{len(prior_feedback)} Financial Critic finding(s)."
            ),
            status="warning",
            details={"prior_feedback": prior_feedback},
        )

    policies_by_member: dict[str, list[dict[str, Any]]] = {}
    all_policies: list[Policy] = []
    preauth_by_claim: dict[str, list[dict[str, Any]]] = {}
    remaining_si_by_insurer: dict[str, Decimal] = {}
    cob_results: list[ClaimCOBResult] = []

    inject_fault = state.get("inject_cob_fault") if iteration == 0 else None

    for claim in claims:
        policies = client.get_member_policies(claim.patient_name)
        policies_by_member[claim.patient_name] = [p.model_dump(mode="json") for p in policies]
        all_policies.extend(policies)
        for p in policies:
            remaining_si_by_insurer.setdefault(p.insurer_id, p.sum_insured_inr)

        trace = append_trace(
            trace,
            node="cob_strategist",
            event_type="tool_call",
            summary=f"get_member_policies({claim.patient_name!r}) returned {len(policies)} policies.",
            status="ok",
            details={
                "tool": "get_member_policies",
                "member_name": claim.patient_name,
                "policies": [
                    {
                        "insurer_id": p.insurer_id,
                        "policy_number": p.policy_number,
                        "member_role": p.member_role.value,
                    }
                    for p in policies
                ],
            },
        )

        primary_pol, secondary_pol, rationale = determine_cob_order(claim.patient_name, policies)

        # Optional deterministic test hook on iteration 0 to verify Critic self-correction
        if inject_fault == "wrong_order" and "aarav" in claim.patient_name.lower():
            primary_pol, secondary_pol = secondary_pol, primary_pol
            rationale = "Injected fault: inverted Primary/Secondary order for Critic test"

        primary_preauth = client.check_preauth_requirements(
            primary_pol.insurer_id, claim.cpt_codes, claim.total_billed_inr
        )
        secondary_preauth = client.check_preauth_requirements(
            secondary_pol.insurer_id, claim.cpt_codes, claim.total_billed_inr
        )
        preauth_by_claim[claim.claim_id] = [
            primary_preauth.model_dump(mode="json"),
            secondary_preauth.model_dump(mode="json"),
        ]

        trace = append_trace(
            trace,
            node="cob_strategist",
            event_type="tool_call",
            summary=(
                f"check_preauth_requirements for {claim.claim_id}: "
                f"{primary_pol.insurer_id} required={primary_preauth.required}, "
                f"{secondary_pol.insurer_id} required={secondary_preauth.required}."
            ),
            status="ok",
            details={
                "tool": "check_preauth_requirements",
                "claim_id": claim.claim_id,
                "primary_required": primary_preauth.required,
                "secondary_required": secondary_preauth.required,
            },
        )

        cob_res = calculate_cob_waterfall(
            claim=claim,
            primary_policy=primary_pol,
            secondary_policy=secondary_pol,
            primary_remaining_si=remaining_si_by_insurer[primary_pol.insurer_id],
            secondary_remaining_si=remaining_si_by_insurer[secondary_pol.insurer_id],
            primary_preauth=primary_preauth,
            secondary_preauth=secondary_preauth,
            order_rationale=rationale,
        )

        if inject_fault == "math_drift" and "aarav" in claim.patient_name.lower():
            cob_res = cob_res.model_copy(
                update={"primary_paid_inr": cob_res.primary_paid_inr + Decimal("1000.00")}
            )

        remaining_si_by_insurer[primary_pol.insurer_id] -= cob_res.primary_paid_inr
        remaining_si_by_insurer[secondary_pol.insurer_id] -= cob_res.secondary_paid_inr

        trace = append_trace(
            trace,
            node="cob_strategist",
            event_type="tool_call",
            summary=(
                f"calculate_cob_waterfall({claim.claim_id}): Primary {cob_res.primary_insurer_id}="
                f"{format_inr(cob_res.primary_paid_inr)}, Secondary {cob_res.secondary_insurer_id}="
                f"{format_inr(cob_res.secondary_paid_inr)}, OOP={format_inr(cob_res.final_patient_oop_inr)}."
            ),
            status="ok",
            details={
                "tool": "calculate_cob_waterfall",
                "claim_id": claim.claim_id,
                "primary_paid": str(cob_res.primary_paid_inr),
                "secondary_paid": str(cob_res.secondary_paid_inr),
                "final_patient_oop": str(cob_res.final_patient_oop_inr),
            },
        )
        cob_results.append(cob_res)

    family_summary = aggregate_family_cob(cob_results, all_policies)
    next_iteration = iteration + 1

    return {
        "policies_by_member": policies_by_member,
        "preauth_requirements": preauth_by_claim,
        "cob_results": [r.model_dump(mode="json") for r in cob_results],
        "family_summary": family_summary.model_dump(mode="json"),
        "cob_iterations": next_iteration,
        "execution_trace": trace,
    }


def financial_critic_node(state: AgentState) -> dict[str, Any]:
    """Independently audit all COB math invariants, policy order, caps, and pre-auth rules."""
    trace = list(state.get("execution_trace") or [])
    claims = {c["claim_id"]: ClaimItem.model_validate(c) for c in (state.get("claims") or [])}
    cob_results = [ClaimCOBResult.model_validate(r) for r in (state.get("cob_results") or [])]
    family_summary = FamilyCOBSummary.model_validate(state["family_summary"])
    policies_by_member = state.get("policies_by_member") or {}

    findings: list[AuditFinding] = []
    cumulative_by_insurer: dict[str, Decimal] = {}
    insurer_si_limits: dict[str, Decimal] = {}

    for pol_list in policies_by_member.values():
        for raw_p in pol_list:
            p = Policy.model_validate(raw_p)
            insurer_si_limits[p.insurer_id] = p.sum_insured_inr

    for res in cob_results:
        member_policies = [
            Policy.model_validate(p) for p in policies_by_member.get(res.patient_name, [])
        ]
        by_ins = {p.insurer_id: p for p in member_policies}
        prim_pol = by_ins.get(res.primary_insurer_id)
        sec_pol = by_ins.get(res.secondary_insurer_id)

        # Invariant 1: Member/Subscriber COB order rule
        if prim_pol and prim_pol.member_role != MemberRole.PRIMARY:
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="COB_SUBSCRIBER_ORDER",
                    message=(
                        f"{res.patient_name}: {res.primary_insurer_id} was assigned Primary, "
                        f"but member role is {prim_pol.member_role.value}."
                    ),
                )
            )
        if sec_pol and sec_pol.member_role != MemberRole.DEPENDENT:
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="COB_SUBSCRIBER_ORDER",
                    message=(
                        f"{res.patient_name}: {res.secondary_insurer_id} was assigned Secondary, "
                        f"but member role is {sec_pol.member_role.value}."
                    ),
                )
            )

        # Invariant 2: Exact rupee conservation identity
        reconstructed = res.primary_paid_inr + res.secondary_paid_inr + res.final_patient_oop_inr
        if reconstructed != res.total_billed_inr:
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="EXACT_RUPEE_CONSERVATION",
                    message=(
                        f"Math mismatch on {res.claim_id}: Primary({res.primary_paid_inr}) + "
                        f"Secondary({res.secondary_paid_inr}) + OOP({res.final_patient_oop_inr}) "
                        f"= {reconstructed} != Billed({res.total_billed_inr})."
                    ),
                )
            )
        if res.total_billed_inr - res.primary_paid_inr != res.remaining_balance_inr:
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="REMAINING_BALANCE_MISMATCH",
                    message=f"Remaining balance mismatch on {res.claim_id}.",
                )
            )

        # Invariant 3: Anti-over-insurance & non-negativity
        if res.primary_paid_inr + res.secondary_paid_inr > res.total_billed_inr:
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="NO_OVER_INSURANCE",
                    message=f"Combined payouts exceed total billed on {res.claim_id}.",
                )
            )
        if any(
            val < _ZERO
            for val in (res.primary_paid_inr, res.secondary_paid_inr, res.final_patient_oop_inr)
        ):
            findings.append(
                AuditFinding(
                    scope=res.claim_id,
                    severity="error",
                    rule_id="NON_NEGATIVE_AMOUNTS",
                    message=f"Negative payout or OOP detected on {res.claim_id}.",
                )
            )

        # Invariant 4: Sub-limit & Sum Insured tracking
        if res.category == ClaimCategory.OPD_PT:
            if prim_pol and res.primary_paid_inr > prim_pol.pt_opd_sublimit_inr:
                findings.append(
                    AuditFinding(
                        scope=res.claim_id,
                        severity="error",
                        rule_id="OPD_SUBLIMIT_CAP",
                        message=f"Primary payout exceeds PT OPD sub-limit on {res.claim_id}.",
                    )
                )
            if sec_pol and res.secondary_paid_inr > sec_pol.pt_opd_sublimit_inr:
                findings.append(
                    AuditFinding(
                        scope=res.claim_id,
                        severity="error",
                        rule_id="OPD_SUBLIMIT_CAP",
                        message=f"Secondary payout exceeds PT OPD sub-limit on {res.claim_id}.",
                    )
                )

        cumulative_by_insurer[res.primary_insurer_id] = (
            cumulative_by_insurer.get(res.primary_insurer_id, _ZERO) + res.primary_paid_inr
        )
        cumulative_by_insurer[res.secondary_insurer_id] = (
            cumulative_by_insurer.get(res.secondary_insurer_id, _ZERO) + res.secondary_paid_inr
        )

        # Invariant 5: Pre-Auth compliance for surgical claims >= threshold
        claim_obj = claims.get(res.claim_id)
        if claim_obj and claim_obj.category == ClaimCategory.INPATIENT_SURGICAL:
            if not (res.primary_preauth_required and res.secondary_preauth_required):
                findings.append(
                    AuditFinding(
                        scope=res.claim_id,
                        severity="error",
                        rule_id="PREAUTH_MANDATE",
                        message=f"Surgical claim {res.claim_id} missing dual pre-authorization flag.",
                    )
                )
            if len(res.preauth_requirements) < 2 or any(
                not req.required_documents for req in res.preauth_requirements
            ):
                findings.append(
                    AuditFinding(
                        scope=res.claim_id,
                        severity="error",
                        rule_id="PREAUTH_CHECKLIST",
                        message=f"Surgical claim {res.claim_id} missing pre-auth document checklists.",
                    )
                )

    for ins_id, total_paid in cumulative_by_insurer.items():
        cap = insurer_si_limits.get(ins_id)
        if cap is not None and total_paid > cap:
            findings.append(
                AuditFinding(
                    scope=ins_id,
                    severity="error",
                    rule_id="SUM_INSURED_EXCEEDED",
                    message=f"Cumulative {ins_id} payout {total_paid} exceeds Sum Insured {cap}.",
                )
            )

    # Invariant 6: Family aggregate roll-up exact match
    if (
        family_summary.insurer1_total_paid_inr
        + family_summary.insurer2_total_paid_inr
        + family_summary.total_final_patient_oop_inr
        != family_summary.total_billed_inr
    ):
        findings.append(
            AuditFinding(
                scope="FAMILY_SUMMARY",
                severity="error",
                rule_id="FAMILY_AGGREGATE_CONSERVATION",
                message="Family aggregate payouts + OOP do not equal total billed.",
            )
        )

    passed = len(findings) == 0
    cob_iterations = int(state.get("cob_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)

    if passed:
        summary = (
            f"Financial Critic PASSED all 6 compliance & INR invariants on pass #{cob_iterations}: "
            f"Insurer2={format_inr(family_summary.insurer2_total_paid_inr)}, "
            f"Insurer1={format_inr(family_summary.insurer1_total_paid_inr)}, "
            f"OOP={format_inr(family_summary.total_final_patient_oop_inr)}, "
            f"Savings={format_inr(family_summary.total_cob_savings_inr)}."
        )
        status = "ok"
    elif cob_iterations >= max_iters:
        summary = f"Financial Critic hit max_iterations={max_iters} with {len(findings)} finding(s)."
        status = "warning"
    else:
        summary = (
            f"Financial Critic REJECTED pass #{cob_iterations} with {len(findings)} finding(s); "
            "routing back to cob_strategist for self-correction."
        )
        status = "fail"

    trace = append_trace(
        trace,
        node="financial_critic",
        event_type="critique",
        summary=summary,
        status=status,
        details={
            "cob_iterations": cob_iterations,
            "passed": passed,
            "findings": [f.model_dump(mode="json") for f in findings],
        },
    )

    return {
        "cob_passed": passed,
        "audit_feedback": [f.model_dump(mode="json") for f in findings],
        "execution_trace": trace,
    }


def route_after_financial_critic(state: AgentState) -> str:
    """Route back to cob_strategist if Critic rejected and retries remain."""
    passed = bool(state.get("cob_passed"))
    iterations = int(state.get("cob_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)
    if not passed and iterations < max_iters:
        return "cob_strategist"
    return "generate_outputs"
