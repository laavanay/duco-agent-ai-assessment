"""Visual Cost Flow (Plotly Sankey + Savings Comparison Bar Chart)."""

from __future__ import annotations

import multiprocessing
from decimal import Decimal
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.path import Path as MplPath
import plotly.graph_objects as go

from src.schemas.models import ClaimCOBResult, FamilyCOBSummary
from src.utils.formatting import format_inr

_ZERO = Decimal("0.00")


def _compute_sankey_data(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
) -> tuple[list[str], list[str], list[float], list[float], list[int], list[int], list[float], list[str], list[str], dict[str, Decimal]]:
    """Compute exact flow-conserving 9-node Sankey graph arrays and node balance audit."""
    aarav = next((r for r in cob_results if "aarav" in r.patient_name.lower()), cob_results[0])
    priya = next(
        (r for r in cob_results if "priya" in r.patient_name.lower()),
        cob_results[1] if len(cob_results) > 1 else cob_results[0],
    )

    tot_billed = family_summary.total_billed_inr
    a_billed = aarav.total_billed_inr
    p_billed = priya.total_billed_inr

    # Map Aarav & Priya payouts to Plan B (INS2) vs Plan A (INS1)
    a_ins2 = aarav.primary_paid_inr if aarav.primary_insurer_id == "INS2" else aarav.secondary_paid_inr
    a_ins1 = aarav.secondary_paid_inr if aarav.secondary_insurer_id == "INS1" else aarav.primary_paid_inr
    a_oop = aarav.final_patient_oop_inr

    p_ins1 = priya.primary_paid_inr if priya.primary_insurer_id == "INS1" else priya.secondary_paid_inr
    p_ins2 = priya.secondary_paid_inr if priya.secondary_insurer_id == "INS2" else priya.primary_paid_inr
    p_oop = priya.final_patient_oop_inr

    ins2_tot = a_ins2 + p_ins2
    ins1_tot = a_ins1 + p_ins1
    tot_oop = a_oop + p_oop

    def _pct(part: Decimal) -> str:
        if tot_billed <= _ZERO:
            return "0.0%"
        return f"{(part / tot_billed * Decimal('100')):.1f}%"

    labels = [
        f"Total Family Healthcare Cost<br>({format_inr(tot_billed)})",
        f"Aarav ACL + Meniscus Surgery<br>({format_inr(a_billed)})",
        f"Priya PT Sessions (6 Visits)<br>({format_inr(p_billed)})",
        f"Plan B - Insurer2<br>(Primary: Aarav / Secondary: Priya)",
        f"Plan A - Insurer1<br>(Primary: Priya / Secondary: Aarav)",
        f"Residual Cost-Sharing<br>(Deductible & Coinsurance)",
        f"Paid by Insurer2 — Plan B<br>({format_inr(ins2_tot)} | {_pct(ins2_tot)})",
        f"Paid by Insurer1 — Plan A<br>({format_inr(ins1_tot)} | {_pct(ins1_tot)})",
        f"Final Out-of-Pocket — Sen Family<br>({format_inr(tot_oop)} | {_pct(tot_oop)})",
    ]

    node_colors = [
        "#0F2942",  # 0 Total
        "#1E40AF",  # 1 Aarav
        "#0F766E",  # 2 Priya
        "#2563EB",  # 3 Plan B
        "#0D9488",  # 4 Plan A
        "#D97706",  # 5 Cost Sharing
        "#1D4ED8",  # 6 Paid INS2
        "#059669",  # 7 Paid INS1
        "#B45309",  # 8 Final OOP
    ]

    node_x = [0.02, 0.27, 0.27, 0.56, 0.56, 0.56, 0.98, 0.98, 0.98]
    node_y = [0.46, 0.34, 0.84, 0.25, 0.68, 0.90, 0.26, 0.68, 0.91]

    sources = [0, 0, 1, 1, 1, 2, 2, 2, 3, 4, 5]
    targets = [1, 2, 3, 4, 5, 4, 3, 5, 6, 7, 8]
    raw_values = [
        a_billed,
        p_billed,
        a_ins2,
        a_ins1,
        a_oop,
        p_ins1,
        p_ins2,
        p_oop,
        ins2_tot,
        ins1_tot,
        tot_oop,
    ]
    values = [float(v) for v in raw_values]
    link_labels = [
        f"Aarav Surgery Claim: {format_inr(a_billed)}",
        f"Priya PT Claim: {format_inr(p_billed)}",
        f"Aarav Primary Payout (Plan B): {format_inr(a_ins2)}",
        f"Aarav Secondary COB (Plan A): {format_inr(a_ins1)}",
        f"Aarav Coinsurance OOP: {format_inr(a_oop)}",
        f"Priya Primary Payout (Plan A): {format_inr(p_ins1)}",
        f"Priya Secondary COB (Plan B): {format_inr(p_ins2)}",
        f"Priya Deductible + Coinsurance OOP: {format_inr(p_oop)}",
        f"Total Paid by Insurer2 (Plan B): {format_inr(ins2_tot)}",
        f"Total Paid by Insurer1 (Plan A): {format_inr(ins1_tot)}",
        f"Sen Family Net Out-of-Pocket: {format_inr(tot_oop)}",
    ]
    link_colors = [
        "rgba(30, 64, 175, 0.28)",
        "rgba(15, 118, 110, 0.32)",
        "rgba(37, 99, 235, 0.38)",
        "rgba(13, 148, 136, 0.38)",
        "rgba(217, 119, 6, 0.38)",
        "rgba(13, 148, 136, 0.38)",
        "rgba(37, 99, 235, 0.38)",
        "rgba(217, 119, 6, 0.42)",
        "rgba(29, 78, 216, 0.44)",
        "rgba(5, 150, 105, 0.44)",
        "rgba(180, 83, 9, 0.44)",
    ]

    # Verify exact flow conservation across all internal nodes (1..5)
    balance_audit: dict[str, Decimal] = {}
    for node_idx in range(1, 6):
        inflow = sum((raw_values[i] for i, t in enumerate(targets) if t == node_idx), _ZERO)
        outflow = sum((raw_values[i] for i, s in enumerate(sources) if s == node_idx), _ZERO)
        balance_audit[f"node_{node_idx}_diff"] = inflow - outflow

    return (
        labels,
        node_colors,
        node_x,
        node_y,
        sources,
        targets,
        values,
        link_labels,
        link_colors,
        balance_audit,
    )


