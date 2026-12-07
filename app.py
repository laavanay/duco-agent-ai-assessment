"""Interactive 5-Tab Streamlit Dashboard for DuCO-Agent."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from pypdf import PdfReader

from src.graph.workflow import export_mermaid_diagram, run_duco_workflow
from src.mock_data.generate_inputs import generate_all_inputs
from src.outputs.cost_flow_visual import build_sankey_figure
from src.schemas.models import ClaimCOBResult, FamilyCOBSummary
from src.utils.formatting import format_inr

load_dotenv()

st.set_page_config(
    page_title="DuCO-Agent | Dual Coverage COB Engine",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .duco-banner {
        background: linear-gradient(120deg, #0F2942 0%, #0D9488 100%);
        color: #FFFFFF;
        padding: 1.2rem 1.5rem;
        border-radius: 10px;
        margin-bottom: 1rem;
    }
    .duco-banner h1 {
        margin: 0;
        font-size: 1.75rem;
        color: #FFFFFF;
    }
    .duco-banner p {
        margin: 0.35rem 0 0 0;
        color: #E2F1F3;
        font-size: 0.95rem;
    }
    .action-card {
        background: #F8FAFC;
        border-left: 4px solid #0D9488;
        padding: 0.85rem 1rem;
        border-radius: 6px;
        margin-bottom: 0.6rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _load_existing_outputs(output_dir: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    report_file = output_dir / "final_report.json"
    trace_file = output_dir / "execution_trace.json"
    report = None
    trace: list[dict[str, Any]] = []
    if report_file.is_file():
        report = json.loads(report_file.read_text(encoding="utf-8"))
    if trace_file.is_file():
        trace = json.loads(trace_file.read_text(encoding="utf-8"))
    return report, trace


def _render_mermaid(mermaid_code: str, height: int = 440) -> None:
    """Render an offline-safe crisp SVG of the 8-node cyclic LangGraph topology."""
    _ = mermaid_code
    svg_html = """
    <div style="background:#FFFFFF;padding:14px;border-radius:10px;border:1px solid #CBD5E1;font-family:system-ui,-apple-system,sans-serif;">
      <svg viewBox="0 0 1120 350" width="100%" height="auto" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155"/>
          </marker>
          <marker id="arrow-loop" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#D97706"/>
          </marker>
          <marker id="arrow-pass" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0D9488"/>
          </marker>
        </defs>

        <!-- Loop group backgrounds -->
        <rect x="200" y="18" width="235" height="295" rx="12" fill="#F0FDFA" stroke="#0D9488" stroke-width="1.5" stroke-dasharray="5,4"/>
        <text x="317" y="40" text-anchor="middle" font-size="12" font-weight="700" fill="#0F766E">LOOP 1: CODING REFLECTION</text>

        <rect x="462" y="18" width="235" height="295" rx="12" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.5" stroke-dasharray="5,4"/>
        <text x="579" y="40" text-anchor="middle" font-size="12" font-weight="700" fill="#1D4ED8">LOOP 2: FINANCIAL CRITIC</text>

        <rect x="724" y="18" width="235" height="295" rx="12" fill="#FEFCE8" stroke="#D97706" stroke-width="1.5" stroke-dasharray="5,4"/>
        <text x="841" y="40" text-anchor="middle" font-size="12" font-weight="700" fill="#B45309">LOOP 3: COMPLIANCE REVIEW</text>

        <!-- Nodes -->
        <rect x="18" y="88" width="152" height="64" rx="10" fill="#0F2942"/>
        <text x="94" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#FFFFFF">extract_documents</text>
        <text x="94" y="134" text-anchor="middle" font-size="11" fill="#99F6E4">Gemini 2.5 Flash</text>

        <rect x="220" y="88" width="195" height="64" rx="10" fill="#0D9488"/>
        <text x="317" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#FFFFFF">coding_validator</text>
        <text x="317" y="134" text-anchor="middle" font-size="11" fill="#ECFEFF">Check ICD-10 / CPT</text>

        <rect x="220" y="218" width="195" height="64" rx="10" fill="#FFFFFF" stroke="#0D9488" stroke-width="2"/>
        <text x="317" y="244" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0F2942">clinical_code_enrichment</text>
        <text x="317" y="263" text-anchor="middle" font-size="11" fill="#475569">Coding + Med. Necessity Tools</text>

        <rect x="482" y="88" width="195" height="64" rx="10" fill="#1D4ED8"/>
        <text x="579" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#FFFFFF">cob_strategist</text>
        <text x="579" y="134" text-anchor="middle" font-size="11" fill="#DBEAFE">Decimal COB Waterfall</text>

        <rect x="482" y="218" width="195" height="64" rx="10" fill="#FFFFFF" stroke="#2563EB" stroke-width="2"/>
        <text x="579" y="244" text-anchor="middle" font-size="13" font-weight="700" fill="#0F2942">financial_critic</text>
        <text x="579" y="263" text-anchor="middle" font-size="11" fill="#475569">Audit 6 INR Invariants</text>

        <rect x="744" y="88" width="195" height="64" rx="10" fill="#0F766E"/>
        <text x="841" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#FFFFFF">generate_outputs</text>
        <text x="841" y="134" text-anchor="middle" font-size="11" fill="#CCFBF1">Draft 3 Letters + Script</text>

        <rect x="744" y="218" width="195" height="64" rx="10" fill="#FFFFFF" stroke="#D97706" stroke-width="2"/>
        <text x="841" y="244" text-anchor="middle" font-size="13" font-weight="700" fill="#0F2942">compliance_reviewer</text>
        <text x="841" y="263" text-anchor="middle" font-size="11" fill="#475569">Verify Codes, MRI &amp; INR</text>

        <rect x="982" y="152" width="124" height="68" rx="10" fill="#059669"/>
        <text x="1044" y="180" text-anchor="middle" font-size="12.5" font-weight="700" fill="#FFFFFF">finalize_artifacts</text>
        <text x="1044" y="200" text-anchor="middle" font-size="10.5" fill="#D1FAE5">PDFs, Sankey, MP3</text>

        <!-- Forward Edges -->
        <line x1="170" y1="120" x2="216" y2="120" stroke="#334155" stroke-width="2.2" marker-end="url(#arrow)"/>
        <line x1="415" y1="120" x2="478" y2="120" stroke="#0D9488" stroke-width="2.2" marker-end="url(#arrow-pass)"/>
        <text x="446" y="112" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0D9488">PASS</text>

        <line x1="579" y1="152" x2="579" y2="214" stroke="#334155" stroke-width="2.2" marker-end="url(#arrow)"/>
        <path d="M 677 250 L 710 250 L 710 120 L 740 120" fill="none" stroke="#0D9488" stroke-width="2.2" marker-end="url(#arrow-pass)"/>
        <text x="710" y="188" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0D9488">PASS</text>

        <line x1="841" y1="152" x2="841" y2="214" stroke="#334155" stroke-width="2.2" marker-end="url(#arrow)"/>
        <path d="M 939 250 L 1044 250 L 1044 224" fill="none" stroke="#0D9488" stroke-width="2.2" marker-end="url(#arrow-pass)"/>
        <text x="995" y="242" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0D9488">PASS</text>

        <!-- Cyclic Reflection Loop Edges -->
        <path d="M 282 152 L 282 214" fill="none" stroke="#D97706" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#arrow-loop)"/>
        <text x="255" y="186" text-anchor="middle" font-size="10.5" font-weight="700" fill="#D97706">GAPS</text>
        <path d="M 352 218 L 352 156" fill="none" stroke="#0D9488" stroke-width="2" marker-end="url(#arrow-pass)"/>
        <text x="382" y="186" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0D9488">RETRY</text>

        <path d="M 520 218 L 520 156" fill="none" stroke="#D97706" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#arrow-loop)"/>
        <text x="492" y="186" text-anchor="middle" font-size="10.5" font-weight="700" fill="#D97706">FAIL</text>

        <path d="M 782 218 L 782 156" fill="none" stroke="#D97706" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#arrow-loop)"/>
        <text x="754" y="186" text-anchor="middle" font-size="10.5" font-weight="700" fill="#D97706">FAIL</text>
      </svg>
    </div>
    """
    components.html(svg_html, height=height, scrolling=False)


def _extract_pdf_preview(pdf_path: Path) -> str:
    if not pdf_path.is_file():
        return "MRI PDF file not found."
    reader = PdfReader(str(pdf_path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _run_pipeline(
    input_dir: Path,
    output_dir: Path,
    use_mock: bool,
    custom_files: dict[str, str],
) -> None:
    with st.spinner("Running LangGraph DuCO-Agent cyclic reflection pipeline..."):
        state = run_duco_workflow(
            input_dir=input_dir,
            output_dir=output_dir,
            use_mock_extraction=use_mock,
            custom_files=custom_files,
            skip_audio=False,
            allow_offline_audio_fallback=True,
        )
    st.session_state["last_state"] = state
    report, trace = _load_existing_outputs(output_dir)
    st.session_state["report"] = report
    st.session_state["trace"] = trace


def main() -> None:
    input_dir = Path("data/inputs")
    output_dir = Path("outputs")

    if not (input_dir / "priya_pt_invoice.png").is_file():
        generate_all_inputs(output_dir=input_dir, overwrite=False)

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    has_live_key = bool(api_key and api_key != "your_key_here")

    # Sidebar
    st.sidebar.title("DuCO-Agent Controls")
    default_mode_idx = 0 if has_live_key else 1
    mode_choice = st.sidebar.radio(
        "Extraction Mode",
        options=["Live Gemini 2.5 Flash", "Offline Extraction Mode"],
        index=default_mode_idx,
        help="Live mode uses GOOGLE_API_KEY from .env for Vision/PDF extraction.",
    )
    use_mock = mode_choice == "Offline Extraction Mode"

    if has_live_key:
        st.sidebar.success("GOOGLE_API_KEY detected in environment.")
    else:
        st.sidebar.info("No GOOGLE_API_KEY set — Offline mode ready for instant demo.")

    if "custom_files" not in st.session_state:
        st.session_state["custom_files"] = {}

    if st.sidebar.button("Run DuCO-Agent", type="primary", use_container_width=True):
        try:
            _run_pipeline(
                input_dir=input_dir,
                output_dir=output_dir,
                use_mock=use_mock,
                custom_files=st.session_state["custom_files"],
            )
            st.sidebar.success("Pipeline completed across all 3 reflection loops!")
        except Exception as exc:
            st.sidebar.error(f"Pipeline error: {exc}")

    if st.sidebar.button("Regenerate Sample Inputs", use_container_width=True):
        generate_all_inputs(output_dir=input_dir, overwrite=True)
        st.session_state["custom_files"] = {}
        st.sidebar.success("Sample inputs refreshed in data/inputs/.")

    with st.sidebar.expander("Corporate Policy Reference (Plan A vs Plan B)"):
        st.markdown(
            """
