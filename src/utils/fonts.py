"""Font discovery and Rupee (U+20B9) glyph verification for Pillow & ReportLab."""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Optional

from PIL import ImageFont

RUPEE_CODEPOINT = 0x20B9


def _matplotlib_font_dir() -> Optional[Path]:
    """Return matplotlib's bundled TTF directory if installed."""
    try:
        import matplotlib

        candidate = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        if candidate.is_dir():
            return candidate
    except Exception:
        return None
    return None


def font_supports_codepoint(font_path: str | Path, codepoint: int = RUPEE_CODEPOINT) -> bool:
    """Inspect a TrueType/OpenType font's cmap table for a Unicode codepoint."""
    path = Path(font_path)
    if not path.is_file():
        return False
    try:
        data = path.read_bytes()
        if len(data) < 12:
            return False
        num_tables = struct.unpack(">H", data[4:6])[0]
        cmap_offset = None
        for idx in range(num_tables):
            rec_start = 12 + idx * 16
            if rec_start + 16 > len(data):
                break
            tag = data[rec_start : rec_start + 4]
            if tag == b"cmap":
                cmap_offset = struct.unpack(">I", data[rec_start + 8 : rec_start + 12])[0]
                break
        if cmap_offset is None or cmap_offset + 4 > len(data):
            return False

        num_subtables = struct.unpack(">H", data[cmap_offset + 2 : cmap_offset + 4])[0]
        for idx in range(num_subtables):
            sub_rec = cmap_offset + 4 + idx * 8
            if sub_rec + 8 > len(data):
                break
            platform_id, _encoding_id, rel_offset = struct.unpack(
                ">HHI", data[sub_rec : sub_rec + 8]
            )
            sub_start = cmap_offset + rel_offset
            if sub_start + 4 > len(data) or platform_id not in (0, 3):
                continue
            fmt = struct.unpack(">H", data[sub_start : sub_start + 2])[0]
            if fmt == 4:
                seg_count_x2 = struct.unpack(">H", data[sub_start + 6 : sub_start + 8])[0]
                seg_count = seg_count_x2 // 2
                end_off = sub_start + 14
                start_off = end_off + seg_count_x2 + 2
                id_delta_off = start_off + seg_count_x2
                id_range_off = id_delta_off + seg_count_x2
                for seg in range(seg_count):
                    end_code = struct.unpack(">H", data[end_off + 2 * seg : end_off + 2 * seg + 2])[0]
                    start_code = struct.unpack(
                        ">H", data[start_off + 2 * seg : start_off + 2 * seg + 2]
                    )[0]
                    if start_code <= codepoint <= end_code:
                        range_offset = struct.unpack(
                            ">H", data[id_range_off + 2 * seg : id_range_off + 2 * seg + 2]
                        )[0]
                        if range_offset == 0:
                            return True
                        glyph_addr = (
                            id_range_off
                            + 2 * seg
                            + range_offset
                            + 2 * (codepoint - start_code)
                        )
                        if glyph_addr + 2 <= len(data):
                            glyph_id = struct.unpack(">H", data[glyph_addr : glyph_addr + 2])[0]
                            return glyph_id != 0
            elif fmt == 12:
                num_groups = struct.unpack(">I", data[sub_start + 12 : sub_start + 16])[0]
                grp_start = sub_start + 16
                for grp in range(num_groups):
                    rec = grp_start + grp * 12
                    if rec + 12 > len(data):
                        break
                    start_char, end_char, _ = struct.unpack(">III", data[rec : rec + 12])
                    if start_char <= codepoint <= end_char:
                        return True
    except Exception:
        return False
    return False


def font_supports_rupee(font_path: str | Path) -> bool:
    """Return True if the TTF font contains the Indian Rupee sign (U+20B9)."""
    return font_supports_codepoint(font_path, RUPEE_CODEPOINT)


def _candidate_paths(style: str) -> list[Path]:
    """Return ordered TTF candidate paths for a given font style."""
    mpl_dir = _matplotlib_font_dir()
    mpl_candidates: dict[str, list[Path]] = {}
    if mpl_dir is not None:
        mpl_candidates = {
            "regular": [mpl_dir / "DejaVuSans.ttf"],
            "bold": [mpl_dir / "DejaVuSans-Bold.ttf"],
            "italic": [mpl_dir / "DejaVuSans-Oblique.ttf"],
            "mono": [mpl_dir / "DejaVuSansMono.ttf"],
            "handwriting": [mpl_dir / "DejaVuSans-Oblique.ttf"],
        }

    system_candidates: dict[str, list[str]] = {
        "regular": [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial Unicode.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ],
        "bold": [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "italic": [
            "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
        ],
        "mono": [
            "/System/Library/Fonts/Supplemental/Courier New.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        ],
        "handwriting": [
            "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf",
            "/System/Library/Fonts/Supplemental/ChalkboardSE.ttc",
            "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        ],
    }

    ordered: list[Path] = []
    # Prefer matplotlib's DejaVuSans for guaranteed U+20B9 support across macOS & Linux
    # except for handwriting where Bradley Hand Bold provides realistic ink strokes.
    if style == "handwriting":
        ordered.extend(Path(p) for p in system_candidates.get(style, []))
        ordered.extend(mpl_candidates.get(style, []))
    else:
        ordered.extend(mpl_candidates.get(style, []))
        ordered.extend(Path(p) for p in system_candidates.get(style, []))
    return ordered


def resolve_font_path(style: str = "regular", require_rupee: bool = True) -> Optional[Path]:
    """Find the best available TTF file for the requested style."""
    candidates = _candidate_paths(style)
    if require_rupee:
        for path in candidates:
            if path.is_file() and font_supports_rupee(path):
                return path
    for path in candidates:
        if path.is_file():
            return path
    return None


def get_pil_font(style: str = "regular", size: int = 24) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load a Pillow FreeType font with graceful fallback."""
    require_rupee = style != "handwriting"
    font_path = resolve_font_path(style=style, require_rupee=require_rupee)
    if font_path is not None:
        try:
            return ImageFont.truetype(str(font_path), size=size)
        except Exception:
            pass
    fallback = resolve_font_path(style="regular", require_rupee=False)
    if fallback is not None:
        try:
            return ImageFont.truetype(str(fallback), size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def register_reportlab_fonts() -> tuple[str, str, str, bool]:
    """Register TTF fonts in ReportLab with U+20B9 Rupee support when available."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    reg_path = resolve_font_path("regular", require_rupee=True)
    bold_path = resolve_font_path("bold", require_rupee=True) or reg_path
    italic_path = resolve_font_path("italic", require_rupee=True) or reg_path

    if reg_path is None:
        return ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)

    try:
        if "DuCORegular" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DuCORegular", str(reg_path)))
        if bold_path and "DuCOBold" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DuCOBold", str(bold_path)))
        if italic_path and "DuCOItalic" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DuCOItalic", str(italic_path)))
        return ("DuCORegular", "DuCOBold", "DuCOItalic", True)
    except Exception:
        return ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)
