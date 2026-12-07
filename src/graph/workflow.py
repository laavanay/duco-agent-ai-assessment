"""Stateful cyclic LangGraph workflow wiring all 3 reflection loops."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from langgraph.graph import END, StateGraph

from src.agents.cob_agent import (
    cob_strategist_node,
    financial_critic_node,
    route_after_financial_critic,
)
from src.agents.intake_agent import (
    clinical_code_enrichment_node,
    coding_validator_node,
    extract_documents_node,
    route_after_coding_validator,
)
from src.agents.trace_utils import append_trace
from src.schemas.models import AgentState


def _placeholder_generate_outputs_node(state: AgentState) -> dict[str, Any]:
    """Placeholder output generator node (replaced in multi-modal outputs milestone)."""
    trace = append_trace(
        state.get("execution_trace"),
        node="generate_outputs",
        event_type="node_enter",
        summary="Output generation placeholder prepared draft metadata.",
        status="ok",
    )
    return {
        "compliance_iterations": int(state.get("compliance_iterations") or 0) + 1,
        "execution_trace": trace,
    }


def _placeholder_compliance_reviewer_node(state: AgentState) -> dict[str, Any]:
    """Placeholder compliance reviewer node (replaced in multi-modal outputs milestone)."""
    trace = append_trace(
        state.get("execution_trace"),
        node="compliance_reviewer",
        event_type="reflection",
        summary="Compliance reviewer placeholder verified draft readiness.",
        status="ok",
    )
    return {
        "compliance_passed": True,
        "compliance_feedback": [],
        "execution_trace": trace,
    }


def _placeholder_route_after_compliance(state: AgentState) -> str:
    passed = bool(state.get("compliance_passed"))
    iterations = int(state.get("compliance_iterations") or 0)
    max_iters = int(state.get("max_iterations") or 3)
    if not passed and iterations < max_iters:
        return "generate_outputs"
    return "finalize_artifacts"


def _placeholder_finalize_artifacts_node(state: AgentState) -> dict[str, Any]:
    """Placeholder artifact finalizer node (replaced in multi-modal outputs milestone)."""
    trace = append_trace(
        state.get("execution_trace"),
        node="finalize_artifacts",
        event_type="output",
        summary="Artifact finalization placeholder completed.",
        status="ok",
    )
    return {"execution_trace": trace}


def build_workflow_graph():
    """Compile the full 8-node DuCO-Agent StateGraph with 3 cyclic reflection loops."""
    graph = StateGraph(AgentState)

    graph.add_node("extract_documents", extract_documents_node)
    graph.add_node("coding_validator", coding_validator_node)
    graph.add_node("clinical_code_enrichment", clinical_code_enrichment_node)
    graph.add_node("cob_strategist", cob_strategist_node)
    graph.add_node("financial_critic", financial_critic_node)
    graph.add_node("generate_outputs", _placeholder_generate_outputs_node)
    graph.add_node("compliance_reviewer", _placeholder_compliance_reviewer_node)
    graph.add_node("finalize_artifacts", _placeholder_finalize_artifacts_node)

    graph.set_entry_point("extract_documents")
    graph.add_edge("extract_documents", "coding_validator")

    # Loop 1: Clinical Coding Reflection
    graph.add_conditional_edges(
        "coding_validator",
        route_after_coding_validator,
        {
            "clinical_code_enrichment": "clinical_code_enrichment",
            "cob_strategist": "cob_strategist",
        },
    )
    graph.add_edge("clinical_code_enrichment", "coding_validator")

    # Loop 2: Financial Critic Reflection
    graph.add_edge("cob_strategist", "financial_critic")
    graph.add_conditional_edges(
        "financial_critic",
        route_after_financial_critic,
        {
            "cob_strategist": "cob_strategist",
            "generate_outputs": "generate_outputs",
        },
    )

    # Loop 3: Compliance Reviewer Reflection
    graph.add_edge("generate_outputs", "compliance_reviewer")
    graph.add_conditional_edges(
        "compliance_reviewer",
        _placeholder_route_after_compliance,
        {
            "generate_outputs": "generate_outputs",
            "finalize_artifacts": "finalize_artifacts",
        },
    )
    graph.add_edge("finalize_artifacts", END)

    return graph.compile()


def export_mermaid_diagram(output_path: Optional[str | Path] = None) -> str:
    """Export the compiled LangGraph topology as a Mermaid flowchart string."""
    compiled = build_workflow_graph()
    mermaid = compiled.get_graph().draw_mermaid()
    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(mermaid, encoding="utf-8")
    return mermaid


def run_duco_workflow(
    input_dir: str | Path = "data/inputs",
    output_dir: str | Path = "outputs",
    use_mock_extraction: Optional[bool] = None,
    custom_files: Optional[dict[str, str]] = None,
    max_iterations: int = 3,
    inject_cob_fault: Optional[str] = None,
    inject_compliance_fault: Optional[str] = None,
    skip_audio: bool = False,
    allow_offline_audio_fallback: bool = False,
) -> dict[str, Any]:
    """Execute the full stateful cyclic LangGraph DuCO-Agent workflow."""
    compiled = build_workflow_graph()
    initial_state: AgentState = {
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "custom_files": custom_files or {},
        "max_iterations": max_iterations,
        "execution_trace": [],
        "skip_audio": skip_audio,
        "allow_offline_audio_fallback": allow_offline_audio_fallback,
    }
    if use_mock_extraction is not None:
        initial_state["use_mock_extraction"] = use_mock_extraction
    if inject_cob_fault is not None:
        initial_state["inject_cob_fault"] = inject_cob_fault
    if inject_compliance_fault is not None:
        initial_state["inject_compliance_fault"] = inject_compliance_fault

    return compiled.invoke(initial_state)
