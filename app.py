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


def _render_mermaid(mermaid_code: str, height: int = 520) -> None:
    escaped = mermaid_code.replace("\\", "\\\\").replace("`", "\\`")
    html = f"""
    <div style="background:#FFFFFF;padding:12px;border-radius:8px;border:1px solid #E2E8F0;">
      <pre class="mermaid">{escaped}</pre>
    </div>
    <script type="module">
      import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
      mermaid.initialize({{ startOnLoad: true, theme: 'default', flowchart: {{ useMaxWidth: true }} }});
    </script>
    """
    components.html(html, height=height, scrolling=True)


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
        _render_mermaid(mermaid_str, height=480)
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
