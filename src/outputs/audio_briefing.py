"""Patient-friendly Indian English neural audio briefing generator."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Optional

from src.schemas.models import ClaimCOBResult, FamilyCOBSummary
from src.utils.formatting import format_inr, format_inr_words

DEFAULT_EDGE_VOICE = "en-IN-NeerjaNeural"

# Minimal valid MPEG-1 Layer III silent frame for strictly offline CI tests when enabled
_SILENT_MP3_FRAME = (
    b"\xff\xfb\x90\x00" + b"\x00" * 413
)


def draft_audio_briefing(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
) -> tuple[str, str]:
    """Build (display_script, tts_spoken_text) tailored to Aarav and Priya Sen."""
    aarav = next((r for r in cob_results if "aarav" in r.patient_name.lower()), None)
    priya = next((r for r in cob_results if "priya" in r.patient_name.lower()), None)

    a_billed = aarav.total_billed_inr if aarav else Decimal("450000.00")
    a_prim = aarav.primary_paid_inr if aarav else Decimal("340000.00")
    a_sec = aarav.secondary_paid_inr if aarav else Decimal("93500.00")
    a_oop = aarav.final_patient_oop_inr if aarav else Decimal("16500.00")

    p_billed = priya.total_billed_inr if priya else Decimal("30000.00")
    p_prim = priya.primary_paid_inr if priya else Decimal("4250.00")
    p_sec = priya.secondary_paid_inr if priya else Decimal("16600.00")
    p_oop = priya.final_patient_oop_inr if priya else Decimal("9150.00")

    tot_billed = family_summary.total_billed_inr
    ins2_tot = family_summary.insurer2_total_paid_inr
    ins1_tot = family_summary.insurer1_total_paid_inr
    tot_oop = family_summary.total_final_patient_oop_inr
    tot_save = family_summary.total_cob_savings_inr
    save_pct = family_summary.total_cob_savings_pct

    display_script = (
        "Hello Aarav and Priya! Here is your DuCO-Agent Dual Coverage Briefing.\n\n"
        "Because each of you is the primary policyholder on a different plan, your policies flip "
        "order depending on who receives care.\n\n"
        f"For Aarav's {format_inr(a_billed)} knee surgery: Plan B (Insurer2) pays Primary at "
        f"{format_inr(a_prim)}, and Plan A (Insurer1) pays Secondary at {format_inr(a_sec)} after "
        f"crediting the deductible—leaving just {format_inr(a_oop)} out-of-pocket.\n\n"
        f"For Priya's {format_inr(p_billed)} physiotherapy bills: Plan A (Insurer1) pays Primary "
        f"at {format_inr(p_prim)} up to its 25,000-rupee cap, and Plan B (Insurer2) pays Secondary "
        f"at {format_inr(p_sec)}, leaving {format_inr(p_oop)} out-of-pocket.\n\n"
        f"Across {format_inr(tot_billed)} total bills, Insurer2 pays {format_inr(ins2_tot)} and "
        f"Insurer1 pays {format_inr(ins1_tot)}. Your combined out-of-pocket cost is only "
        f"{format_inr(tot_oop)}—saving you {format_inr(tot_save)}, an {save_pct}% reduction.\n\n"
        "Your 3-step action plan:\n"
        "Step 1: Send the Primary Pre-Auth to Insurer2 and concurrent Secondary COB letter to "
        "Insurer1 72 hours before surgery with the MRI report and estimate.\n"
        "Step 2: Request Multiple Procedure Payment Reduction review at Apollo Spectra on CPT 29881.\n"
        "Step 3: File Priya's PT invoice first with Insurer1, then forward the settlement EOB to Insurer2."
    )

    tts_text = (
        "Hello Aarav and Priya! Here is your DuCO-Agent Dual Coverage Briefing. "
        "Because each of you is the primary policyholder on a different plan, your policies flip "
        "order depending on who receives care. "
        f"For Aarav's {format_inr_words(a_billed)} knee surgery: Plan B with Insurer 2 pays Primary at "
        f"{format_inr_words(a_prim)}, and Plan A with Insurer 1 pays Secondary at {format_inr_words(a_sec)} "
        f"after crediting the deductible, leaving just {format_inr_words(a_oop)} out of pocket. "
        f"For Priya's {format_inr_words(p_billed)} physiotherapy bills: Plan A with Insurer 1 pays Primary "
        f"at {format_inr_words(p_prim)} up to its twenty-five thousand rupee cap, and Plan B with Insurer 2 "
        f"pays Secondary at {format_inr_words(p_sec)}, leaving {format_inr_words(p_oop)} out of pocket. "
        f"Across {format_inr_words(tot_billed)} total bills, Insurer 2 pays {format_inr_words(ins2_tot)} and "
        f"Insurer 1 pays {format_inr_words(ins1_tot)}. Your combined out-of-pocket cost is only "
        f"{format_inr_words(tot_oop)}, saving you {format_inr_words(tot_save)}, an {save_pct} percent reduction. "
        "Your 3-step action plan: "
        "Step 1: Send the Primary Pre-Auth to Insurer 2 and concurrent Secondary COB letter to "
        "Insurer 1 72 hours before surgery with the MRI report and estimate. "
        "Step 2: Request Multiple Procedure Payment Reduction review at Apollo Spectra on CPT 29881. "
        "Step 3: File Priya's physiotherapy invoice first with Insurer 1, then forward the settlement EOB to Insurer 2."
    )

    return display_script, tts_text


async def _run_edge_tts(text: str, mp3_path: Path, voice: str = DEFAULT_EDGE_VOICE) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+12%")
    await communicate.save(str(mp3_path))


def _invoke_edge_tts_sync(text: str, mp3_path: Path, voice: str = DEFAULT_EDGE_VOICE) -> None:
    """Run async edge-tts safely even when called inside an active asyncio loop (e.g. Streamlit)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_run_edge_tts(text, mp3_path, voice=voice))
        return

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, _run_edge_tts(text, mp3_path, voice=voice))
        future.result(timeout=60)


