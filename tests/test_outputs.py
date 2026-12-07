"""Tests for Sankey visuals, ReportLab Pre-Auth PDFs, audio briefing, and Compliance Critic."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

from src.apis.mock_insurer_api import MockInsurerClient
from src.graph.workflow import run_duco_workflow
from src.mock_data.generate_inputs import generate_all_inputs
from src.outputs.audio_briefing import draft_audio_briefing, synthesize_audio_briefing
from src.outputs.cost_flow_visual import build_sankey_figure
from src.schemas.models import ClaimCOBResult, FamilyCOBSummary


def test_sankey_flow_conservation(tmp_path: Path):
    generate_all_inputs(output_dir=tmp_path / "in", overwrite=True)
    state = run_duco_workflow(
        input_dir=tmp_path / "in",
        output_dir=tmp_path / "out",
        use_mock_extraction=True,
        skip_audio=True,
    )

    cob_results = [ClaimCOBResult.model_validate(r) for r in state["cob_results"]]
    family_summary = FamilyCOBSummary.model_validate(state["family_summary"])
    fig, balance_audit = build_sankey_figure(cob_results, family_summary)

    assert len(fig.data) == 1
    for node_diff in balance_audit.values():
        assert node_diff == Decimal("0.00")

    sankey_html = tmp_path / "out" / "cost_flow_sankey.html"
    sankey_png = tmp_path / "out" / "cost_flow_sankey.png"
    savings_png = tmp_path / "out" / "single_vs_dual_savings.png"
    assert sankey_html.is_file() and sankey_html.stat().st_size > 1000
    assert sankey_png.is_file() and sankey_png.stat().st_size > 5000
    assert savings_png.is_file() and savings_png.stat().st_size > 5000

    with Image.open(savings_png) as img:
        assert img.format == "PNG"


def test_preauth_pdfs_and_compliance_critic_loop(tmp_path: Path):
    """Verify Compliance Reviewer catches missing MRI citation and self-corrects cleanly."""
    generate_all_inputs(output_dir=tmp_path / "in", overwrite=True)
    out_dir = tmp_path / "out"

    final_state = run_duco_workflow(
        input_dir=tmp_path / "in",
        output_dir=out_dir,
        use_mock_extraction=True,
        max_iterations=3,
        inject_compliance_fault="missing_mri_citation",
        skip_audio=True,
    )

    assert final_state["compliance_passed"] is True
    assert final_state["compliance_iterations"] == 2
    assert final_state["compliance_feedback"] == []

    reviewer_events = [
        e for e in final_state["execution_trace"] if e["node"] == "compliance_reviewer"
    ]
    assert len(reviewer_events) == 2
    assert reviewer_events[0]["status"] == "fail"
    assert reviewer_events[1]["status"] == "ok"

    expected_pdfs = {
        "preauth_insurer2_planB_aarav_primary.pdf": [
            "POL-INS2-AARAV-4429",
            "S83.511A",
            "29888",
            "3,40,000",
            "complete tear of the anterior cruciate ligament",
        ],
        "preauth_insurer1_planA_aarav_secondary_cob.pdf": [
            "POL-INS1-AARAV-8841-DEP",
            "POL-INS2-AARAV-4429",
            "93,500",
            "16,500",
            "medial meniscus tear",
        ],
        "cob_claim_packet_priya_pt.pdf": [
            "POL-INS1-PRIYA-8841",
            "POL-INS2-PRIYA-4429-DEP",
            "M54.50",
            "97161",
            "97110",
            "4,250",
            "16,600",
            "9,150",
        ],
    }

    for pdf_name, tokens in expected_pdfs.items():
        pdf_path = out_dir / "letters" / pdf_name
        assert pdf_path.is_file()
        reader = PdfReader(str(pdf_path))
        text = " ".join((page.extract_text() or "") for page in reader.pages)
        normalized = " ".join(text.split()).lower()
        for token in tokens:
            assert token.lower() in normalized, f"Missing {token!r} in {pdf_name}"

    trace_json = json.loads((out_dir / "execution_trace.json").read_text(encoding="utf-8"))
    report_json = json.loads((out_dir / "final_report.json").read_text(encoding="utf-8"))
    assert len(trace_json) == len(final_state["execution_trace"])
    assert report_json["loop_summary"]["compliance_iterations"] == 2
    assert report_json["loop_summary"]["compliance_passed"] is True


def test_audio_briefing_script_and_tts_fallback(tmp_path: Path):
    generate_all_inputs(output_dir=tmp_path / "in", overwrite=True)
    state = run_duco_workflow(
        input_dir=tmp_path / "in",
        output_dir=tmp_path / "out",
        use_mock_extraction=True,
        skip_audio=True,
    )
    cob_results = [ClaimCOBResult.model_validate(r) for r in state["cob_results"]]
    family_summary = FamilyCOBSummary.model_validate(state["family_summary"])

    display_script, tts_text = draft_audio_briefing(cob_results, family_summary)
    assert "₹3,40,000" in display_script
    assert "₹1,10,100" in display_script
    assert "Step 1:" in display_script and "Step 3:" in display_script
    assert "lakh" in tts_text

    # Mock edge-tts failing and gTTS succeeding
    class _FakeGTTS:
        def __init__(self, text, lang, tld, slow=False):
            self.text = text

        def save(self, path: str):
            Path(path).write_bytes(b"\xff\xfb\x90\x00" + b"\x01" * 1500)

    with (
        patch("src.outputs.audio_briefing._invoke_edge_tts_sync", side_effect=RuntimeError("offline")),
        patch("gtts.gTTS", _FakeGTTS),
    ):
        res = synthesize_audio_briefing(display_script, tts_text, output_dir=tmp_path / "audio")

    assert res["tts_engine"] == "gTTS (en-IN)"
    assert Path(res["audio_mp3_path"]).stat().st_size > 1000
    assert Path(res["audio_script_path"]).is_file()