def build_sankey_figure(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
) -> tuple[go.Figure, dict[str, Decimal]]:
    """Build an executive-grade Plotly Sankey figure + flow balance dictionary."""
    (
        labels,
        node_colors,
        node_x,
        node_y,
        sources,
        targets,
        values,
        link_labels,
        link_colors,
        balance_audit,
    ) = _compute_sankey_data(cob_results, family_summary)

    fig = go.Figure(
        data=[
            go.Sankey(
                arrangement="snap",
                node=dict(
                    pad=24,
                    thickness=22,
                    line=dict(color="#0F172A", width=0.8),
                    label=labels,
                    color=node_colors,
                    x=node_x,
                    y=node_y,
                    hovertemplate="%{label}<extra></extra>",
                ),
                link=dict(
                    source=sources,
                    target=targets,
                    value=values,
                    label=link_labels,
                    color=link_colors,
                    hovertemplate="%{label}<extra></extra>",
                ),
            )
        ]
    )

    savings_txt = (
        f"Total COB Savings: {format_inr(family_summary.total_cob_savings_inr)} "
        f"({family_summary.total_cob_savings_pct}% OOP Reduction vs Single Coverage)"
    )

    fig.update_layout(
        title=dict(
            text=(
                "<b>DuCO-Agent Dual Coverage Cost Flow (Sen Family COB Waterfall)</b><br>"
                f"<span style='font-size:13px;color:#059669;'><b>{savings_txt}</b></span>"
            ),
            x=0.02,
            y=0.96,
            font=dict(family="DejaVu Sans, Arial, sans-serif", size=18, color="#0F2942"),
        ),
        font=dict(family="DejaVu Sans, Arial, sans-serif", size=12, color="#1E293B"),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        margin=dict(l=24, r=24, t=90, b=36),
        height=680,
        annotations=[
            dict(
                x=0.5,
                y=-0.04,
                xref="paper",
                yref="paper",
                showarrow=False,
                text=(
                    f"Combined Billed: {format_inr(family_summary.total_billed_inr)}  |  "
                    f"Insurer2 (Plan B): {format_inr(family_summary.insurer2_total_paid_inr)}  |  "
                    f"Insurer1 (Plan A): {format_inr(family_summary.insurer1_total_paid_inr)}  |  "
                    f"Final OOP: {format_inr(family_summary.total_final_patient_oop_inr)}"
                ),
                font=dict(size=11, color="#475569"),
            )
        ],
    )
    return fig, balance_audit


