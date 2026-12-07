"""Output Generation, Clinical Compliance Reviewer Loop, and Artifact Finalizer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.agents.trace_utils import append_trace
from src.outputs.audio_briefing import draft_audio_briefing, synthesize_audio_briefing
from src.outputs.cost_flow_visual import generate_cost_flow_visuals
from src.outputs.preauth_generator import draft_all_letters, render_all_letter_pdfs
from src.schemas.models import (
    AgentState,
    ClaimCOBResult,
    ClaimItem,
    ComplianceAudit,
    FamilyCOBSummary,
    LetterDraft,
    Policy,
)
from src.utils.formatting import format_inr


def generate_outputs_node(state: AgentState) -> dict[str, Any]:
    """Draft all 3 clinical Pre-Auth / COB letters and the patient audio briefing script."""
    trace = list(state.get("execution_trace") or [])
    claims = [ClaimItem.model_validate(c) for c in (state.get("claims") or [])]
    cob_results = [ClaimCOBResult.model_validate(r) for r in (state.get("cob_results") or [])]
    family_summary = FamilyCOBSummary.model_validate(state["family_summary"])
    policies_by_member = {
        member: [Policy.model_validate(p) for p in pols]
        for member, pols in (state.get("policies_by_member") or {}).items()
    }

    iteration = int(state.get("compliance_iterations") or 0)
    prior_feedback = state.get("compliance_feedback") or []
    inject_fault = state.get("inject_compliance_fault") if iteration == 0 else None

    if prior_feedback:
        trace = append_trace(
            trace,
            node="generate_outputs",
            event_type="retry",
            summary=(
                f"Output generator pass #{iteration + 1} regenerating letters to resolve "
                f"{len(prior_feedback)} compliance critique(s)."
            ),
            status="warning",
            details={"compliance_feedback": prior_feedback},
        )

    drafts = draft_all_letters(
        claims=claims,
        cob_results=cob_results,
        family_summary=family_summary,
        policies_by_member=policies_by_member,
        feedback=prior_feedback,
        inject_fault=inject_fault,
    )
    display_script, tts_text = draft_audio_briefing(cob_results, family_summary)

    next_iter = iteration + 1
    trace = append_trace(
        trace,
        node="generate_outputs",
        event_type="node_enter",
        summary=f"Drafted {len(drafts)} Pre-Auth/COB letters and audio briefing script (pass #{next_iter}).",
        status="ok",
        details={"letter_ids": [d.letter_id for d in drafts]},
    )

    return {
        "letter_drafts": [d.model_dump(mode="json") for d in drafts],
        "audio_script": display_script,
        "audio_tts_text": tts_text,
        "compliance_iterations": next_iter,
        "execution_trace": trace,
    }


def compliance_reviewer_node(state: AgentState) -> dict[str, Any]:
    """Audit every drafted letter against the clinical, coding, and INR accuracy rubric."""
    trace = list(state.get("execution_trace") or [])
    claims = [ClaimItem.model_validate(c) for c in (state.get("claims") or [])]
    cob_results = [ClaimCOBResult.model_validate(r) for r in (state.get("cob_results") or [])]
    drafts = [LetterDraft.model_validate(d) for d in (state.get("letter_drafts") or [])]

    aarav_claim = next(c for c in claims if "aarav" in c.patient_name.lower())
    priya_claim = next(c for c in claims if "priya" in c.patient_name.lower())
    aarav_cob = next(r for r in cob_results if r.claim_id == aarav_claim.claim_id)
    priya_cob = next(r for r in cob_results if r.claim_id == priya_claim.claim_id)

    audits: list[ComplianceAudit] = []
    feedback: list[str] = []

    for draft in drafts:
        text = draft.markdown_content
        low = text.lower()
        passed_checks: list[str] = []
        missing: list[str] = []

        is_aarav = "aarav" in draft.patient_name.lower()
        claim = aarav_claim if is_aarav else priya_claim
        cob = aarav_cob if is_aarav else priya_cob

        # 1. Policy IDs & Insurer names
        if cob.primary_policy_number in text and cob.secondary_policy_number in text:
            passed_checks.append("primary_and_secondary_policy_numbers")
        else:
            missing.append("Missing primary/secondary policy numbers")

        # 2. All ICD-10 and CPT codes present
        expected_codes = list(claim.icd10_codes) + list(claim.cpt_codes)
        missing_codes = [code for code in expected_codes if code not in text]
        if not missing_codes:
            passed_checks.append("all_icd10_and_cpt_codes_present")
        else:
            missing.append(f"Missing clinical codes: {', '.join(missing_codes)}")

        # 3. Exact INR figures match deterministic COB calculator
        expected_amounts = [
            format_inr(cob.total_billed_inr),
            format_inr(cob.primary_paid_inr),
            format_inr(cob.secondary_paid_inr),
            format_inr(cob.final_patient_oop_inr),
        ]
        missing_amts = [amt for amt in expected_amounts if amt not in text]
        if not missing_amts:
            passed_checks.append("exact_deterministic_inr_amounts")
        else:
            missing.append(f"Missing exact INR figures: {', '.join(missing_amts)}")

        # 4. Clinical evidence citations
        if is_aarav:
            if "complete tear of the anterior cruciate ligament (acl)" in low and "medial meniscus tear" in low:
                passed_checks.append("mri_clinical_evidence_cited")
            else:
                missing.append("Missing explicit MRI findings ('complete tear of the anterior cruciate ligament (ACL)' and 'medial meniscus tear')")
        else:
            if "chronic lower back" in low and "inferred" in low:
                passed_checks.append("pt_clinical_notes_and_inferred_code_disclosure")
            else:
                missing.append("Missing chronic lower back pain clinical note or inferred-code disclosure")

        # 5. Mandatory letter sections
        required_sections = ["cob", "checklist", "signature"]
        if all(sec in low for sec in required_sections):
            passed_checks.append("mandatory_letter_structure")
        else:
            missing.append("Missing required section (COB declaration, checklist, or signature block)")

        letter_ok = len(missing) == 0
        audits.append(
            ComplianceAudit(
                letter_id=draft.letter_id,
                passed=letter_ok,
                checks_passed=passed_checks,
                missing_elements=missing,
            )
        )
        for item in missing:
            feedback.append(f"{draft.letter_id}: {item}")

    all_passed = all(a.passed for a in audits) and len(audits) == 3
    iteration = int(state.get("compliance_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)

    if all_passed:
        summary = (
            f"Compliance Reviewer PASSED all {len(audits)} Pre-Auth/COB letters on pass #{iteration}."
        )
        status = "ok"
    elif iteration >= max_iters:
        summary = f"Compliance Reviewer reached max_iterations={max_iters} with {len(feedback)} issue(s)."
        status = "warning"
    else:
        summary = (
            f"Compliance Reviewer flagged {len(feedback)} issue(s) on pass #{iteration}; "
            "routing back to generate_outputs."
        )
        status = "fail"

    trace = append_trace(
        trace,
        node="compliance_reviewer",
        event_type="reflection",
        summary=summary,
        status=status,
        details={
            "compliance_iterations": iteration,
            "passed": all_passed,
            "audits": [a.model_dump(mode="json") for a in audits],
        },
    )

    return {
        "compliance_passed": all_passed,
        "compliance_audits": [a.model_dump(mode="json") for a in audits],
        "compliance_feedback": feedback,
        "execution_trace": trace,
    }


def route_after_compliance_reviewer(state: AgentState) -> str:
    """Loop back to generate_outputs if compliance issues remain within max_iterations."""
    passed = bool(state.get("compliance_passed"))
    iterations = int(state.get("compliance_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)
    if not passed and iterations < max_iters:
        return "generate_outputs"
    return "finalize_artifacts"


def finalize_artifacts_node(state: AgentState) -> dict[str, Any]:
    """Render PDFs, Sankey/comparison charts, MP3 audio briefing, and JSON reports."""
    from src.graph.workflow import export_mermaid_diagram

    trace = list(state.get("execution_trace") or [])
    out_dir = Path(state.get("output_dir") or "outputs")
    out_dir.mkdir(parents=True, exist_ok=True)

    cob_results = [ClaimCOBResult.model_validate(r) for r in (state.get("cob_results") or [])]
    family_summary = FamilyCOBSummary.model_validate(state["family_summary"])
    drafts = [LetterDraft.model_validate(d) for d in (state.get("letter_drafts") or [])]

    rendered_drafts = render_all_letter_pdfs(drafts, output_dir=out_dir)
    visual_artifacts = generate_cost_flow_visuals(cob_results, family_summary, output_dir=out_dir)

    display_script = state.get("audio_script") or ""
    tts_text = state.get("audio_tts_text") or display_script
    if state.get("skip_audio"):
        script_path = out_dir / "audio_briefing_script.txt"
        script_path.write_text(display_script, encoding="utf-8")
        audio_artifacts = {
            "audio_script_path": str(script_path),
            "audio_mp3_path": None,
            "tts_engine": "skipped",
        }
    else:
        audio_artifacts = synthesize_audio_briefing(
            display_script=display_script,
            tts_text=tts_text,
            output_dir=out_dir,
            allow_offline_fallback=bool(state.get("allow_offline_audio_fallback")),
        )

    mermaid_path = out_dir / "graph_architecture.mmd"
    mermaid_text = export_mermaid_diagram(mermaid_path)

    trace = append_trace(
        trace,
        node="finalize_artifacts",
        event_type="output",
        summary=(
            f"Finalized {len(rendered_drafts)} Pre-Auth/COB PDFs, Sankey HTML/PNG, "
            f"savings chart, and audio briefing ({audio_artifacts.get('tts_engine')})."
        ),
        status="ok",
        details={
            "sankey_png_engine": visual_artifacts.get("sankey_png_engine"),
            "tts_engine": audio_artifacts.get("tts_engine"),
            "pdf_paths": [d.pdf_path for d in rendered_drafts],
        },
    )

    trace_path = out_dir / "execution_trace.json"
    trace_path.write_text(json.dumps(trace, indent=2), encoding="utf-8")

    output_artifacts = {
        "letters": [
            {
                "letter_id": d.letter_id,
                "title": d.title,
                "pdf_path": d.pdf_path,
                "md_path": d.md_path,
            }
            for d in rendered_drafts
        ],
        **visual_artifacts,
        **audio_artifacts,
        "mermaid_path": str(mermaid_path),
        "execution_trace_path": str(trace_path),
    }

    report_payload = {
        "user_query": state.get("user_query", ""),
        "user_intents": state.get("user_intents", []),
        "claims": state.get("claims", []),
        "policies_by_member": state.get("policies_by_member", {}),
        "cob_results": state.get("cob_results", []),
        "family_summary": state.get("family_summary", {}),
        "compliance_audits": state.get("compliance_audits", []),
        "loop_summary": {
            "coding_iterations": int(state.get("coding_iterations") or 0),
            "coding_passed": bool(state.get("coding_passed")),
            "cob_iterations": int(state.get("cob_iterations") or 0),
            "cob_passed": bool(state.get("cob_passed")),
            "compliance_iterations": int(state.get("compliance_iterations") or 0),
            "compliance_passed": bool(state.get("compliance_passed")),
            "total_trace_events": len(trace),
        },
        "mermaid_diagram": mermaid_text,
        "output_artifacts": output_artifacts,
    }
    report_path = out_dir / "final_report.json"
    report_path.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
    output_artifacts["final_report_path"] = str(report_path)

    return {
        "letter_drafts": [d.model_dump(mode="json") for d in rendered_drafts],
        "output_artifacts": output_artifacts,
        "execution_trace": trace,
    }
