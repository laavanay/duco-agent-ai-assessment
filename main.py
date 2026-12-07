"""Headless CLI runner for the DuCO-Agent Dual Coverage COB LangGraph pipeline."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.graph.workflow import run_duco_workflow
from src.mock_data.generate_inputs import generate_all_inputs
from src.utils.formatting import format_inr


def _ensure_inputs(input_dir: Path, regenerate: bool) -> None:
    expected = [
        input_dir / "priya_pt_invoice.png",
        input_dir / "aarav_mri_report.pdf",
        input_dir / "surgeon_estimate.jpg",
        input_dir / "user_query.txt",
    ]
    if regenerate or not all(p.is_file() for p in expected):
        generate_all_inputs(output_dir=input_dir, overwrite=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="DuCO-Agent: Dual Coverage Coordination of Benefits LangGraph Runner"
    )
    parser.add_argument(
        "--input-dir",
        default="data/inputs",
        help="Directory containing multimodal patient files (default: data/inputs)",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory where generated charts, PDFs, audio, and traces are written",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use offline extraction mode instead of live Gemini 2.5 Flash Vision",
    )
    parser.add_argument(
        "--regenerate-inputs",
        action="store_true",
        help="Regenerate realistic sample inputs before running the pipeline",
    )
    parser.add_argument(
        "--skip-audio",
        action="store_true",
        help="Skip MP3 synthesis (still writes audio_briefing_script.txt)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    console = Console()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    _ensure_inputs(input_dir, regenerate=args.regenerate_inputs)

    use_mock: bool | None = True if args.mock else None
    if not args.mock and os.getenv("USE_MOCK_EXTRACTION", "false").strip().lower() != "true":
        api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if not api_key or api_key == "your_key_here":
            console.print(
                Panel(
                    "[bold red]GOOGLE_API_KEY is not configured.[/bold red]\n\n"
                    "Copy [cyan].env.example[/cyan] to [cyan].env[/cyan] and set a valid "
                    "[bold]GOOGLE_API_KEY[/bold] for live Gemini 2.5 Flash Vision parsing, "
                    "or run [bold green]python main.py --mock[/bold green] for offline mode.",
                    title="DuCO-Agent Configuration Required",
                    border_style="red",
                )
            )
            return 1

    console.print(
        Panel(
            "[bold cyan]DuCO-Agent[/bold cyan] — Dual Coverage Coordination of Benefits Engine\n"
            f"Inputs: [white]{input_dir}[/white]  |  Outputs: [white]{output_dir}[/white]  |  "
            f"Mode: [bold]{'Offline Extraction (--mock)' if args.mock else 'Live Gemini 2.5 Flash'}[/bold]",
            border_style="cyan",
        )
    )

    state = run_duco_workflow(
        input_dir=input_dir,
        output_dir=output_dir,
        use_mock_extraction=use_mock,
        skip_audio=args.skip_audio,
    )

    # 1. Extracted Claims & Clinical Coding Table
    claims_tbl = Table(title="Extracted Claims & Clinical Coding Crosswalk", show_lines=True)
    claims_tbl.add_column("Claim ID", style="cyan")
    claims_tbl.add_column("Patient", style="bold")
    claims_tbl.add_column("Billed", justify="right")
    claims_tbl.add_column("ICD-10 Codes")
    claims_tbl.add_column("CPT Codes")
    claims_tbl.add_column("Inferred?")
    claims_tbl.add_column("Med. Necessity")

    for claim in state.get("claims", []):
        inferred = sorted(
            set(claim.get("inferred_icd10_codes", []) + claim.get("inferred_cpt_codes", []))
        )
        claims_tbl.add_row(
            claim["claim_id"],
            claim["patient_name"],
            format_inr(claim["total_billed_inr"]),
            ", ".join(claim.get("icd10_codes", [])),
            ", ".join(claim.get("cpt_codes", [])),
            ", ".join(inferred) if inferred else "None",
            "[green]VERIFIED[/green]" if claim.get("medical_necessity_verified") else "[red]FAILED[/red]",
        )
    console.print(claims_tbl)

    # 2. COB Financial Waterfall & Family Totals
    cob_tbl = Table(title="Coordination of Benefits (COB) Financial Summary", show_lines=True)
    cob_tbl.add_column("Patient / Scope", style="bold")
    cob_tbl.add_column("Primary Payer")
    cob_tbl.add_column("Secondary Payer")
    cob_tbl.add_column("Total Billed", justify="right")
    cob_tbl.add_column("Primary Paid", justify="right", style="blue")
    cob_tbl.add_column("Secondary Paid", justify="right", style="green")
    cob_tbl.add_column("Final OOP", justify="right", style="yellow")
    cob_tbl.add_column("COB Savings", justify="right", style="bold green")

    for res in state.get("cob_results", []):
        cob_tbl.add_row(
            res["patient_name"],
            res["primary_insurer_id"],
            res["secondary_insurer_id"],
            format_inr(res["total_billed_inr"]),
            format_inr(res["primary_paid_inr"]),
            format_inr(res["secondary_paid_inr"]),
            format_inr(res["final_patient_oop_inr"]),
            f"{format_inr(res['cob_savings_inr'])} ({res['cob_savings_pct']}%)",
        )

    fam = state.get("family_summary", {})
    cob_tbl.add_row(
        "Sen Family Total",
        f"INS2: {format_inr(fam.get('insurer2_total_paid_inr', 0))}",
        f"INS1: {format_inr(fam.get('insurer1_total_paid_inr', 0))}",
        format_inr(fam.get("total_billed_inr", 0)),
        "—",
        "—",
        format_inr(fam.get("total_final_patient_oop_inr", 0)),
        f"{format_inr(fam.get('total_cob_savings_inr', 0))} ({fam.get('total_cob_savings_pct', 0)}%)",
    )
    console.print(cob_tbl)

    # 3. Reflection Loop & Tool Audit
    trace = state.get("execution_trace", [])
    tool_calls = sum(1 for e in trace if e.get("event_type") == "tool_call")
    console.print(
        Panel(
            f"Loop 1 (Intake Coding Reflection): passes={state.get('coding_iterations')} | "
            f"passed={state.get('coding_passed')}\n"
            f"Loop 2 (Financial Critic Reflection): passes={state.get('cob_iterations')} | "
            f"passed={state.get('cob_passed')}\n"
            f"Loop 3 (Compliance Reviewer Reflection): passes={state.get('compliance_iterations')} | "
            f"passed={state.get('compliance_passed')}\n"
            f"Total Trace Events: {len(trace)} (Tool Calls: {tool_calls})",
            title="LangGraph Cyclic Autonomy Audit",
            border_style="green",
        )
    )

    # 4. Output Artifacts Table
    art = state.get("output_artifacts", {})
    art_tbl = Table(title="Generated Multi-Modal Deliverables")
    art_tbl.add_column("Artifact", style="cyan")
    art_tbl.add_column("Path / Engine")
    for letter in art.get("letters", []):
        art_tbl.add_row(f"PDF — {letter['letter_id']}", str(letter["pdf_path"]))
    art_tbl.add_row("Sankey Interactive HTML", str(art.get("sankey_html_path")))
    art_tbl.add_row(
        f"Sankey Image ({art.get('sankey_png_engine')})",
        str(art.get("sankey_png_path")),
    )
    art_tbl.add_row("Single vs Dual Savings Chart", str(art.get("savings_chart_path")))
    art_tbl.add_row(
        f"Audio Briefing ({art.get('tts_engine')})",
        str(art.get("audio_mp3_path") or art.get("audio_script_path")),
    )
    art_tbl.add_row("Execution Trace JSON", str(art.get("execution_trace_path")))
    art_tbl.add_row("Final Report JSON", str(art.get("final_report_path")))
    console.print(art_tbl)

    return 0


if __name__ == "__main__":
    sys.exit(main())
