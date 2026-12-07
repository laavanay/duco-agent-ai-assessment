"""Generate realistic multimodal sample inputs into data/inputs/."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.utils.fonts import get_pil_font, register_reportlab_fonts

FORBIDDEN_PRIYA_CODE_TOKENS: tuple[str, ...] = ("ICD", "CPT", "M54", "97161", "97110")

USER_QUERY_TRANSCRIPT = (
    "Hi DuCO-Agent, I need to get my knee operated on soon, and Priya has some "
    "physical therapy bills lying around. We have Insurer1 (Plan A) and Insurer2 "
    "(Plan B). Can you help us figure out which plan pays first for my surgery "
    "and her bills? How much will we actually have to pay out of our own pocket? "
    "Also, we need the pre-auth letters generated for both insurers so we don't "
    "end up with a claim rejection. Please help!"
)


def _assert_no_forbidden_codes(strings: Iterable[str]) -> None:
    """Verify no ICD-10 or CPT code tokens appear on Priya's invoice text."""
    for text in strings:
        upper = text.upper()
        for token in FORBIDDEN_PRIYA_CODE_TOKENS:
            if token in upper:
                raise ValueError(
                    f"Forbidden code token {token!r} found in Priya invoice text: {text!r}"
                )


def _add_crumpled_paper_texture(
    width: int,
    height: int,
    seed: int = 42,
    base_rgb: tuple[int, int, int] = (249, 246, 238),
) -> Image.Image:
    """Create a realistic crumpled-paper canvas with subtle folds and scanner grain."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)

    # Low-frequency paper undulation + soft vignette
    nx = (xx / width) - 0.5
    ny = (yy / height) - 0.5
    undulation = (
        6.0 * np.sin(xx * 0.011 + yy * 0.007)
        + 4.5 * np.cos(xx * 0.005 - yy * 0.013)
        - 16.0 * (nx * nx + ny * ny)
    )

    # Diagonal crease shadows mimicking folded/crumpled invoice paper
    creases = np.zeros((height, width), dtype=np.float32)
    crease_specs = [
        (0.28, -0.18, 0.34, 18.0, 11.0),
        (0.12, 0.24, 0.62, 14.0, 9.5),
        (-0.22, 0.16, 0.48, 12.0, 8.0),
        (0.42, 0.08, 0.78, 16.0, 10.0),
    ]
    for slope_x, slope_y, offset, span, strength in crease_specs:
        dist = ((xx / width) * slope_x + (yy / height) * slope_y - offset) * height
        creases -= strength * np.exp(-(dist ** 2) / (2.0 * span * span))
        creases += (strength * 0.45) * np.exp(-((dist - span * 0.9) ** 2) / (2.0 * span * span))

    grain = rng.normal(0.0, 2.8, size=(height, width)).astype(np.float32)
    delta = undulation + creases + grain

    arr = np.zeros((height, width, 3), dtype=np.uint8)
    for ch in range(3):
        channel = np.clip(base_rgb[ch] + delta, 200, 255).astype(np.uint8)
        arr[:, :, ch] = channel
    return Image.fromarray(arr, mode="RGB")


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font,
    max_width: int,
) -> list[str]:
    """Word-wrap text to fit within max_width pixels."""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def generate_priya_pt_invoice(output_path: Path) -> Path:
    """Render Priya's skewed, crumpled physiotherapy invoice without ICD/CPT codes."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1240, 1754
    paper = _add_crumpled_paper_texture(w, h, seed=42)
    draw = ImageDraw.Draw(paper)

    f_title = get_pil_font("bold", 38)
    f_sub = get_pil_font("regular", 21)
    f_h2 = get_pil_font("bold", 25)
    f_body = get_pil_font("regular", 22)
    f_body_bold = get_pil_font("bold", 22)
    f_small = get_pil_font("regular", 19)
    f_hand = get_pil_font("handwriting", 29)
    f_hand_hdr = get_pil_font("bold", 21)
    f_stamp = get_pil_font("bold", 28)

    ink_dark = (26, 32, 44)
    ink_muted = (74, 85, 104)
    accent_teal = (15, 92, 99)
    rule_color = (165, 174, 184)
    blue_ink = (26, 62, 122)

    lines_info = [
        ("09 Nov 2026", "Initial Physiotherapy Evaluation & Posture Assessment", "₹5,000"),
        ("12 Nov 2026", "Therapeutic Exercise Session #1 (Core & Lumbar Stabilization)", "₹5,000"),
        ("16 Nov 2026", "Therapeutic Exercise Session #2 (Lumbar Mobility & Stretching)", "₹5,000"),
        ("19 Nov 2026", "Therapeutic Exercise Session #3 (McKenzie Extension Protocol)", "₹5,000"),
        ("23 Nov 2026", "Therapeutic Exercise Session #4 (Strength & Ergonomic Training)", "₹5,000"),
        ("26 Nov 2026", "Therapeutic Exercise Session #5 (Functional Rehab & Home Program)", "₹5,000"),
    ]
    handwritten_note = (
        "Patient reports chronic lower back stiffness; PT evaluation + 5x therapeutic "
        "exercises done. Pending insurance submission."
    )
    rendered_strings = [
        "SpineCare Physiotherapy Clinic",
        "Bandra West, Mumbai - 400050 | Reg. No. MH/PT/2018/4419",
        "OUTPATIENT PHYSIOTHERAPY TAX INVOICE",
        "Invoice No: SC-2026-1142",
        "Date: 28 Nov 2026",
        "Patient: Priya Sen (32/F)",
        "Presenting Complaint: Chronic Lower Back Pain (Lumbar Stiffness)",
        handwritten_note,
        "BALANCE DUE - UNPAID",
    ] + [item for row in lines_info for item in row]
    _assert_no_forbidden_codes(rendered_strings)

    margin = 84
    # Outer invoice border
    draw.rectangle([margin - 18, 66, w - margin + 18, h - 76], outline=(185, 189, 194), width=2)

    # Clinic Header
    draw.rectangle([margin, 88, w - margin, 224], fill=(238, 244, 245), outline=accent_teal, width=2)
    draw.text((margin + 24, 106), "SpineCare Physiotherapy Clinic", font=f_title, fill=accent_teal)
    draw.text(
        (margin + 24, 154),
        "Shop 4, Pali Hill Road, Bandra West, Mumbai - 400050 | Tel: +91 22 2640 8821",
        font=f_sub,
        fill=ink_muted,
    )
    draw.text(
        (margin + 24, 184),
        "Clinic Reg. No.: MH/PT/2018/4419  |  Attending Physiotherapist: Dr. Rohan Joshi, BPT, MPT",
        font=f_small,
        fill=ink_muted,
    )

    # Title bar
    draw.text((margin, 250), "OUTPATIENT PHYSIOTHERAPY INVOICE / BILL", font=f_h2, fill=ink_dark)
    draw.line([(margin, 286), (w - margin, 286)], fill=accent_teal, width=3)

    # Metadata grid
    draw.text((margin, 306), "Invoice No: SC-2026-1142", font=f_body_bold, fill=ink_dark)
    draw.text((w - margin - 270, 306), "Bill Date: 28 Nov 2026", font=f_body_bold, fill=ink_dark)
    draw.text((margin, 344), "Patient Name: Priya Sen", font=f_body, fill=ink_dark)
    draw.text((w - margin - 270, 344), "Age / Sex: 32 Years / Female", font=f_body, fill=ink_dark)
    draw.text(
        (margin, 382),
        "Presenting Complaint: Chronic Lower Back Pain (Lumbar Stiffness)",
        font=f_body,
        fill=ink_dark,
    )
    draw.text(
        (margin, 418),
        "Visit Type: Outpatient (OPD) Rehabilitation   |   Payment Status: Unpaid",
        font=f_small,
        fill=ink_muted,
    )

    # Itemized Table
    tbl_top = 468
    col_x = [margin, margin + 170, w - margin - 205, w - margin]
    row_h = 66
    draw.rectangle([col_x[0], tbl_top, col_x[-1], tbl_top + 52], fill=accent_teal)
    draw.text((col_x[0] + 14, tbl_top + 13), "Date", font=f_body_bold, fill=(255, 255, 255))
    draw.text((col_x[1] + 14, tbl_top + 13), "Physiotherapy Service Description", font=f_body_bold, fill=(255, 255, 255))
    draw.text((col_x[2] + 16, tbl_top + 13), "Charges (INR)", font=f_body_bold, fill=(255, 255, 255))

    y = tbl_top + 52
    for idx, (svc_date, desc, amt) in enumerate(lines_info):
        fill_bg = (244, 245, 241) if idx % 2 == 1 else (251, 249, 243)
        draw.rectangle([col_x[0], y, col_x[-1], y + row_h], fill=fill_bg, outline=rule_color, width=1)
        draw.line([(col_x[1], y), (col_x[1], y + row_h)], fill=rule_color, width=1)
        draw.line([(col_x[2], y), (col_x[2], y + row_h)], fill=rule_color, width=1)
        draw.text((col_x[0] + 14, y + 20), svc_date, font=f_body, fill=ink_dark)
        draw.text((col_x[1] + 14, y + 20), desc, font=f_small, fill=ink_dark)
        bbox = draw.textbbox((0, 0), amt, font=f_body_bold)
        amt_w = bbox[2] - bbox[0]
        draw.text((col_x[3] - amt_w - 20, y + 20), amt, font=f_body_bold, fill=ink_dark)
        y += row_h

    # Summary Totals Box
    y += 18
    box_left = w - margin - 480
    draw.rectangle([box_left, y, w - margin, y + 150], fill=(242, 244, 240), outline=ink_dark, width=2)
    totals = [
        ("Subtotal (6 OPD Sessions):", "₹30,000", False),
        ("Amount Paid by Patient:", "₹0", False),
        ("Balance Due (Unpaid):", "₹30,000", True),
    ]
    ty = y + 18
    for label, val, is_bold in totals:
        fnt = f_body_bold if is_bold else f_body
        col = (165, 28, 28) if is_bold else ink_dark
        draw.text((box_left + 18, ty), label, font=fnt, fill=col)
        vb = draw.textbbox((0, 0), val, font=fnt)
        draw.text((w - margin - (vb[2] - vb[0]) - 18, ty), val, font=fnt, fill=col)
        ty += 44

    # Handwritten Clinic Notes Box
    notes_top = y + 182
    draw.rectangle(
        [margin, notes_top, w - margin, notes_top + 285],
        fill=(248, 246, 236),
        outline=(150, 160, 175),
        width=2,
    )
    draw.text(
        (margin + 20, notes_top + 16),
        "Clinic Billing & Clinical Notes (Handwritten):",
        font=f_hand_hdr,
        fill=ink_muted,
    )
    wrapped = _wrap_text(draw, handwritten_note, f_hand, max_width=(w - 2 * margin - 44))
    ny = notes_top + 58
    for line in wrapped:
        draw.text((margin + 24, ny), line, font=f_hand, fill=blue_ink)
        ny += 44

    # Handwritten pen signature scribble
    sig_pts = [
        (w - margin - 260, notes_top + 230),
        (w - margin - 235, notes_top + 209),
        (w - margin - 210, notes_top + 237),
        (w - margin - 180, notes_top + 205),
        (w - margin - 145, notes_top + 233),
        (w - margin - 95, notes_top + 221),
    ]
    draw.line(sig_pts, fill=blue_ink, width=3)
    draw.text(
        (w - margin - 270, notes_top + 244),
        "Dr. Rohan Joshi (Physiotherapist)",
        font=f_small,
        fill=ink_muted,
    )

    # Red Stamp overlay ("BALANCE DUE - UNPAID")
    stamp_img = Image.new("RGBA", (420, 110), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp_img)
    sd.rectangle([6, 6, 412, 102], outline=(185, 32, 32, 210), width=5)
    sd.rectangle([14, 14, 404, 94], outline=(185, 32, 32, 160), width=2)
    sd.text((34, 36), "BALANCE DUE - UNPAID", font=f_stamp, fill=(185, 32, 32, 215))
    stamp_rot = stamp_img.rotate(11, expand=True, resample=Image.Resampling.BICUBIC)
    paper_rgba = paper.convert("RGBA")
    paper_rgba.alpha_composite(stamp_rot, dest=(margin + 18, y + 6))

    # Circular clinic seal positioned cleanly below the notes box
    seal = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
    seald = ImageDraw.Draw(seal)
    seald.ellipse([10, 10, 210, 210], outline=(24, 90, 96, 155), width=4)
    seald.ellipse([22, 22, 198, 198], outline=(24, 90, 96, 130), width=2)
    seald.text((52, 82), "SPINECARE", font=f_small, fill=(24, 90, 96, 165))
    seald.text((64, 112), "MUMBAI", font=f_small, fill=(24, 90, 96, 165))
    seal_rot = seal.rotate(-14, expand=True, resample=Image.Resampling.BICUBIC)
    paper_rgba.alpha_composite(seal_rot, dest=(margin + 40, notes_top + 295))

    # Slight rotation on a neutral scanner bed background
    final_rgb = paper_rgba.convert("RGB").rotate(
        -1.8, expand=False, fillcolor=(220, 222, 226), resample=Image.Resampling.BICUBIC
    )
    final_rgb = final_rgb.filter(ImageFilter.GaussianBlur(radius=0.3))
    final_rgb.save(output_path, format="PNG")
    return output_path