def _kaleido_worker(fig_json: str, out_png: str, width: int, height: int, scale: int) -> None:
    import plotly.io as pio

    fig = pio.from_json(fig_json)
    fig.write_image(out_png, format="png", width=width, height=height, scale=scale)


def _export_plotly_png_safe(
    fig: go.Figure,
    png_path: Path,
    timeout_seconds: int = 6,
) -> bool:
    """Export Plotly figure via Kaleido in an isolated process with a hard timeout."""
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(
        target=_kaleido_worker,
        args=(fig.to_json(), str(png_path), 1400, 760, 2),
    )
    proc.start()
    proc.join(timeout=timeout_seconds)
    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=5)
        return False
    return proc.exitcode == 0 and png_path.is_file() and png_path.stat().st_size > 5000


def _render_matplotlib_sankey_fallback(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
    png_path: Path,
) -> Path:
    """High-DPI Matplotlib vector-ribbon Sankey fallback if Kaleido cannot run."""
    plt.rcParams["font.family"] = "DejaVu Sans"
    aarav = next((r for r in cob_results if "aarav" in r.patient_name.lower()), cob_results[0])
    priya = next(
        (r for r in cob_results if "priya" in r.patient_name.lower()),
        cob_results[1] if len(cob_results) > 1 else cob_results[0],
    )

    a_ins2 = float(aarav.primary_paid_inr if aarav.primary_insurer_id == "INS2" else aarav.secondary_paid_inr)
    a_ins1 = float(aarav.secondary_paid_inr if aarav.secondary_insurer_id == "INS1" else aarav.primary_paid_inr)
    a_oop = float(aarav.final_patient_oop_inr)
    p_ins1 = float(priya.primary_paid_inr if priya.primary_insurer_id == "INS1" else priya.secondary_paid_inr)
    p_ins2 = float(priya.secondary_paid_inr if priya.secondary_insurer_id == "INS2" else priya.primary_paid_inr)
    p_oop = float(priya.final_patient_oop_inr)

    fig, ax = plt.subplots(figsize=(14, 7.6), dpi=200)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    def draw_ribbon(x0: float, y0_bot: float, y0_top: float, x1: float, y1_bot: float, y1_top: float, color: str, alpha: float = 0.36):
        xm = (x0 + x1) / 2.0
        verts = [
            (x0, y0_bot),
            (xm, y0_bot),
            (xm, y1_bot),
            (x1, y1_bot),
            (x1, y1_top),
            (xm, y1_top),
            (xm, y0_top),
            (x0, y0_top),
            (x0, y0_bot),
        ]
        codes = [
            MplPath.MOVETO,
            MplPath.CURVE4,
            MplPath.CURVE4,
            MplPath.CURVE4,
            MplPath.LINETO,
            MplPath.CURVE4,
            MplPath.CURVE4,
            MplPath.CURVE4,
            MplPath.CLOSEPOLY,
        ]
        ax.add_patch(mpatches.PathPatch(MplPath(verts, codes), facecolor=color, edgecolor="none", alpha=alpha))

    def draw_box(x: float, y0: float, y1: float, w: float, color: str, label: str, align_right: bool = False):
        ax.add_patch(mpatches.FancyBboxPatch((x, y0), w, y1 - y0, boxstyle="round,pad=0.3", facecolor=color, edgecolor="#0F172A", linewidth=0.8))
        tx = x - 1.0 if align_right else x + w + 1.0
        ha = "right" if align_right else "left"
        ax.text(tx, (y0 + y1) / 2, label, va="center", ha=ha, fontsize=9.5, fontweight="bold", color="#0F2942")

    # Column 1: Claims -> Column 2: Policies -> Column 3: Final Destinations
    scale = 72.0 / float(family_summary.total_billed_inr or Decimal("1.0"))
    a_h = float(aarav.total_billed_inr) * scale
    p_h = float(priya.total_billed_inr) * scale

    draw_box(8, 12 + p_h + 6, 12 + p_h + 6 + a_h, 2.5, "#1E40AF", f"Aarav ACL Surgery\n{format_inr(aarav.total_billed_inr)}")
    draw_box(8, 10, 10 + p_h, 2.5, "#0F766E", f"Priya PT (6 Visits)\n{format_inr(priya.total_billed_inr)}")

    b_h = float(family_summary.insurer2_total_paid_inr) * scale
    a1_h = float(family_summary.insurer1_total_paid_inr) * scale
    o_h = float(family_summary.total_final_patient_oop_inr) * scale

    y_oop = 10
    y_a1 = y_oop + o_h + 4
    y_b = y_a1 + a1_h + 4

    draw_box(46, y_b, y_b + b_h, 2.5, "#2563EB", f"Plan B (Insurer2)\n{format_inr(family_summary.insurer2_total_paid_inr)}")
    draw_box(46, y_a1, y_a1 + a1_h, 2.5, "#0D9488", f"Plan A (Insurer1)\n{format_inr(family_summary.insurer1_total_paid_inr)}")
    draw_box(46, y_oop, y_oop + o_h, 2.5, "#D97706", f"Patient OOP\n{format_inr(family_summary.total_final_patient_oop_inr)}")

    draw_box(88, y_b, y_b + b_h, 2.5, "#1D4ED8", f"Paid by Insurer2\n{format_inr(family_summary.insurer2_total_paid_inr)}", align_right=False)
    draw_box(88, y_a1, y_a1 + a1_h, 2.5, "#059669", f"Paid by Insurer1\n{format_inr(family_summary.insurer1_total_paid_inr)}", align_right=False)
    draw_box(88, y_oop, y_oop + o_h, 2.5, "#B45309", f"Sen Family OOP\n{format_inr(family_summary.total_final_patient_oop_inr)}", align_right=False)

    # Ribbons Col 1 -> Col 2
    ay_top = 12 + p_h + 6 + a_h
    draw_ribbon(10.5, ay_top - a_ins2 * scale, ay_top, 46, y_b + p_ins2 * scale, y_b + b_h, "#2563EB")
    draw_ribbon(10.5, ay_top - (a_ins2 + a_ins1) * scale, ay_top - a_ins2 * scale, 46, y_a1 + p_ins1 * scale, y_a1 + a1_h, "#0D9488")
    draw_ribbon(10.5, 12 + p_h + 6, ay_top - (a_ins2 + a_ins1) * scale, 46, y_oop + p_oop * scale, y_oop + o_h, "#D97706")

    py_top = 10 + p_h
    draw_ribbon(10.5, py_top - p_ins2 * scale, py_top, 46, y_b, y_b + p_ins2 * scale, "#2563EB")
    draw_ribbon(10.5, py_top - (p_ins2 + p_ins1) * scale, py_top - p_ins2 * scale, 46, y_a1, y_a1 + p_ins1 * scale, "#0D9488")
    draw_ribbon(10.5, 10, py_top - (p_ins2 + p_ins1) * scale, 46, y_oop, y_oop + p_oop * scale, "#D97706")

    # Ribbons Col 2 -> Col 3
    draw_ribbon(48.5, y_b, y_b + b_h, 88, y_b, y_b + b_h, "#1D4ED8", alpha=0.45)
    draw_ribbon(48.5, y_a1, y_a1 + a1_h, 88, y_a1, y_a1 + a1_h, "#059669", alpha=0.45)
    draw_ribbon(48.5, y_oop, y_oop + o_h, 88, y_oop, y_oop + o_h, "#B45309", alpha=0.45)

    ax.text(
        4,
        94,
        "DuCO-Agent Dual Coverage Cost Flow (Sen Family COB Waterfall)",
        fontsize=16,
        fontweight="bold",
        color="#0F2942",
    )
    ax.text(
        4,
        89,
        f"Total Billed: {format_inr(family_summary.total_billed_inr)}  |  "
        f"Total COB Savings: {format_inr(family_summary.total_cob_savings_inr)} "
        f"({family_summary.total_cob_savings_pct}% OOP Reduction)",
        fontsize=11.5,
        fontweight="bold",
        color="#059669",
    )

    fig.tight_layout()
    fig.savefig(png_path, dpi=200, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return png_path


def generate_savings_comparison_chart(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
    output_path: str | Path,
) -> Path:
    """Generate crisp 300-DPI Single Insurance vs DuCO-Agent Dual Coverage OOP chart."""
    plt.rcParams["font.family"] = "DejaVu Sans"
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    aarav = next((r for r in cob_results if "aarav" in r.patient_name.lower()), cob_results[0])
    priya = next(
        (r for r in cob_results if "priya" in r.patient_name.lower()),
        cob_results[1] if len(cob_results) > 1 else cob_results[0],
    )

    categories = [
        "Aarav Surgery\n(₹4,50,000 Billed)",
        "Priya PT Bills\n(₹30,000 Billed)",
        "Combined Family\n(₹4,80,000 Billed)",
    ]
    single_vals = [
        float(aarav.single_coverage_oop_inr),
        float(priya.single_coverage_oop_inr),
        float(family_summary.total_single_coverage_oop_inr),
    ]
    dual_vals = [
        float(aarav.final_patient_oop_inr),
        float(priya.final_patient_oop_inr),
        float(family_summary.total_final_patient_oop_inr),
    ]
    single_labels = [
        format_inr(aarav.single_coverage_oop_inr),
        format_inr(priya.single_coverage_oop_inr),
        format_inr(family_summary.total_single_coverage_oop_inr),
    ]
    dual_labels = [
        format_inr(aarav.final_patient_oop_inr),
        format_inr(priya.final_patient_oop_inr),
        format_inr(family_summary.total_final_patient_oop_inr),
    ]
    savings_badges = [
        f"Saved {format_inr(aarav.cob_savings_inr)}\n(-{aarav.cob_savings_pct}%)",
        f"Saved {format_inr(priya.cob_savings_inr)}\n(-{priya.cob_savings_pct}%)",
        f"Saved {format_inr(family_summary.total_cob_savings_inr)}\n(-{family_summary.total_cob_savings_pct}%)",
    ]

    x = [0, 1.35, 2.7]
    width = 0.42

    fig, ax = plt.subplots(figsize=(11.5, 6.4), dpi=300)
    bars_single = ax.bar(
        [xi - width / 2 for xi in x],
        single_vals,
        width=width,
        color="#94A3B8",
        edgecolor="#475569",
        linewidth=0.8,
        label="Single Insurance Only (Primary OOP)",
    )
    bars_dual = ax.bar(
        [xi + width / 2 for xi in x],
        dual_vals,
        width=width,
        color="#0D9488",
        edgecolor="#0F2942",
        linewidth=0.8,
        label="DuCO-Agent Dual Coverage (Final OOP)",
    )

    max_y = max(single_vals + [1.0]) * 1.28
    ax.set_ylim(0, max_y)
    ax.set_xticks(x)
    ax.set_xticklabels(categories, fontsize=10.5, fontweight="bold", color="#0F2942")
    ax.set_ylabel("Patient Out-of-Pocket Expense (INR)", fontsize=11, fontweight="bold", color="#0F2942")
    ax.yaxis.grid(True, linestyle="--", alpha=0.35, color="#CBD5E1")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    ax.yaxis.set_major_formatter(lambda val, _pos: format_inr(Decimal(str(int(val)))))

    for bar, lbl in zip(bars_single, single_labels):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max_y * 0.015,
            lbl,
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
            color="#334155",
        )

    for idx, (bar, lbl) in enumerate(zip(bars_dual, dual_labels)):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max_y * 0.015,
            lbl,
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
            color="#0F2942",
        )
        # Green savings callout pill above the pair
        pair_top = max(single_vals[idx], dual_vals[idx]) + max_y * 0.11
        ax.text(
            x[idx],
            pair_top,
            savings_badges[idx],
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
            color="#065F46",
            bbox=dict(boxstyle="round,pad=0.35", facecolor="#D1FAE5", edgecolor="#059669", lw=1),
        )

    ax.set_title(
        "Out-of-Pocket Cost Comparison: Single Plan vs. Dual Coverage COB",
        fontsize=14,
        fontweight="bold",
        color="#0F2942",
        pad=18,
    )
    ax.legend(loc="upper left", frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1", fontsize=9.5)

    fig.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


def generate_cost_flow_visuals(
    cob_results: list[ClaimCOBResult],
    family_summary: FamilyCOBSummary,
    output_dir: str | Path = "outputs",
) -> dict[str, Any]:
    """Generate Sankey HTML, Sankey PNG, and Single-vs-Dual Savings comparison PNG."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sankey_html = out_dir / "cost_flow_sankey.html"
    sankey_png = out_dir / "cost_flow_sankey.png"
    savings_png = out_dir / "single_vs_dual_savings.png"

    fig, balance_audit = build_sankey_figure(cob_results, family_summary)
    fig.write_html(str(sankey_html), include_plotlyjs="cdn")

    kaleido_ok = _export_plotly_png_safe(fig, sankey_png, timeout_seconds=6)
    png_engine = "kaleido"
    if not kaleido_ok:
        _render_matplotlib_sankey_fallback(cob_results, family_summary, sankey_png)
        png_engine = "matplotlib-fallback"

    generate_savings_comparison_chart(cob_results, family_summary, savings_png)

    return {
        "sankey_html_path": str(sankey_html),
        "sankey_png_path": str(sankey_png),
        "sankey_png_engine": png_engine,
        "savings_chart_path": str(savings_png),
        "flow_balance_audit": {k: str(v) for k, v in balance_audit.items()},
    }