| Feature | Plan A (Insurer1) | Plan B (Insurer2) |
| --- | --- | --- |
| **Plan Name** | StarCorp Health Shield | MedSecure Corporate Plus |
| **Primary Holder** | Priya Sen (`POL-INS1-PRIYA-8841`) | Aarav Sen (`POL-INS2-AARAV-4429`) |
| **Dependent** | Aarav Sen | Priya Sen |
| **Sum Insured** | ₹6,00,000 | ₹5,00,000 |
| **Annual Deductible** | ₹20,000 | ₹25,000 |
| **Coinsurance** | 15% (85% paid) | 20% (80% paid) |
| **Annual OOP Max** | ₹1,00,000 | ₹1,20,000 |
| **PT OPD Sub-Limit** | ₹25,000 | ₹30,000 |
"""
        )

    # Hydrate existing artifacts automatically if available
    if "report" not in st.session_state or st.session_state.get("report") is None:
        report, trace = _load_existing_outputs(output_dir)
        st.session_state["report"] = report
        st.session_state["trace"] = trace

    report: dict[str, Any] | None = st.session_state.get("report")
    trace: list[dict[str, Any]] = st.session_state.get("trace") or []

    st.markdown(
        """
        <div class="duco-banner">
          <h1>DuCO-Agent — Dual Coverage Coordination of Benefits System</h1>
          <p>Stateful Cyclic LangGraph Orchestrator | Deterministic INR COB Engine | Multimodal Clinical Evidence &amp; Pre-Auth Suite</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "1. Case Inputs",
            "2. Agent Control Flow & Reflection Trace",
            "3. COB Financial Breakdown & Visual Cost Flow",
            "4. Pre-Authorization & COB Letters",
            "5. Patient Audio Briefing",
        ]
    )

    # ------------------------------------------------------------------
    # Tab 1: Case Inputs
    # ------------------------------------------------------------------
    with tab1:
        st.subheader("Multimodal Patient & Clinical Inputs")
        custom_files: dict[str, str] = st.session_state["custom_files"]

        c1, c2 = st.columns(2)
        with c1:
            pt_path = Path(custom_files.get("priya_pt_invoice") or (input_dir / "priya_pt_invoice.png"))
            st.markdown("**Priya Sen — Handwritten / Uncoded PT Invoice**")
            if pt_path.is_file():
                st.image(str(pt_path), use_container_width=True)

            up_pt = st.file_uploader("Replace PT Invoice (PNG)", type=["png", "jpg", "jpeg"], key="up_pt")
            if up_pt is not None:
                tmp_dir = Path(tempfile.mkdtemp(prefix="duco_up_"))
                dest = tmp_dir / up_pt.name
                dest.write_bytes(up_pt.getvalue())
                custom_files["priya_pt_invoice"] = str(dest)

        with c2:
            est_path = Path(custom_files.get("surgeon_estimate") or (input_dir / "surgeon_estimate.jpg"))
            st.markdown("**Aarav Sen — Hospital Surgical Estimate**")
            if est_path.is_file():
                st.image(str(est_path), use_container_width=True)

            up_est = st.file_uploader("Replace Surgeon Estimate (JPG/PNG)", type=["jpg", "jpeg", "png"], key="up_est")
            if up_est is not None:
                tmp_dir = Path(tempfile.mkdtemp(prefix="duco_up_"))
                dest = tmp_dir / up_est.name
                dest.write_bytes(up_est.getvalue())
                custom_files["surgeon_estimate"] = str(dest)

        st.divider()
        mri_col, q_col = st.columns(2)
        with mri_col:
            mri_path = Path(custom_files.get("aarav_mri_report") or (input_dir / "aarav_mri_report.pdf"))
            st.markdown("**Aarav Sen — 3.0T MRI Knee Radiology Report (PDF)**")
            st.text_area(
                "Extracted MRI Text Preview",
                value=_extract_pdf_preview(mri_path),
                height=220,
                disabled=True,
            )
            if mri_path.is_file():
                st.download_button(
                    "Download MRI Report PDF",
                    data=mri_path.read_bytes(),
                    file_name=mri_path.name,
                    mime="application/pdf",
                )
            up_mri = st.file_uploader("Replace MRI Report (PDF)", type=["pdf"], key="up_mri")
            if up_mri is not None:
                tmp_dir = Path(tempfile.mkdtemp(prefix="duco_up_"))
                dest = tmp_dir / up_mri.name
                dest.write_bytes(up_mri.getvalue())
                custom_files["aarav_mri_report"] = str(dest)

        with q_col:
            q_path = Path(custom_files.get("user_query") or (input_dir / "user_query.txt"))
            st.markdown("**Patient Inquiry Transcript (`user_query.txt`)**")
            if q_path.is_file():
                st.info(q_path.read_text(encoding="utf-8"))
            up_q = st.file_uploader("Replace Patient Transcript (TXT)", type=["txt"], key="up_q")
            if up_q is not None:
                tmp_dir = Path(tempfile.mkdtemp(prefix="duco_up_"))
                dest = tmp_dir / up_q.name
                dest.write_bytes(up_q.getvalue())
                custom_files["user_query"] = str(dest)

            if st.button("Run DuCO-Agent on Current Inputs", type="primary"):
                try:
                    _run_pipeline(
                        input_dir=input_dir,
                        output_dir=output_dir,
                        use_mock=use_mock,
                        custom_files=custom_files,
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Pipeline error: {exc}")

    # ------------------------------------------------------------------
    # Tab 2: Agent Control Flow & Reflection Trace
    # ------------------------------------------------------------------
    with tab2:
        st.subheader("LangGraph Cyclic StateGraph Topology")
        mermaid_str = (
            report.get("mermaid_diagram")
            if report and report.get("mermaid_diagram")
            else export_mermaid_diagram()
        )
        _render_mermaid(mermaid_str, height=400)
        with st.expander("View Raw Mermaid Topology Source"):
            st.code(mermaid_str, language="mermaid")

        if report:
            loops = report.get("loop_summary", {})
            tool_count = sum(1 for ev in trace if ev.get("event_type") == "tool_call")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Loop 1: Coding Reflection", f"{loops.get('coding_iterations', 0)} pass(es)", "PASSED" if loops.get("coding_passed") else "CHECK")
            m2.metric("Loop 2: Financial Critic", f"{loops.get('cob_iterations', 0)} pass(es)", "PASSED" if loops.get("cob_passed") else "CHECK")
            m3.metric("Loop 3: Compliance Review", f"{loops.get('compliance_iterations', 0)} pass(es)", "PASSED" if loops.get("compliance_passed") else "CHECK")
            m4.metric("Total Audited Events", len(trace), f"{tool_count} tool calls")

            st.subheader("Step-by-Step Execution & Reflection Audit Timeline")
            all_nodes = sorted({ev["node"] for ev in trace})
            all_types = sorted({ev["event_type"] for ev in trace})
            fc1, fc2 = st.columns(2)
            sel_nodes = fc1.multiselect("Filter by Graph Node", all_nodes, default=all_nodes)
            sel_types = fc2.multiselect("Filter by Event Type", all_types, default=all_types)

            for ev in trace:
                if ev["node"] not in sel_nodes or ev["event_type"] not in sel_types:
                    continue
                badge = {"ok": "PASS", "fail": "CRITIQUE", "warning": "RETRY"}.get(
                    ev.get("status", "ok"), "INFO"
                )
                label = f"Step {ev['step']} | [{badge}] `{ev['node']}` ({ev['event_type']}) — {ev['summary']}"
                with st.expander(label, expanded=ev.get("status") != "ok"):
                    st.caption(f"Timestamp: {ev['timestamp']}")
                    if ev.get("details"):
                        st.json(ev["details"])
        else:
            st.info("Run DuCO-Agent from the sidebar to generate an execution trace.")

    # ------------------------------------------------------------------
    # Tab 3: COB Financial Breakdown & Visual Cost Flow
    # ------------------------------------------------------------------
    with tab3:
        if not report:
            st.info("Run DuCO-Agent from the sidebar to view COB calculations and visuals.")
        else:
            fam = report["family_summary"]
            cob_list = [ClaimCOBResult.model_validate(r) for r in report["cob_results"]]
            fam_model = FamilyCOBSummary.model_validate(fam)

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("Total Billed", format_inr(fam["total_billed_inr"]))
            k2.metric("Insurer2 Paid (Plan B)", format_inr(fam["insurer2_total_paid_inr"]))
            k3.metric("Insurer1 Paid (Plan A)", format_inr(fam["insurer1_total_paid_inr"]))
            k4.metric("Final Patient OOP", format_inr(fam["total_final_patient_oop_inr"]))
            k5.metric(
                "Total COB Savings",
                format_inr(fam["total_cob_savings_inr"]),
                f"-{fam['total_cob_savings_pct']}% vs Single Plan",
            )

            st.subheader("Interactive Dual-Coverage Cost Flow (Sankey)")
            fig, _ = build_sankey_figure(cob_list, fam_model)
            st.plotly_chart(fig, use_container_width=True)

            col_chart, col_si = st.columns([1.4, 1.0])
            with col_chart:
                savings_img = Path(report["output_artifacts"]["savings_chart_path"])
                if savings_img.is_file():
                    st.image(str(savings_img), caption="Single Insurance OOP vs. DuCO-Agent Dual Coverage OOP", use_container_width=True)

            with col_si:
                st.markdown("**Post-Claim Annual Sum Insured Utilization**")
                ins2_used = float(fam_model.insurer2_total_paid_inr)
                ins2_cap = 500000.0
                st.write(
                    f"**Plan B (Insurer2):** Used {format_inr(ins2_used)} / ₹5,00,000 "
                    f"(Remaining: {format_inr(fam_model.insurer2_remaining_si_inr)})"
                )
                st.progress(min(1.0, ins2_used / ins2_cap))

                ins1_used = float(fam_model.insurer1_total_paid_inr)
                ins1_cap = 600000.0
                st.write(
                    f"**Plan A (Insurer1):** Used {format_inr(ins1_used)} / ₹6,00,000 "
                    f"(Remaining: {format_inr(fam_model.insurer1_remaining_si_inr)})"
                )
                st.progress(min(1.0, ins1_used / ins1_cap))

                st.warning(
                    "**MPPR Clinical Billing Advisory (CPT 29888 + 29881):**\n"
                    "Both arthroscopic procedures occur in the same operative session. "
                    "Confirm Multiple Procedure Payment Reduction (50% secondary fee discount = ₹50,000) "
                    "with Apollo Spectra Orthopedics during cashless pre-authorization."
                )

            st.subheader("Itemized Deterministic COB Waterfalls")
            for res in cob_list:
                with st.expander(
                    f"{res.patient_name} — {res.primary_insurer_id} (Primary) → "
                    f"{res.secondary_insurer_id} (Secondary) | Final OOP: {format_inr(res.final_patient_oop_inr)}",
                    expanded=True,
                ):
                    st.caption(res.order_rationale)
                    rows = [
                        {
                            "Stage": step.stage,
                            "Amount": format_inr(step.amount_inr),
                            "Formula / Rule": step.formula_note,
                            "Explanation": step.description,
                        }
                        for step in res.steps
                    ]
                    st.table(rows)
                    for note in res.optimization_notes:
                        st.info(note)

    # ------------------------------------------------------------------
    # Tab 4: Pre-Authorization & COB Letters
    # ------------------------------------------------------------------
    with tab4:
        if not report:
            st.info("Run DuCO-Agent from the sidebar to generate Pre-Auth & COB letters.")
        else:
            letters = report["output_artifacts"].get("letters", [])
            audits = {a["letter_id"]: a for a in report.get("compliance_audits", [])}

            if letters:
                tabs_l = st.tabs([item["title"] for item in letters])
                for sub_tab, item in zip(tabs_l, letters):
                    with sub_tab:
                        lid = item["letter_id"]
                        audit = audits.get(lid, {})
                        c_dl, c_stat = st.columns([1, 2])
                        pdf_file = Path(item["pdf_path"])
                        md_file = Path(item["md_path"])
                        with c_dl:
                            if pdf_file.is_file():
                                st.download_button(
                                    f"Download PDF ({pdf_file.name})",
                                    data=pdf_file.read_bytes(),
                                    file_name=pdf_file.name,
                                    mime="application/pdf",
                                    type="primary",
                                    key=f"dl_{lid}",
                                )
                        with c_stat:
                            if audit.get("passed"):
                                st.success(
                                    "Compliance Reviewer PASSED: "
                                    + ", ".join(audit.get("checks_passed", []))
                                )
                            else:
                                st.error("Compliance issues: " + "; ".join(audit.get("missing_elements", [])))

                        if md_file.is_file():
                            st.markdown(md_file.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # Tab 5: Patient Audio Briefing
    # ------------------------------------------------------------------
    with tab5:
        if not report:
            st.info("Run DuCO-Agent from the sidebar to generate the patient audio briefing.")
        else:
            art = report["output_artifacts"]
            mp3_path = Path(art["audio_mp3_path"]) if art.get("audio_mp3_path") else None
            script_path = Path(art["audio_script_path"]) if art.get("audio_script_path") else None

            st.subheader("Indian English Neural Audio Briefing (Aarav & Priya Sen)")
            st.caption(f"Synthesis Engine: `{art.get('tts_engine', 'unknown')}`")

            if mp3_path and mp3_path.is_file():
                st.audio(str(mp3_path), format="audio/mp3")
                st.download_button(
                    "Download Audio Briefing (.mp3)",
                    data=mp3_path.read_bytes(),
                    file_name=mp3_path.name,
                    mime="audio/mpeg",
                )
            else:
                st.warning("Audio MP3 was skipped or not yet synthesized.")

            if script_path and script_path.is_file():
                st.markdown("#### Spoken Briefing Transcript")
                st.text_area(
                    "Transcript",
                    value=script_path.read_text(encoding="utf-8"),
                    height=260,
                    disabled=True,
                )

            st.markdown("#### 3-Step Patient Action Plan")
            st.markdown(
                """
                <div class="action-card"><b>Step 1 — Submit Dual Pre-Auth (>= 72h Pre-Surgery):</b> File Primary Pre-Auth with Insurer2 (Plan B) and concurrent Secondary COB Intimation with Insurer1 (Plan A) attaching the Kokilaben 3T MRI report and Apollo Spectra estimate.</div>
                <div class="action-card"><b>Step 2 — Confirm MPPR Hospital Discount:</b> Request Multiple Procedure Payment Reduction review on CPT 29881 alongside CPT 29888 to reduce surgical package charges.</div>
                <div class="action-card"><b>Step 3 — Post-Service PT COB Filing:</b> Submit Priya's SpineCare invoice first to Insurer1 (Plan A) for Primary reimbursement, then forward the settlement EOB to Insurer2 (Plan B) to recover the remaining ₹16,600.</div>
                """,
                unsafe_allow_html=True,
            )


if __name__ == "__main__":
    main()