def generate_aarav_mri_pdf(output_path: Path) -> Path:
    """Create a realistic clinical MRI Knee Radiology Report PDF for Aarav Sen."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    reg_font, bold_font, italic_font, _ = register_reportlab_fonts()

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="MRI Right Knee Radiology Report - Aarav Sen",
    )

    styles = getSampleStyleSheet()
    s_hdr = ParagraphStyle(
        "HospitalHeader",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=15,
        leading=18,
        textColor=colors.white,
    )
    s_subhdr = ParagraphStyle(
        "HospitalSub",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#D9E8EE"),
    )
    s_sec = ParagraphStyle(
        "SecHeading",
        parent=styles["Normal"],
        fontName=bold_font,
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#0F2942"),
        spaceBefore=6,
        spaceAfter=3,
    )
    s_body = ParagraphStyle(
        "BodyTextDuCO",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#1F2937"),
    )
    s_bold = ParagraphStyle(
        "BodyBoldDuCO",
        parent=s_body,
        fontName=bold_font,
    )
    s_italic = ParagraphStyle(
        "BodyItalicDuCO",
        parent=s_body,
        fontName=italic_font,
        fontSize=8.8,
        textColor=colors.HexColor("#4B5563"),
    )

    story = []

    banner = Table(
        [
            [
                Paragraph("KOKILABEN DIAGNOSTICS, MUMBAI", s_hdr),
            ],
            [
                Paragraph(
                    "Department of Musculoskeletal Radiology & Imaging | Andheri West, Mumbai - 400053 | NABL Accredited",
                    s_subhdr,
                )
            ],
        ],
        colWidths=[174 * mm],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F2942")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (0, 0), 9),
                ("BOTTOMPADDING", (0, 1), (0, 1), 9),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 5 * mm))

    meta_rows = [
        [
            Paragraph("<b>Patient Name:</b> Aarav Sen", s_body),
            Paragraph("<b>Report ID:</b> KD-MRI-2026-90412", s_body),
        ],
        [
            Paragraph("<b>Age / Gender:</b> 34 Years / Male", s_body),
            Paragraph("<b>Study Date:</b> 02 Dec 2026", s_body),
        ],
        [
            Paragraph("<b>Referring Consultant:</b> Dr. Vikram Deshmukh, MS (Ortho)", s_body),
            Paragraph("<b>Modality:</b> 3.0 Tesla MRI — Right Knee", s_body),
        ],
    ]
    meta_tbl = Table(meta_rows, colWidths=[87 * mm, 87 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F4F7FA")),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("CLINICAL INDICATION", s_sec))
    story.append(
        Paragraph(
            "Acute twisting injury to the right knee sustained during badminton 10 days ago, "
            "presenting with recurrent giving-way instability, medial joint-line tenderness, and "
            "intermittent mechanical locking.",
            s_body,
        )
    )

    story.append(Paragraph("IMAGING TECHNIQUE", s_sec))
    story.append(
        Paragraph(
            "Multiplanar, multiecho proton density fat-suppressed (PD-FS), T1-weighted, and T2-weighted "
            "sequences of the right knee were acquired on a 3.0T scanner without intravenous contrast.",
            s_body,
        )
    )

    story.append(Paragraph("RADIOLOGICAL FINDINGS", s_sec))
    findings = [
        "<b>Cruciate Ligaments:</b> There is complete discontinuity and disruption of the mid-substance fibers of the anterior cruciate ligament (ACL) with abnormal fluid signal intensity and laxity, consistent with a full-thickness tear. Minimal anterior tibial translation (4.5 mm) is noted. Posterior cruciate ligament (PCL) is intact.",
        "<b>Menisci:</b> The medial meniscus demonstrates a displaced longitudinal bucket-handle tear involving the body and posterior horn, with a flipped meniscal fragment displaced anteriorly into the intercondylar notch ('double PCL' sign). Lateral meniscus is intact without tear.",
        "<b>Collateral Ligaments & Extensor Mechanism:</b> Medial and lateral collateral ligament complexes, patellar tendon, and quadriceps tendon appear intact.",
        "<b>Bone Marrow & Cartilage:</b> Pivot-shift bone marrow contusion is seen along the lateral femoral condyle and posterolateral tibial plateau. Articular cartilage surfaces are otherwise preserved.",
        "<b>Joint Space:</b> Moderate supra-patellar joint effusion is present without loose osseous bodies.",
    ]
    for item in findings:
        story.append(Paragraph(f"&bull; {item}", s_body))
        story.append(Spacer(1, 1.5 * mm))

    story.append(Spacer(1, 2 * mm))
    impression_box = Table(
        [
            [Paragraph("IMPRESSION", s_sec)],
            [
                Paragraph(
                    "1. <b>Complete tear of the anterior cruciate ligament (ACL)</b> of the right knee "
                    "with mild anterior tibial translation.<br/>"
                    "2. <b>Bucket-handle medial meniscus tear</b> with displaced meniscal flap into the "
                    "intercondylar notch.<br/>"
                    "3. Moderate knee joint effusion and lateral compartment pivot-shift bone contusion.",
                    s_body,
                )
            ],
            [
                Paragraph(
                    "<b>Recommendation:</b> Prompt orthopedic surgical consultation is advised for "
                    "arthroscopically aided ACL reconstruction and arthroscopic medial meniscal surgery.",
                    s_bold,
                )
            ],
        ],
        colWidths=[174 * mm],
    )
    impression_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EDF7F6")),
                ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#0D9488")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(impression_box)
    story.append(Spacer(1, 7 * mm))

    sig_tbl = Table(
        [
            [
                Paragraph(
                    "<i>Electronically Verified Report — Valid for Insurance Pre-Authorization</i>",
                    s_italic,
                ),
                Paragraph(
                    "<b>Dr. Meera Kulkarni, MD (Radiodiagnosis)</b><br/>"
                    "Senior Musculoskeletal Radiologist | MMC Reg. 2011/04/1892",
                    s_body,
                ),
            ]
        ],
        colWidths=[92 * mm, 82 * mm],
    )
    sig_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(sig_tbl)

    doc.build(story)
    return output_path


def generate_surgeon_estimate_jpg(output_path: Path) -> Path:
    """Render photographed hospital billing estimate sheet for Aarav's knee surgery."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1300, 1680
    rng = np.random.default_rng(108)

    # Warm wood/desk border around the photographed hospital sheet
    desk = np.zeros((h, w, 3), dtype=np.uint8)
    desk[:, :, 0] = 204
    desk[:, :, 1] = 196
    desk[:, :, 2] = 185
    desk = np.clip(desk.astype(np.float32) + rng.normal(0, 3.0, size=(h, w, 3)), 0, 255).astype(np.uint8)
    canvas = Image.fromarray(desk, mode="RGB")

    pw, ph = 1160, 1520
    sheet = Image.new("RGB", (pw, ph), (252, 252, 250))
    # Subtle uneven indoor camera lighting gradient
    yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
    light = 1.0 - 0.06 * (((xx / pw) - 0.35) ** 2 + ((yy / ph) - 0.3) ** 2) * 3.0
    noise = rng.normal(0.0, 2.0, size=(ph, pw)).astype(np.float32)
    arr = np.array(sheet, dtype=np.float32)
    for c in range(3):
        arr[:, :, c] = np.clip(arr[:, :, c] * light + noise, 210, 255)
    sheet = Image.fromarray(arr.astype(np.uint8), mode="RGB")

    draw = ImageDraw.Draw(sheet)
    f_title = get_pil_font("bold", 36)
    f_sub = get_pil_font("regular", 20)
    f_h2 = get_pil_font("bold", 25)
    f_body = get_pil_font("regular", 22)
    f_body_bold = get_pil_font("bold", 22)
    f_small = get_pil_font("regular", 18)

    navy = (15, 41, 66)
    teal = (13, 148, 136)
    ink = (28, 35, 45)
    muted = (82, 92, 106)
    border = (180, 190, 200)

    pad = 64
    # Hospital Header Banner
    draw.rectangle([pad, 52, pw - pad, 188], fill=navy)
    draw.text((pad + 26, 70), "Apollo Spectra Orthopedics, Mumbai", font=f_title, fill=(255, 255, 255))
    draw.text(
        (pad + 26, 118),
        "156, Tardeo Road, Mumbai - 400034 | NABH Accredited Specialty Surgical Center",
        font=f_sub,
        fill=(210, 228, 240),
    )
    draw.text(
        (pad + 26, 148),
        "Orthopedic & Sports Injury Unit  |  Billing Desk: +91 22 4901 7700",
        font=f_small,
        fill=(185, 215, 225),
    )

    draw.text((pad, 216), "SURGICAL COST ESTIMATE & PRE-AUTH PROFORMA", font=f_h2, fill=navy)
    draw.line([(pad, 254), (pw - pad, 254)], fill=teal, width=4)

    # Patient & Surgery Metadata
    draw.rectangle([pad, 274, pw - pad, 434], fill=(244, 247, 250), outline=border, width=2)
    draw.text((pad + 20, 290), "Estimate No: AS-MUM-2026-7821", font=f_body_bold, fill=ink)
    draw.text((pw - pad - 355, 290), "Date: 04 Dec 2026", font=f_body_bold, fill=ink)
    draw.text((pad + 20, 326), "Patient Name: Aarav Sen (34/M)", font=f_body, fill=ink)
    draw.text((pw - pad - 355, 326), "Planned Stay: 2 Days Inpatient", font=f_body, fill=ink)
    draw.text(
        (pad + 20, 362),
        "Surgeon: Dr. Vikram Deshmukh, MS (Ortho) — Arthroscopy & Sports Medicine",
        font=f_body,
        fill=ink,
    )
    draw.text(
        (pad + 20, 396),
        "Clinical Reference: 3T MRI Right Knee (02 Dec 2026) — ACL & Medial Meniscus Surgery",
        font=f_small,
        fill=muted,
    )

    # Itemized CPT Table
    tbl_y = 468
    cx = [pad, pad + 170, pw - pad - 210, pw - pad]
    draw.rectangle([cx[0], tbl_y, cx[-1], tbl_y + 52], fill=navy)
    draw.text((cx[0] + 16, tbl_y + 13), "CPT Code", font=f_body_bold, fill=(255, 255, 255))
    draw.text((cx[1] + 16, tbl_y + 13), "Planned Surgical Procedure", font=f_body_bold, fill=(255, 255, 255))
    draw.text((cx[2] + 18, tbl_y + 13), "Estimated Cost", font=f_body_bold, fill=(255, 255, 255))

    rows = [
        ("CPT 29888", "Arthroscopically aided ACL reconstruction\n(Includes interference screws & graft fixation)", "₹3,50,000"),
        ("CPT 29881", "Arthroscopy, knee, surgical; with meniscectomy\n(Medial compartment bucket-handle resection)", "₹1,00,000"),
    ]
    ry = tbl_y + 52
    for idx, (cpt, desc, amt) in enumerate(rows):
        rh = 96
        bg = (247, 249, 252) if idx % 2 == 1 else (255, 255, 255)
        draw.rectangle([cx[0], ry, cx[-1], ry + rh], fill=bg, outline=border, width=1)
        draw.line([(cx[1], ry), (cx[1], ry + rh)], fill=border, width=1)
        draw.line([(cx[2], ry), (cx[2], ry + rh)], fill=border, width=1)
        draw.text((cx[0] + 16, ry + 32), cpt, font=f_body_bold, fill=navy)
        for li, part in enumerate(desc.split("\n")):
            fnt = f_body_bold if li == 0 else f_small
            col = ink if li == 0 else muted
            draw.text((cx[1] + 16, ry + 18 + li * 32), part, font=fnt, fill=col)
        ab = draw.textbbox((0, 0), amt, font=f_body_bold)
        draw.text((cx[3] - (ab[2] - ab[0]) - 20, ry + 32), amt, font=f_body_bold, fill=ink)
        ry += rh

    # Total Estimated Package Bar
    ry += 22
    draw.rectangle([pad, ry, pw - pad, ry + 78], fill=(235, 247, 245), outline=teal, width=3)
    draw.text((pad + 22, ry + 24), "Total Estimated Surgical Package:", font=f_h2, fill=navy)
    tot_txt = "₹4,50,000"
    tb = draw.textbbox((0, 0), tot_txt, font=f_title)
    draw.text((pw - pad - (tb[2] - tb[0]) - 24, ry + 18), tot_txt, font=f_title, fill=navy)

    # Package Inclusions & Pre-Auth Advisory
    inc_y = ry + 114
    draw.rectangle([pad, inc_y, pw - pad, inc_y + 230], fill=(250, 251, 252), outline=border, width=1)
    draw.text((pad + 20, inc_y + 18), "Package Inclusions & Insurance Desk Notes:", font=f_body_bold, fill=navy)
    bullets = [
        "• Covers OT & anesthesia charges, orthopedic surgeon fees, 2-day twin-sharing room, and implants.",
        "• High-cost inpatient surgical claim (> ₹50,000): Mandatory Cashless Pre-Authorization required",
        "  from Primary Insurer and COB Secondary Insurer at least 72 hours prior to admission.",
        "• Submit this estimate along with MRI Right Knee Report and dual-policy insurance cards.",
    ]
    by = inc_y + 58
    for line in bullets:
        draw.text((pad + 20, by), line, font=f_small, fill=ink)
        by += 36

    # Seal & Signature
    draw.ellipse([pad + 20, inc_y + 270, pad + 235, inc_y + 430], outline=(15, 41, 66), width=3)
    draw.text((pad + 46, inc_y + 324), "APOLLO SPECTRA", font=f_small, fill=navy)
    draw.text((pad + 56, inc_y + 352), "ESTIMATE DESK", font=f_small, fill=navy)

    draw.line([(pw - pad - 340, inc_y + 370), (pw - pad - 20, inc_y + 370)], fill=ink, width=2)
    draw.text(
        (pw - pad - 340, inc_y + 382),
        "Dr. Vikram Deshmukh / Billing Coordinator",
        font=f_small,
        fill=muted,
    )

    # Slight desk shadow & mild camera tilt (+1.2 deg)
    sheet_rgba = sheet.convert("RGBA").rotate(1.2, expand=True, resample=Image.Resampling.BICUBIC)
    canvas_rgba = canvas.convert("RGBA")
    offset_x = (w - sheet_rgba.width) // 2
    offset_y = (h - sheet_rgba.height) // 2
    canvas_rgba.alpha_composite(sheet_rgba, dest=(max(0, offset_x), max(0, offset_y)))

    final_img = canvas_rgba.convert("RGB").filter(ImageFilter.GaussianBlur(radius=0.25))
    final_img.save(output_path, format="JPEG", quality=88)
    return output_path


