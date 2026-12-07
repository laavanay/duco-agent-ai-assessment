"""Clinical Pre-Authorization and COB Reimbursement Letter Generator (Markdown + ReportLab PDF)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.schemas.models import (
    ClaimCOBResult,
    ClaimItem,
    COBOrderRole,
    FamilyCOBSummary,
    LetterDraft,
    Policy,
)
from src.utils.fonts import register_reportlab_fonts
from src.utils.formatting import format_inr

LETTER_DATE = "07 December 2026"


def _find_policy(policies: list[Policy], insurer_id: str) -> Policy:
    return next(p for p in policies if p.insurer_id == insurer_id)


def _format_code_table_rows(claim: ClaimItem) -> list[str]:
    desc_map = {
        "S83.511A": ("ICD-10", "Complete tear of anterior cruciate ligament (ACL), right knee, initial encounter"),
        "S83.241A": ("ICD-10", "Bucket-handle / other tear of medial meniscus, right knee, initial encounter"),
        "M54.50": ("ICD-10", "Low back pain, unspecified (chronic lumbar stiffness)"),
        "29888": ("CPT", "Arthroscopically aided ACL reconstruction (₹3,50,000)"),
        "29881": ("CPT", "Arthroscopy, knee, surgical; with medial meniscectomy (₹1,00,000)"),
        "97161": ("CPT", "Physical therapy evaluation: low complexity (initial visit)"),
        "97110": ("CPT", "Therapeutic procedure, 1+ areas, each 15 min; therapeutic exercises"),
    }
    rows = [
        "| Code Type | Code | Clinical Description | Source / Attribution |",
        "| --- | --- | --- | --- |",
    ]
    for code in claim.icd10_codes:
        ctype, desc = desc_map.get(code, ("ICD-10", "Clinically validated diagnosis"))
        src = "Inferred via Clinical Coding Crosswalk" if code in claim.inferred_icd10_codes else "Documented"
        rows.append(f"| {ctype} | **{code}** | {desc} | {src} |")
    for code in claim.cpt_codes:
        ctype, desc = desc_map.get(code, ("CPT", "Clinically validated procedure"))
        src = "Inferred via Clinical Coding Crosswalk" if code in claim.inferred_cpt_codes else "Printed on Estimate"
        rows.append(f"| {ctype} | **{code}** | {desc} | {src} |")
    return rows


def draft_all_letters(
    claims: list[ClaimItem],
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
    policies_by_member: dict[str, list[Policy]],
    feedback: Optional[list[str]] = None,
    inject_fault: Optional[str] = None,
) -> list[LetterDraft]:
    """Generate the 3 formal Markdown letter drafts required for dual-coverage COB."""
    aarav_claim = next(c for c in claims if "aarav" in c.patient_name.lower())
    priya_claim = next(c for c in claims if "priya" in c.patient_name.lower())

    aarav_cob = next(r for r in cob_results if r.claim_id == aarav_claim.claim_id)
    priya_cob = next(r for r in cob_results if r.claim_id == priya_claim.claim_id)

    aarav_pols = policies_by_member[aarav_claim.patient_name]
    priya_pols = policies_by_member[priya_claim.patient_name]

    ins2_aarav = _find_policy(aarav_pols, "INS2")
    ins1_aarav = _find_policy(aarav_pols, "INS1")
    ins1_priya = _find_policy(priya_pols, "INS1")
    ins2_priya = _find_policy(priya_pols, "INS2")

    aarav_codes_md = "\n".join(_format_code_table_rows(aarav_claim))
    priya_codes_md = "\n".join(_format_code_table_rows(priya_claim))

    # Optional test-injection fault on iteration 0 to verify Compliance Reviewer loop
    if inject_fault == "missing_mri_citation":
        aarav_mri_narrative = (
            "Patient Aarav Sen is scheduled for arthroscopic right knee surgery at Apollo Spectra "
            "Orthopedics, Mumbai. Supporting documentation will be attached."
        )
    else:
        aarav_mri_narrative = (
            "On 02 Dec 2026, a 3.0 Tesla MRI of the right knee at Kokilaben Diagnostics, Mumbai "
            "(Report ID: KD-MRI-2026-90412, Dr. Meera Kulkarni, MD) confirmed: "
            "(1) a **complete tear of the anterior cruciate ligament (ACL)** with full-thickness "
            "mid-substance disruption and anterior tibial translation, and "
            "(2) a displaced **bucket-handle medial meniscus tear** extending into the intercondylar "
            "notch causing mechanical knee locking. Conservative management is inadequate for a "
            "displaced bucket-handle meniscal flap with complete ACL rupture; prompt arthroscopic "
            "ACL reconstruction (CPT 29888) and medial meniscectomy (CPT 29881) at Apollo Spectra "
            "Orthopedics, Mumbai (Dr. Vikram Deshmukh, MS Ortho) is medically necessary.\n\n"
            "**Billing Optimization & MPPR Note:** CPT 29888 and CPT 29881 are performed via the same "
            "arthroscopic surgical session. Multiple Procedure Payment Reduction (MPPR) guidelines "
            "apply a 50% secondary procedure fee awareness note on CPT 29881 "
            f"(potential {format_inr(aarav_cob.mppr_estimated_reduction_inr)} hospital package reduction)."
        )

    # Letter 1: Primary Pre-Auth to Insurer2 (Plan B) for Aarav
    letter1_md = f"""# INPATIENT SURGICAL PRE-AUTHORIZATION REQUEST (PRIMARY PAYER)