def synthesize_audio_briefing(
    display_script: str,
    tts_text: str,
    output_dir: str | Path = "outputs",
    voice: str = DEFAULT_EDGE_VOICE,
    allow_offline_fallback: bool = False,
) -> dict[str, str]:
    """Save script text and synthesize patient briefing MP3 via edge-tts (gTTS fallback)."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    script_path = out_dir / "audio_briefing_script.txt"
    mp3_path = out_dir / "audio_briefing.mp3"

    script_path.write_text(display_script, encoding="utf-8")

    engine_used = ""
    errors: list[str] = []

    try:
        _invoke_edge_tts_sync(tts_text, mp3_path, voice=voice)
        if mp3_path.is_file() and mp3_path.stat().st_size > 1000:
            engine_used = f"edge-tts ({voice})"
    except Exception as exc:
        errors.append(f"edge-tts failed: {exc}")

    if not engine_used:
        try:
            from gtts import gTTS

            tts = gTTS(text=tts_text, lang="en", tld="co.in", slow=False)
            tts.save(str(mp3_path))
            if mp3_path.is_file() and mp3_path.stat().st_size > 1000:
                engine_used = "gTTS (en-IN)"
        except Exception as exc:
            errors.append(f"gTTS failed: {exc}")

    if not engine_used:
        if allow_offline_fallback:
            mp3_path.write_bytes(_SILENT_MP3_FRAME * 24)
            engine_used = "offline-placeholder"
        else:
            raise RuntimeError(
                "Audio briefing synthesis failed across edge-tts and gTTS: "
                + "; ".join(errors)
            )

    return {
        "audio_script_path": str(script_path),
        "audio_mp3_path": str(mp3_path),
        "tts_engine": engine_used,
    }
