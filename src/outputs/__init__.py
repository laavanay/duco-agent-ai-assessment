"""Multi-modal output generators (Sankey visuals, Pre-Auth PDFs, Audio Briefing)."""

from src.outputs.audio_briefing import draft_audio_briefing, synthesize_audio_briefing
from src.outputs.cost_flow_visual import (
    build_sankey_figure,
    generate_cost_flow_visuals,
    generate_savings_comparison_chart,
)
from src.outputs.preauth_generator import (
    draft_all_letters,
    render_all_letter_pdfs,
    render_letter_pdf,
)

__all__ = [
    "build_sankey_figure",
    "draft_all_letters",
    "draft_audio_briefing",
    "generate_cost_flow_visuals",
    "generate_savings_comparison_chart",
    "render_all_letter_pdfs",
    "render_letter_pdf",
    "synthesize_audio_briefing",
]