**Date:** {LETTER_DATE}  
**Reference ID:** DUCO-PA-INS2-2026-001  
**To:**  
{ins2_aarav.claims_address}  
Email: `{ins2_aarav.claims_email}`

## 1. Policyholder & Coordination of Benefits (COB) Declaration

| Field | Details |
| --- | --- |
| **Patient Name** | Aarav Sen (34/M) |
| **Primary Insurer (Paying First)** | **{ins2_aarav.insurer_name} — {ins2_aarav.plan_name}** |
| **Primary Policy Number** | **{ins2_aarav.policy_number}** (Member Role: Primary Policyholder) |
| **Secondary COB Insurer** | {ins1_aarav.insurer_name} ({ins1_aarav.policy_number}, Dependent) |
| **COB Rule Applied** | Member / Subscriber Rule — Policyholder plan pays Primary |
| **Hospital / Treating Surgeon** | Apollo Spectra Orthopedics, Mumbai — Dr. Vikram Deshmukh, MS (Ortho) |

## 2. Diagnosis (ICD-10) & Planned Surgical Procedures (CPT)

{aarav_codes_md}

## 3. Clinical Medical Necessity Narrative

{aarav_mri_narrative}

## 4. Itemized Surgical Estimate & Primary COB Waterfall

| Component | Amount (INR) | Calculation / Policy Rule |
| --- | --- | --- |
| CPT 29888 — Arthroscopic ACL Reconstruction | {format_inr(350000)} | Apollo Spectra Estimate #AS-MUM-2026-7821 |
| CPT 29881 — Arthroscopic Medial Meniscectomy | {format_inr(100000)} | Displaced bucket-handle tear resection |
| **Total Estimated Surgical Package** | **{format_inr(aarav_cob.total_billed_inr)}** | Within Plan B Sum Insured ({format_inr(ins2_aarav.sum_insured_inr)}) |
| Less: Plan B Annual Deductible | {format_inr(aarav_cob.primary_deductible_applied_inr)} | Applied to Primary policy |
| Less: Plan B Member Coinsurance (20%) | {format_inr(aarav_cob.primary_coinsurance_inr)} | 20% of {format_inr(aarav_cob.primary_allowed_inr - aarav_cob.primary_deductible_applied_inr)} |
| **Requested Primary Pre-Auth Approval (Insurer2)** | **{format_inr(aarav_cob.primary_paid_inr)}** | 80% net of deductible |
| Residual Transferred to Secondary COB (Insurer1) | {format_inr(aarav_cob.remaining_balance_inr)} | Coordinated via Plan A Secondary Pre-Auth |
| Expected Final Patient Out-of-Pocket (Post-COB) | {format_inr(aarav_cob.final_patient_oop_inr)} | After Plan A pays {format_inr(aarav_cob.secondary_paid_inr)} |

