"""Deterministic mock multimodal input generator for DuCO-Agent."""

from src.mock_data.generate_inputs import (
    FORBIDDEN_PRIYA_CODE_TOKENS,
    USER_QUERY_TRANSCRIPT,
    generate_aarav_mri_pdf,
    generate_all_inputs,
    generate_priya_pt_invoice,
    generate_surgeon_estimate_jpg,
    generate_user_query_txt,
)

__all__ = [
    "FORBIDDEN_PRIYA_CODE_TOKENS",
    "USER_QUERY_TRANSCRIPT",
    "generate_aarav_mri_pdf",
    "generate_all_inputs",
    "generate_priya_pt_invoice",
    "generate_surgeon_estimate_jpg",
    "generate_user_query_txt",
]