def generate_user_query_txt(output_path: Path) -> Path:
    """Write the exact patient inquiry transcript to user_query.txt."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(USER_QUERY_TRANSCRIPT, encoding="utf-8")
    return output_path


def generate_all_inputs(
    output_dir: str | Path = "data/inputs",
    overwrite: bool = True,
) -> dict[str, Path]:
    """Generate all 4 multimodal sample inputs deterministically."""
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)

    paths = {
        "priya_pt_invoice": base / "priya_pt_invoice.png",
        "aarav_mri_report": base / "aarav_mri_report.pdf",
        "surgeon_estimate": base / "surgeon_estimate.jpg",
        "user_query": base / "user_query.txt",
    }

    if overwrite or not paths["priya_pt_invoice"].exists():
        generate_priya_pt_invoice(paths["priya_pt_invoice"])
    if overwrite or not paths["aarav_mri_report"].exists():
        generate_aarav_mri_pdf(paths["aarav_mri_report"])
    if overwrite or not paths["surgeon_estimate"].exists():
        generate_surgeon_estimate_jpg(paths["surgeon_estimate"])
    if overwrite or not paths["user_query"].exists():
        generate_user_query_txt(paths["user_query"])

    return paths


if __name__ == "__main__":
    generated = generate_all_inputs()
    for name, path in generated.items():
        print(f"Generated {name}: {path} ({path.stat().st_size} bytes)")
