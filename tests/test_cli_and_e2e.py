"""End-to-end CLI subprocess and Streamlit syntax verification tests."""

from __future__ import annotations

import json
import py_compile
import subprocess
import sys
from pathlib import Path


def test_cli_main_e2e_mock(tmp_path: Path):
    """Run python main.py --mock end-to-end into tmp_path and verify outputs."""
    in_dir = tmp_path / "inputs"
    out_dir = tmp_path / "outputs"

    proc = subprocess.run(
        [
            sys.executable,
            "main.py",
            "--input-dir",
            str(in_dir),
            "--output-dir",
            str(out_dir),
            "--mock",
            "--skip-audio",
        ],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"CLI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    expected_files = [
        out_dir / "final_report.json",
        out_dir / "execution_trace.json",
        out_dir / "graph_architecture.mmd",
        out_dir / "cost_flow_sankey.html",
        out_dir / "cost_flow_sankey.png",
        out_dir / "single_vs_dual_savings.png",
        out_dir / "audio_briefing_script.txt",
        out_dir / "letters" / "preauth_insurer2_planB_aarav_primary.pdf",
        out_dir / "letters" / "preauth_insurer2_planB_aarav_primary.md",
        out_dir / "letters" / "preauth_insurer1_planA_aarav_secondary_cob.pdf",
        out_dir / "letters" / "preauth_insurer1_planA_aarav_secondary_cob.md",
        out_dir / "letters" / "cob_claim_packet_priya_pt.pdf",
        out_dir / "letters" / "cob_claim_packet_priya_pt.md",
    ]
    for fpath in expected_files:
        assert fpath.is_file(), f"Missing expected artifact: {fpath}"

    report = json.loads((out_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["family_summary"]["total_cob_savings_inr"] == "110100.00"
    assert report["family_summary"]["total_final_patient_oop_inr"] == "25650.00"
    assert report["loop_summary"]["coding_passed"] is True
    assert report["loop_summary"]["cob_passed"] is True
    assert report["loop_summary"]["compliance_passed"] is True


def test_streamlit_app_compiles():
    """Verify app.py compiles cleanly without syntax errors."""
    py_compile.compile("app.py", doraise=True)
