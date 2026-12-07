"""Deterministic Decimal Coordination of Benefits (COB) calculator tool."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from src.schemas.models import (
    ClaimCategory,
    ClaimCOBResult,
    ClaimItem,
    COBWaterfallStep,
    FamilyCOBSummary,
    MemberRole,
    Policy,
    PreAuthRequirement,
)
from src.utils.formatting import format_inr, to_decimal

_ZERO = Decimal("0.00")
_TWO = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_TWO, rounding=ROUND_HALF_UP)


def determine_birthday_rule_order(
    policy_a: Policy,
    dob_a: date,
    policy_b: Policy,
    dob_b: date,
    effective_date_a: Optional[date] = None,
    effective_date_b: Optional[date] = None,
) -> tuple[Policy, Policy, str]:
    """Determine Primary vs Secondary order for dependent children via Birthday Rule."""
    key_a = (dob_a.month, dob_a.day)
    key_b = (dob_b.month, dob_b.day)

    if key_a < key_b:
        return (
            policy_a,
            policy_b,
            f"Birthday Rule: subscriber {policy_a.primary_policyholder} ({dob_a:%b %d}) "
            f"precedes {policy_b.primary_policyholder} ({dob_b:%b %d}) in the calendar year.",
        )
    if key_b < key_a:
        return (
            policy_b,
            policy_a,
            f"Birthday Rule: subscriber {policy_b.primary_policyholder} ({dob_b:%b %d}) "
            f"precedes {policy_a.primary_policyholder} ({dob_a:%b %d}) in the calendar year.",
        )

    if effective_date_a and effective_date_b and effective_date_b < effective_date_a:
        return (
            policy_b,
            policy_a,
            "Birthday Rule tie-breaker (identical birth month/day): earlier effective policy "
            f"({policy_b.plan_name}, effective {effective_date_b}) pays Primary.",
        )

    return (
        policy_a,
        policy_b,
        "Birthday Rule tie-breaker (identical birth month/day): earlier/first effective policy "
        f"({policy_a.plan_name}) pays Primary.",
    )


def determine_cob_order(
    member_name: str,
    policies: list[Policy],
    subscriber_dobs: Optional[dict[str, date]] = None,
    effective_dates: Optional[dict[str, date]] = None,
) -> tuple[Policy, Policy, str]:
    """Apply NAIC / Corporate Health Member-Subscriber COB Order of Benefit Determination."""
    if len(policies) < 2:
        raise ValueError(
            f"Dual coverage COB requires at least 2 policies for {member_name!r}, got {len(policies)}"
        )

    primary_policies = [p for p in policies if p.member_role == MemberRole.PRIMARY]
    dependent_policies = [p for p in policies if p.member_role == MemberRole.DEPENDENT]

    if len(primary_policies) == 1 and dependent_policies:
        primary = primary_policies[0]
        secondary = dependent_policies[0]
        rationale = (
            f"Member/Subscriber Rule: {member_name} is the Primary Policyholder on "
            f"{primary.plan_name} ({primary.policy_number}) and a Dependent on "
            f"{secondary.plan_name} ({secondary.policy_number}); therefore "
            f"{primary.insurer_id} pays Primary and {secondary.insurer_id} pays Secondary."
        )
        return primary, secondary, rationale

    if len(dependent_policies) >= 2 and subscriber_dobs:
        p_a, p_b = dependent_policies[0], dependent_policies[1]
        dob_a = subscriber_dobs.get(p_a.primary_policyholder)
        dob_b = subscriber_dobs.get(p_b.primary_policyholder)
        if dob_a and dob_b:
            eff_a = effective_dates.get(p_a.insurer_id) if effective_dates else None
            eff_b = effective_dates.get(p_b.insurer_id) if effective_dates else None
            return determine_birthday_rule_order(p_a, dob_a, p_b, dob_b, eff_a, eff_b)

    # Deterministic fallback when both roles are primary (longest active / first listed)
    p_a, p_b = policies[0], policies[1]
    return (
        p_a,
        p_b,
        f"Fallback COB order applied for {member_name}: {p_a.plan_name} Primary, {p_b.plan_name} Secondary.",
    )


def calculate_cob_waterfall(
    claim: ClaimItem,
    primary_policy: Policy,
    secondary_policy: Policy,
    primary_remaining_si: Optional[Decimal] = None,
    secondary_remaining_si: Optional[Decimal] = None,
    primary_preauth: Optional[PreAuthRequirement] = None,
    secondary_preauth: Optional[PreAuthRequirement] = None,
    order_rationale: str = "",
) -> ClaimCOBResult:
    """Execute deterministic Decimal COB calculation with deductible rollover and caps."""
    total_billed = _q(claim.total_billed_inr)
    p_rem_si = _q(
        primary_policy.sum_insured_inr
        if primary_remaining_si is None
        else to_decimal(primary_remaining_si)
    )
    s_rem_si = _q(
        secondary_policy.sum_insured_inr
        if secondary_remaining_si is None
        else to_decimal(secondary_remaining_si)
    )

    steps: list[COBWaterfallStep] = []
    optimization_notes: list[str] = []

    # --- PRIMARY PAYER CALCULATION ---
    if claim.category == ClaimCategory.OPD_PT:
        primary_allowed = min(total_billed, _q(primary_policy.pt_opd_sublimit_inr))
    else:
        primary_allowed = total_billed
    primary_sublimit_excess = _q(total_billed - primary_allowed)

    steps.append(
        COBWaterfallStep(
            stage="Primary Allowed Amount",
            description=(
                f"{primary_policy.plan_name}: billed {format_inr(total_billed)}"
                + (
                    f", capped by OPD PT sub-limit {format_inr(primary_policy.pt_opd_sublimit_inr)}"
                    if primary_sublimit_excess > _ZERO
                    else ""
                )
            ),
            amount_inr=primary_allowed,
            formula_note="min(Total_Billed, Primary_Sublimit)" if claim.category == ClaimCategory.OPD_PT else "Total_Billed",
        )
    )

    if primary_sublimit_excess > _ZERO:
        optimization_notes.append(
            f"OPD Sub-Limit Spillover: {format_inr(primary_sublimit_excess)} exceeds "
            f"{primary_policy.plan_name}'s {format_inr(primary_policy.pt_opd_sublimit_inr)} "
            f"PT cap and rolls into Secondary COB evaluation under {secondary_policy.plan_name}."
        )

    primary_ded_applied = min(primary_allowed, _q(primary_policy.annual_deductible_inr))
    p_after_ded = _q(primary_allowed - primary_ded_applied)
    p_coins_raw = _q(p_after_ded * primary_policy.coinsurance_pct)

    if primary_ded_applied + p_coins_raw > primary_policy.annual_oop_max_inr:
        primary_coins = max(_ZERO, _q(primary_policy.annual_oop_max_inr - primary_ded_applied))
    else:
        primary_coins = p_coins_raw

    p_paid_before_si = max(_ZERO, _q(p_after_ded - primary_coins))
    primary_paid = min(p_rem_si, p_paid_before_si)
    remaining_balance = _q(total_billed - primary_paid)

    steps.extend(
        [
            COBWaterfallStep(
                stage="Primary Deductible",
                description=f"{primary_policy.insurer_id} annual deductible applied",
                amount_inr=primary_ded_applied,
                formula_note=f"min({format_inr(primary_allowed)}, {format_inr(primary_policy.annual_deductible_inr)})",
            ),
            COBWaterfallStep(
                stage="Primary Coinsurance",
                description=f"{int(primary_policy.coinsurance_pct * 100)}% member cost-share on {format_inr(p_after_ded)}",
                amount_inr=primary_coins,
                formula_note=f"{format_inr(p_after_ded)} * {primary_policy.coinsurance_pct}",
            ),
            COBWaterfallStep(
                stage="Primary Insurer Payout",
                description=f"Paid by {primary_policy.insurer_name}",
                amount_inr=primary_paid,
                formula_note=f"min(Rem_SI {format_inr(p_rem_si)}, {format_inr(p_after_ded)} - {format_inr(primary_coins)})",
            ),
            COBWaterfallStep(
                stage="Remaining Balance After Primary",
                description="Single-coverage OOP / residual transferred to Secondary COB",
                amount_inr=remaining_balance,
                formula_note=f"{format_inr(total_billed)} - {format_inr(primary_paid)}",
            ),
        ]
    )

    # --- SECONDARY PAYER CALCULATION (WITH DEDUCTIBLE ROLLOVER CREDIT) ---
    if claim.category == ClaimCategory.OPD_PT:
        secondary_eligible = min(remaining_balance, _q(secondary_policy.pt_opd_sublimit_inr))
    else:
        secondary_eligible = remaining_balance

    secondary_ded_credit = min(_q(secondary_policy.annual_deductible_inr), primary_ded_applied)
    secondary_ded_remaining = max(
        _ZERO, _q(secondary_policy.annual_deductible_inr - secondary_ded_credit)
    )
    secondary_ded_applied = min(secondary_eligible, secondary_ded_remaining)
    s_after_ded = _q(secondary_eligible - secondary_ded_applied)
    s_coins_raw = _q(s_after_ded * secondary_policy.coinsurance_pct)

    if secondary_ded_applied + s_coins_raw > secondary_policy.annual_oop_max_inr:
        secondary_coins = max(_ZERO, _q(secondary_policy.annual_oop_max_inr - secondary_ded_applied))
    else:
        secondary_coins = s_coins_raw

    s_paid_raw = max(_ZERO, _q(s_after_ded - secondary_coins))
    secondary_paid = min(remaining_balance, s_rem_si, secondary_eligible, s_paid_raw)
    final_patient_oop = _q(total_billed - primary_paid - secondary_paid)

    single_coverage_oop = remaining_balance
    cob_savings = _q(single_coverage_oop - final_patient_oop)
    cob_savings_pct = (
        _q((cob_savings / single_coverage_oop) * Decimal("100"))
        if single_coverage_oop > _ZERO
        else _ZERO
    )

    steps.extend(
        [
            COBWaterfallStep(
                stage="Secondary Eligible & Deductible Credit",
                description=(
                    f"{secondary_policy.insurer_id} credits {format_inr(secondary_ded_credit)} "
                    f"deductible already satisfied on Primary; remaining secondary deductible applied: "
                    f"{format_inr(secondary_ded_applied)}"
                ),
                amount_inr=secondary_ded_applied,
                formula_note=(
                    f"max(0, {format_inr(secondary_policy.annual_deductible_inr)} - "
                    f"credit {format_inr(secondary_ded_credit)})"
                ),
            ),
            COBWaterfallStep(
                stage="Secondary Coinsurance",
                description=f"{int(secondary_policy.coinsurance_pct * 100)}% secondary share on {format_inr(s_after_ded)}",
                amount_inr=secondary_coins,
                formula_note=f"{format_inr(s_after_ded)} * {secondary_policy.coinsurance_pct}",
            ),
            COBWaterfallStep(
                stage="Secondary Insurer Payout",
                description=f"Paid by {secondary_policy.insurer_name}",
                amount_inr=secondary_paid,
                formula_note=f"min(Remaining {format_inr(remaining_balance)}, Eligible - Ded - Coins)",
            ),
            COBWaterfallStep(
                stage="Final Patient Out-of-Pocket",
                description=f"Net responsibility for {claim.patient_name}",
                amount_inr=final_patient_oop,
                formula_note=f"{format_inr(total_billed)} - {format_inr(primary_paid)} - {format_inr(secondary_paid)}",
            ),
        ]
    )

    # --- CLINICAL & BILLING OPTIMIZATIONS ---
    norm_cpts = {c.upper().replace("CPT", "").strip() for c in claim.cpt_codes}
    mppr_applicable = "29888" in norm_cpts and "29881" in norm_cpts
    mppr_reduction = _ZERO
    if mppr_applicable:
        meniscus_item = next(
            (li for li in claim.line_items if (li.cpt_code or "").strip() == "29881"),
            None,
        )
        base_29881 = _q(meniscus_item.billed_inr) if meniscus_item else Decimal("100000.00")
        mppr_reduction = _q(base_29881 * Decimal("0.50"))
        optimization_notes.append(
            f"MPPR Awareness (CPT 29888 + 29881): Multiple Procedure Payment Reduction may "
            f"discount the secondary arthroscopic procedure (CPT 29881) by up to 50% "
            f"({format_inr(mppr_reduction)} potential hospital package negotiation savings)."
        )

    preauth_reqs = [r for r in (primary_preauth, secondary_preauth) if r is not None]
    primary_preauth_req = (
        primary_preauth.required
        if primary_preauth is not None
        else (claim.category == ClaimCategory.INPATIENT_SURGICAL or total_billed >= primary_policy.preauth_threshold_inr)
    )
    secondary_preauth_req = (
        secondary_preauth.required
        if secondary_preauth is not None
        else (claim.category == ClaimCategory.INPATIENT_SURGICAL or total_billed >= secondary_policy.preauth_threshold_inr)
    )

    if primary_preauth_req or secondary_preauth_req:
        optimization_notes.append(
            "Mandatory Dual Pre-Authorization: File Primary Pre-Auth with "
            f"{primary_policy.insurer_id} and concurrent COB Pre-Auth intimation with "
            f"{secondary_policy.insurer_id} at least 72h pre-admission."
        )

    return ClaimCOBResult(
        claim_id=claim.claim_id,
        patient_name=claim.patient_name,
        category=claim.category,
        total_billed_inr=total_billed,
        primary_insurer_id=primary_policy.insurer_id,
        primary_insurer_name=primary_policy.insurer_name,
        primary_plan_name=primary_policy.plan_name,
        primary_policy_number=primary_policy.policy_number,
        secondary_insurer_id=secondary_policy.insurer_id,
        secondary_insurer_name=secondary_policy.insurer_name,
        secondary_plan_name=secondary_policy.plan_name,
        secondary_policy_number=secondary_policy.policy_number,
        order_rationale=order_rationale
        or f"{primary_policy.plan_name} Primary -> {secondary_policy.plan_name} Secondary",
        primary_allowed_inr=primary_allowed,
        primary_sublimit_excess_inr=primary_sublimit_excess,
        primary_deductible_applied_inr=primary_ded_applied,
        primary_coinsurance_inr=primary_coins,
        primary_paid_inr=primary_paid,
        remaining_balance_inr=remaining_balance,
        secondary_eligible_inr=secondary_eligible,
        secondary_deductible_credit_inr=secondary_ded_credit,
        secondary_deductible_applied_inr=secondary_ded_applied,
        secondary_coinsurance_inr=secondary_coins,
        secondary_paid_inr=secondary_paid,
        final_patient_oop_inr=final_patient_oop,
        single_coverage_oop_inr=single_coverage_oop,
        cob_savings_inr=cob_savings,
        cob_savings_pct=cob_savings_pct,
        primary_preauth_required=primary_preauth_req,
        secondary_preauth_required=secondary_preauth_req,
        preauth_requirements=preauth_reqs,
        mppr_advisory_applicable=mppr_applicable,
        mppr_estimated_reduction_inr=mppr_reduction,
        optimization_notes=optimization_notes,
        steps=steps,
    )


def aggregate_family_cob(
    claim_results: list[ClaimCOBResult],
    policies: list[Policy],
) -> FamilyCOBSummary:
    """Aggregate exact family-level totals and post-claim remaining Sum Insured."""
    total_billed = sum((r.total_billed_inr for r in claim_results), _ZERO)
    ins1_paid = _ZERO
    ins2_paid = _ZERO

    for r in claim_results:
        if r.primary_insurer_id == "INS1":
            ins1_paid += r.primary_paid_inr
        elif r.primary_insurer_id == "INS2":
            ins2_paid += r.primary_paid_inr
        if r.secondary_insurer_id == "INS1":
            ins1_paid += r.secondary_paid_inr
        elif r.secondary_insurer_id == "INS2":
            ins2_paid += r.secondary_paid_inr

    ins1_paid = _q(ins1_paid)
    ins2_paid = _q(ins2_paid)
    total_ins_paid = _q(ins1_paid + ins2_paid)
    total_single_oop = _q(sum((r.single_coverage_oop_inr for r in claim_results), _ZERO))
    total_final_oop = _q(sum((r.final_patient_oop_inr for r in claim_results), _ZERO))
    total_savings = _q(total_single_oop - total_final_oop)
    total_savings_pct = (
        _q((total_savings / total_single_oop) * Decimal("100"))
        if total_single_oop > _ZERO
        else _ZERO
    )

    ins1_si = next((p.sum_insured_inr for p in policies if p.insurer_id == "INS1"), Decimal("600000.00"))
    ins2_si = next((p.sum_insured_inr for p in policies if p.insurer_id == "INS2"), Decimal("500000.00"))

    return FamilyCOBSummary(
        total_billed_inr=_q(total_billed),
        insurer1_total_paid_inr=ins1_paid,
        insurer2_total_paid_inr=ins2_paid,
        total_insurance_paid_inr=total_ins_paid,
        total_single_coverage_oop_inr=total_single_oop,
        total_final_patient_oop_inr=total_final_oop,
        total_cob_savings_inr=total_savings,
        total_cob_savings_pct=total_savings_pct,
        insurer1_remaining_si_inr=_q(ins1_si - ins1_paid),
        insurer2_remaining_si_inr=_q(ins2_si - ins2_paid),
        claim_count=len(claim_results),
    )