## 5. Mandatory Pre-Authorization Attachments Checklist

- [ ] Signed Surgical Cost Estimate (#AS-MUM-2026-7821) — Apollo Spectra Orthopedics, Mumbai
- [ ] 3.0T MRI Right Knee Radiology Report (#KD-MRI-2026-90412) — Kokilaben Diagnostics
- [ ] Dual-Coverage COB Declaration & Plan A Secondary Policy Card ({ins1_aarav.policy_number})
- [ ] Patient Photo KYC & Cashless Pre-Auth Form (Submit >= 72 hours pre-admission; SLA: 48 hrs)

## 6. Attestation & Signatures

**Treating Orthopedic Surgeon:** _________________________  Dr. Vikram Deshmukh, MS (Ortho)  
**Primary Policyholder:** _________________________  Aarav Sen (Date: {LETTER_DATE})
"""

    # Letter 2: Secondary COB Pre-Auth Intimation to Insurer1 (Plan A) for Aarav
    letter2_md = f"""# SECONDARY COB PRE-AUTHORIZATION & COORDINATION INTIMATION

**Date:** {LETTER_DATE}  
**Reference ID:** DUCO-COB-INS1-2026-002  
**To:**  
{ins1_aarav.claims_address}  
Email: `{ins1_aarav.claims_email}`

## 1. Policyholder & Dual-Coverage COB Declaration

| Field | Details |
| --- | --- |
| **Patient Name** | Aarav Sen (34/M) |
| **Secondary Insurer (Paying Second)** | **{ins1_aarav.insurer_name} — {ins1_aarav.plan_name}** |
| **Secondary Policy Number** | **{ins1_aarav.policy_number}** (Member Role: Dependent; Primary Holder: Priya Sen) |
| **Primary Insurer (Paying First)** | **{ins2_aarav.insurer_name} ({ins2_aarav.policy_number})** |
| **COB Determination Rule** | Member / Subscriber Rule — Plan B pays Primary; Plan A coordinates Secondary |
| **Hospital / Treating Surgeon** | Apollo Spectra Orthopedics, Mumbai — Dr. Vikram Deshmukh, MS (Ortho) |

## 2. Diagnosis (ICD-10) & Planned Surgical Procedures (CPT)

{aarav_codes_md}

## 3. Clinical Medical Necessity & Coordination Rationale

{aarav_mri_narrative}

Per Traditional COB with Deductible Credit Rollover, **{ins2_aarav.insurer_name}** ({ins2_aarav.policy_number}) is processing Primary cashless pre-authorization for **{format_inr(aarav_cob.primary_paid_inr)}** on the **{format_inr(aarav_cob.total_billed_inr)}** surgical estimate. Concurrent Secondary COB intimation is filed with **{ins1_aarav.insurer_name}** to prevent post-operative claim denial and authorize coordination on the remaining **{format_inr(aarav_cob.remaining_balance_inr)}** balance.

## 4. Secondary COB Liability & Deductible Credit Breakdown

| Component | Amount (INR) | COB Rule Applied |
| --- | --- | --- |
| Total Estimated Surgical Package | {format_inr(aarav_cob.total_billed_inr)} | Apollo Spectra Orthopedics |
| Less: Primary Payout (Insurer2 — Plan B) | {format_inr(aarav_cob.primary_paid_inr)} | Primary obligation |
| **Remaining Eligible Balance for Secondary COB** | **{format_inr(aarav_cob.secondary_eligible_inr)}** | Capped at remaining balance |
| Plan A Annual Deductible ({format_inr(ins1_aarav.annual_deductible_inr)}) | {format_inr(aarav_cob.secondary_deductible_applied_inr)} | **Full {format_inr(aarav_cob.secondary_deductible_credit_inr)} credit rolled over** from Primary deductible |
| Plan A Secondary Coinsurance (15%) | {format_inr(aarav_cob.secondary_coinsurance_inr)} | 15% of {format_inr(aarav_cob.remaining_balance_inr)} |
| **Requested Secondary COB Payout (Insurer1)** | **{format_inr(aarav_cob.secondary_paid_inr)}** | 85% of residual eligible balance |
| **Final Patient Out-of-Pocket** | **{format_inr(aarav_cob.final_patient_oop_inr)}** | Total COB savings: {format_inr(aarav_cob.cob_savings_inr)} ({aarav_cob.cob_savings_pct}%) |

## 5. Required Secondary Pre-Auth & COB Attachments Checklist

- [ ] Copy of Primary Pre-Auth Submission / Approval from Insurer2 ({ins2_aarav.policy_number})
- [ ] Signed Surgical Cost Estimate (#AS-MUM-2026-7821) & 3.0T MRI Knee Report (#KD-MRI-2026-90412)
- [ ] Signed Coordination of Benefits (COB) Non-Duplication Declaration
- [ ] Primary Policyholder (Priya Sen) & Dependent (Aarav Sen) KYC & ID Cards (SLA: 72 hrs)

## 6. Attestation & Signatures

**Primary Policyholder (Plan A):** _________________________  Priya Sen  
**Patient / Dependent:** _________________________  Aarav Sen (Date: {LETTER_DATE})
"""

    # Letter 3: Priya's PT Dual Coverage COB Reimbursement Packet (Insurer1 -> Insurer2)
    letter3_md = f"""# DUAL COVERAGE REIMBURSEMENT & COB CLAIM COVER LETTER (OPD PHYSIOTHERAPY)

**Date:** {LETTER_DATE}  
**Reference ID:** DUCO-REIMB-PRIYA-2026-003  
**Primary Submission To:** {ins1_priya.claims_address} (`{ins1_priya.claims_email}`)  
**Secondary COB Forward To:** {ins2_priya.claims_address} (`{ins2_priya.claims_email}`)

## 1. Policyholder & Order of Benefit Determination (COB Flip)

| Field | Details |
| --- | --- |
| **Patient Name** | Priya Sen (32/F) |
| **Primary Insurer (Paying First)** | **{ins1_priya.insurer_name} — {ins1_priya.plan_name}** |
| **Primary Policy Number** | **{ins1_priya.policy_number}** (Member Role: Primary Policyholder) |
| **Secondary COB Insurer (Paying Second)** | **{ins2_priya.insurer_name} — {ins2_priya.plan_name}** |
| **Secondary Policy Number** | **{ins2_priya.policy_number}** (Member Role: Dependent; Primary Holder: Aarav Sen) |
| **Provider / Invoice** | SpineCare Physiotherapy Clinic, Bandra West, Mumbai — Invoice `#SC-2026-1142` (28 Nov 2026) |

## 2. Clinical Coding Crosswalk (Inferred from Uncoded Handwritten Clinic Notes)

> **Transparency Disclosure:** The original scanned invoice from SpineCare Physiotherapy Clinic contained itemized dates and handwritten clinical notes (*"Patient reports chronic lower back stiffness; PT evaluation + 5x therapeutic exercises done. Pending insurance submission."*) without printed billing codes. The following standard ICD-10 and CPT codes were verified via clinical coding medical necessity validation:

{priya_codes_md}

## 3. Medical Necessity & Post-Service COB Coordination Summary

Priya Sen underwent 6 outpatient physiotherapy sessions between **09 Nov 2026 and 26 Nov 2026** for **chronic lower back pain** (lumbar stiffness) totaling **{format_inr(priya_cob.total_billed_inr)}** (unpaid balance). Under the Member/Subscriber rule, **{ins1_priya.insurer_name}** pays Primary up to its **{format_inr(ins1_priya.pt_opd_sublimit_inr)}** OPD PT sub-limit, leaving a **{format_inr(priya_cob.primary_sublimit_excess_inr)}** sub-limit spillover plus deductible/coinsurance residual of **{format_inr(priya_cob.remaining_balance_inr)}**. **{ins2_priya.insurer_name}** (OPD PT sub-limit **{format_inr(ins2_priya.pt_opd_sublimit_inr)}**) coordinates Secondary after crediting the **{format_inr(priya_cob.secondary_deductible_credit_inr)}** deductible already satisfied on Plan A.

## 4. Itemized Sessions & Dual-Coverage COB Settlement Table

| Component | Amount (INR) | Policy & COB Rule |
| --- | --- | --- |
| Total Billed (6 Outpatient PT Sessions @ ₹5,000) | {format_inr(priya_cob.total_billed_inr)} | Invoice #SC-2026-1142 (09–26 Nov 2026) |
| Plan A Allowed Amount (OPD PT Sub-Limit Cap) | {format_inr(priya_cob.primary_allowed_inr)} | {format_inr(priya_cob.primary_sublimit_excess_inr)} spillover transferred to Plan B |
| Less: Plan A Annual Deductible | {format_inr(priya_cob.primary_deductible_applied_inr)} | Satisfied on Primary |
| Less: Plan A Coinsurance (15%) | {format_inr(priya_cob.primary_coinsurance_inr)} | 15% of {format_inr(priya_cob.primary_allowed_inr - priya_cob.primary_deductible_applied_inr)} |
| **Primary Payout — Insurer1 (Plan A)** | **{format_inr(priya_cob.primary_paid_inr)}** | Net Primary reimbursement |
| Remaining Balance Eligible for Plan B COB | {format_inr(priya_cob.secondary_eligible_inr)} | Within Plan B {format_inr(ins2_priya.pt_opd_sublimit_inr)} PT sub-limit |
| Plan B Deductible Credit Rollover | {format_inr(priya_cob.secondary_deductible_credit_inr)} | Credited from Plan A deductible |
| Less: Remaining Plan B Deductible Applied | {format_inr(priya_cob.secondary_deductible_applied_inr)} | {format_inr(ins2_priya.annual_deductible_inr)} minus {format_inr(priya_cob.secondary_deductible_credit_inr)} credit |
| Less: Plan B Secondary Coinsurance (20%) | {format_inr(priya_cob.secondary_coinsurance_inr)} | 20% of {format_inr(priya_cob.secondary_eligible_inr - priya_cob.secondary_deductible_applied_inr)} |
| **Secondary COB Payout — Insurer2 (Plan B)** | **{format_inr(priya_cob.secondary_paid_inr)}** | Absorbs sub-limit spillover & residual |
| **Final Patient Out-of-Pocket (Priya Sen)** | **{format_inr(priya_cob.final_patient_oop_inr)}** | Saves {format_inr(priya_cob.cob_savings_inr)} ({priya_cob.cob_savings_pct}%) vs single plan |

## 5. Reimbursement Submission Attachments Checklist

- [ ] Original SpineCare Physiotherapy Clinic Invoice `#SC-2026-1142` & Session Attendance Sheet
- [ ] Attending Physiotherapist Clinical Progress Notes (Dr. Rohan Joshi, BPT, MPT)
- [ ] Primary Settlement Explanation of Benefits (EOB) from Insurer1 (for Secondary filing to Insurer2)
- [ ] Policyholder ID Cards (`{ins1_priya.policy_number}` & `{ins2_priya.policy_number}`) + Cancelled Cheque

## 6. Attestation & Signatures

**Patient / Primary Policyholder (Plan A):** _________________________  Priya Sen (Date: {LETTER_DATE})  
**Secondary Policyholder (Plan B):** _________________________  Aarav Sen
"""

    return [
        LetterDraft(
            letter_id="preauth_insurer2_planB_aarav_primary",
            title="Primary Surgical Pre-Auth Request — Insurer2 (Plan B) for Aarav Sen",
            insurer_id="INS2",
            insurer_name=ins2_aarav.insurer_name,
            plan_name=ins2_aarav.plan_name,
            patient_name="Aarav Sen",
            payer_role=COBOrderRole.PRIMARY,
            markdown_content=letter1_md,
            pdf_filename="preauth_insurer2_planB_aarav_primary.pdf",
            md_filename="preauth_insurer2_planB_aarav_primary.md",
        ),
        LetterDraft(
            letter_id="preauth_insurer1_planA_aarav_secondary_cob",
            title="Secondary COB Pre-Auth Intimation — Insurer1 (Plan A) for Aarav Sen",
            insurer_id="INS1",
            insurer_name=ins1_aarav.insurer_name,
            plan_name=ins1_aarav.plan_name,
            patient_name="Aarav Sen",
            payer_role=COBOrderRole.SECONDARY,
            markdown_content=letter2_md,
            pdf_filename="preauth_insurer1_planA_aarav_secondary_cob.pdf",
            md_filename="preauth_insurer1_planA_aarav_secondary_cob.md",
        ),
        LetterDraft(
            letter_id="cob_claim_packet_priya_pt",
            title="Dual Coverage PT Reimbursement & COB Packet — Priya Sen",
            insurer_id="INS1->INS2",
            insurer_name=f"{ins1_priya.insurer_name} -> {ins2_priya.insurer_name}",
            plan_name="Plan A (Primary) -> Plan B (Secondary)",
            patient_name="Priya Sen",
            payer_role=COBOrderRole.PRIMARY,
            markdown_content=letter3_md,
            pdf_filename="cob_claim_packet_priya_pt.pdf",
            md_filename="cob_claim_packet_priya_pt.md",
        ),
    ]


def _md_inline_to_rl_xml(text: str, supports_rupee: bool) -> str:
    """Convert minimal inline markdown (**bold**, *italic*, `code`) into ReportLab XML."""
    import html
    import re

    safe = html.escape(text)
    if not supports_rupee:
        safe = safe.replace("₹", "INR ")
    safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"\*(.+?)\*", r"<i>\1</i>", safe)
    safe = re.sub(r"`(.+?)`", r"<font name='Courier'>\1</font>", safe)
    return safe


def render_letter_pdf(draft: LetterDraft, pdf_path: Path) -> Path:
    """Render a formal, styled ReportLab clinical Pre-Auth / COB PDF from Markdown."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    reg_font, bold_font, italic_font, supports_rupee = register_reportlab_fonts()

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=draft.title,
    )

    styles = getSampleStyleSheet()
    s_banner_title = ParagraphStyle(
        "BannerTitle",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=12.5,
        leading=16,
        textColor=colors.white,
    )
    s_banner_sub = ParagraphStyle(
        "BannerSub",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#D1E9EB"),
    )
    s_h2 = ParagraphStyle(
        "SectionH2",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#0F2942"),
        spaceBefore=7,
        spaceAfter=3,
    )
    s_body = ParagraphStyle(
        "LetterBody",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=9,
        leading=12.8,
        textColor=colors.HexColor("#1F2937"),
        spaceAfter=3,
    )
    s_quote = ParagraphStyle(
        "LetterQuote",
        parent=s_body,
        fontName=italic_font,
        fontSize=8.7,
        leftIndent=8,
        textColor=colors.HexColor("#0F2942"),
    )
    s_tbl_hdr = ParagraphStyle(
        "TblHdr",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=8.3,
        leading=11,
        textColor=colors.white,
    )
    s_tbl_cell = ParagraphStyle(
        "TblCell",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=8.2,
        leading=11,
        textColor=colors.HexColor("#1E293B"),
    )

    story: list[Any] = []
    lines = draft.markdown_content.splitlines()

    # Extract main # Title for the header banner
    main_title = draft.title
    start_idx = 0
    for idx, line in enumerate(lines):
        if line.startswith("# "):
            main_title = line[2:].strip()
            start_idx = idx + 1
            break

    banner = Table(
        [
            [Paragraph(_md_inline_to_rl_xml(main_title, supports_rupee), s_banner_title)],
            [
                Paragraph(
                    _md_inline_to_rl_xml(
                        f"DuCO-Agent Dual Coverage COB Packet | Patient: {draft.patient_name} | {draft.plan_name}",
                        supports_rupee,
                    ),
                    s_banner_sub,
                )
            ],
        ],
        colWidths=[178 * mm],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F2942")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (0, 0), 8),
                ("BOTTOMPADDING", (0, 1), (0, 1), 8),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 3.5 * mm))

    idx = start_idx
    while idx < len(lines):
        raw = lines[idx].rstrip()
        stripped = raw.strip()

        if not stripped:
            idx += 1
            continue

        if stripped.startswith("## "):
            story.append(Paragraph(_md_inline_to_rl_xml(stripped[3:], supports_rupee), s_h2))
            idx += 1
            continue

        # Parse Markdown table block
        if stripped.startswith("|"):
            tbl_lines: list[str] = []
            while idx < len(lines) and lines[idx].strip().startswith("|"):
                tbl_lines.append(lines[idx].strip())
                idx += 1
            parsed_rows: list[list[str]] = []
            for r_idx, row_line in enumerate(tbl_lines):
                cells = [c.strip() for c in row_line.strip("|").split("|")]
                if r_idx == 1 and all(set(c) <= set("-: ") for c in cells):
                    continue
                parsed_rows.append(cells)

            if parsed_rows:
                ncols = max(len(r) for r in parsed_rows)
                if ncols == 2:
                    col_w = [58 * mm, 120 * mm]
                elif ncols == 3:
                    col_w = [68 * mm, 36 * mm, 74 * mm]
                elif ncols == 4:
                    col_w = [24 * mm, 24 * mm, 82 * mm, 48 * mm]
                else:
                    col_w = [178 * mm / ncols] * ncols

                rl_rows = []
                for r_idx, row_cells in enumerate(parsed_rows):
                    padded = row_cells + [""] * (ncols - len(row_cells))
                    style = s_tbl_hdr if r_idx == 0 else s_tbl_cell
                    rl_rows.append(
                        [Paragraph(_md_inline_to_rl_xml(cell, supports_rupee), style) for cell in padded]
                    )

                tbl = Table(rl_rows, colWidths=col_w, repeatRows=1)
                tbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0D9488")),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FA")]),
                            ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#CBD5E1")),
                            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ]
                    )
                )
                story.append(tbl)
                story.append(Spacer(1, 2.5 * mm))
            continue

        if stripped.startswith("> "):
            story.append(Paragraph(_md_inline_to_rl_xml(stripped[2:], supports_rupee), s_quote))
            idx += 1
            continue

        if stripped.startswith("- [ ] "):
            story.append(Paragraph(_md_inline_to_rl_xml(f"☐  {stripped[6:]}", supports_rupee), s_body))
            idx += 1
            continue

        if stripped.startswith("- "):
            story.append(Paragraph(_md_inline_to_rl_xml(f"• {stripped[2:]}", supports_rupee), s_body))
            idx += 1
            continue

        # Merge adjacent plain paragraph lines separated by hard line breaks ("  ")
        para_lines = [stripped]
        while (
            idx + 1 < len(lines)
            and lines[idx].endswith("  ")
            and lines[idx + 1].strip()
            and not lines[idx + 1].strip().startswith(("#", "|", "-", ">"))
        ):
            idx += 1
            para_lines.append(lines[idx].strip())

        joined = "<br/>".join(_md_inline_to_rl_xml(p, supports_rupee) for p in para_lines)
        story.append(Paragraph(joined, s_body))
        idx += 1

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont(reg_font, 7.5)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(
            16 * mm,
            9 * mm,
            f"DuCO-Agent COB Clinical Documentation | Ref: {draft.letter_id}",
        )
        canvas.drawRightString(
            A4[0] - 16 * mm,
            9 * mm,
            f"Page {doc_obj.page}",
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return pdf_path


def render_all_letter_pdfs(
    drafts: list[LetterDraft],
    output_dir: str | Path = "outputs",
) -> list[LetterDraft]:
    """Write Markdown and styled ReportLab PDFs into <output_dir>/letters/."""
    letters_dir = Path(output_dir) / "letters"
    letters_dir.mkdir(parents=True, exist_ok=True)

    rendered: list[LetterDraft] = []
    for draft in drafts:
        md_path = letters_dir / draft.md_filename
        pdf_path = letters_dir / draft.pdf_filename
        md_path.write_text(draft.markdown_content, encoding="utf-8")
        render_letter_pdf(draft, pdf_path)
        rendered.append(
            draft.model_copy(
                update={
                    "md_path": str(md_path),
                    "pdf_path": str(pdf_path),
                }
            )
        )
    return rendered
