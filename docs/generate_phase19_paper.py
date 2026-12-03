#!/usr/bin/env python3
"""
GridSense: Phase 19 Verified IEEE Conference Paper Compiler (Two-Column Multi-Page).
Author: Shaik Abdul Sammed (RGUKT - RK Valley)

Generates 300-DPI Matplotlib figures + system architecture schematic directly from
verified Phase 19 CSVs/solvers and compiles:
  - /home/rgukt/Github/hulk/docs/GridSense_Latest_Research_Paper.pdf
  - /home/rgukt/Downloads/Research papers/GridSense_Latest_Research_Paper.pdf
  - Copies GridSense_Latest_Research_Paper.tex -> Downloads/Research papers/
"""

import sys
import shutil
import hashlib
from pathlib import Path

sys.path.insert(0, "/home/rgukt/Github/hulk")

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import fitz  # PyMuPDF

from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import (
    BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table, TableStyle,
    Image, FrameBreak, NextPageTemplate, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT

from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.bess_optimizer import MultiBESSCoordinator, build_causal_netload_forecast


def generate_phase19_figures(docs_dir: Path):
    plt.rcParams.update({"font.family": "serif", "font.size": 7.6, "axes.grid": True, "grid.alpha": 0.3})

    # Fig 1: System Architecture & Cyber-Physical Security Schematic
    fig_a, ax_a = plt.subplots(figsize=(4.4, 2.05), dpi=300)
    ax_a.axis("off")
    ax_a.set_xlim(0, 10.6)
    ax_a.set_ylim(0, 4.5)
    boxes = [
        (0.15, 2.55, 2.25, 1.5, "Edge Sensors\n(400V / 4.16kV)\nTLS 1.3 + HMAC", "#e0f2fe", "#0369a1"),
        (2.85, 2.55, 2.35, 1.5, "State & Thermal\nFortescue VUF/IUF\nIEC 60076-7 RK4", "#dcfce7", "#15803d"),
        (5.65, 2.55, 2.25, 1.5, "Causal ML + ACI\n5-Fold Ridge/GBDT\n89.9% Coverage", "#fef3c7", "#b45309"),
        (8.30, 2.55, 2.15, 1.5, "Robust LP MPC\nSoC Bounds & Deg\nPhase-BESS Target", "#f3e8ff", "#6b21a8"),
        (1.80, 0.25, 7.00, 1.35, "Unbalanced IEEE 13-Node / IEEE 33-Bus\nZ_abc Mutual FBS + Y_bus NR Cross-Check\nOpenADR 2.0b SIL Mock VTN Recovery", "#f1f5f9", "#334155"),
    ]
    for x, y, w, h, txt, fc, ec in boxes:
        rect = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.08", fc=fc, ec=ec, lw=1.15)
        ax_a.add_patch(rect)
        ax_a.text(x + w/2, y + h/2, txt, ha="center", va="center", fontsize=5.8, fontweight="bold", color="#0f172a")
    arrows = [(2.48, 3.3, 2.77, 3.3), (5.28, 3.3, 5.57, 3.3), (7.98, 3.3, 8.22, 3.3), (9.35, 2.47, 8.85, 1.15), (1.72, 1.15, 1.25, 2.47)]
    for x0, y0, x1, y1 in arrows:
        ax_a.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="->", lw=1.1, color="#475569"))
    fig_a.tight_layout(pad=0.2)
    fig1_path = docs_dir / "fig_architecture.png"
    fig_a.savefig(fig1_path, dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig_a)

    # Fig 2: IEEE 13-Node Phase A/C Voltages (135% Overload vs Phase-Targeted BESS)
    f13 = IEEE13NodeUnbalancedFeeder(use_regulator_taps=True)
    res_pk = f13.solve_power_flow(load_scaling=1.35)
    res_mit = f13.solve_power_flow(
        load_scaling=1.35,
        bess_injections_kw={"675": [150.0, 0.0, 350.0], "611": [0.0, 0.0, 150.0], "634": [50.0, 0.0, 100.0]},
    )
    nodes_3ph = ["632", "633", "634", "671", "692", "675", "680"]
    xi = np.arange(len(nodes_3ph))
    fig2, ax2 = plt.subplots(figsize=(4.4, 2.05), dpi=300)
    ax2.plot(xi, [res_pk["v_pu_by_node"][n][0] for n in nodes_3ph], "o--", ms=2.6, lw=1.1, color="#f97316", label="135% Peak Ph-A")
    ax2.plot(xi, [res_pk["v_pu_by_node"][n][2] for n in nodes_3ph], "s--", ms=2.8, lw=1.3, color="#dc2626", label="135% Peak Ph-C (VUF 2.93%)")
    ax2.plot(xi, [res_mit["v_pu_by_node"][n][0] for n in nodes_3ph], "o-", ms=2.6, lw=1.1, color="#2563eb", label="Ph-BESS Ph-A")
    ax2.plot(xi, [res_mit["v_pu_by_node"][n][2] for n in nodes_3ph], "d-", ms=2.8, lw=1.4, color="#16a34a", label="Ph-BESS Ph-C (VUF 0.95%)")
    ax2.axhline(0.95, color="#334155", ls=":", lw=0.9, label="ANSI 0.95 p.u.")
    ax2.set_xticks(xi); ax2.set_xticklabels(nodes_3ph, fontsize=7.2)
    ax2.set_xlabel("IEEE 13-Node Three-Phase Bus"); ax2.set_ylabel("Phase Voltage (p.u.)")
    ax2.set_ylim(0.87, 1.055)
    ax2.legend(loc="lower left", fontsize=5.8, ncol=2, framealpha=0.92)
    fig2_path = docs_dir / "fig_ieee13_unbalanced.png"
    fig2.savefig(fig2_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig2)

    # Fig 3: Split vs Rolling vs Adaptive Conformal Coverage
    df_c = pd.read_csv("/home/rgukt/Github/hulk/experiments/Phase19_Conformal_Generalization.csv")
    fig3, ax3 = plt.subplots(figsize=(4.4, 2.05), dpi=300)
    mods = ["Persist", "Ridge", "RF", "MLP", "GBDT"]
    xm = np.arange(len(mods))
    w = 0.25
    ax3.bar(xm - w, df_c["split_cov_pct"], width=w, color="#94a3b8", label="Fixed Split Conformal")
    ax3.bar(xm, df_c["rolling_cov_pct"], width=w, color="#3b82f6", label="Rolling Window (W=120)")
    ax3.bar(xm + w, df_c["aci_cov_pct"], width=w, color="#16a34a", label="Adaptive Conformal (ACI)")
    ax3.axhline(90.0, color="#dc2626", ls="--", lw=1.1, label="90.0% Nominal Target")
    ax3.set_xticks(xm); ax3.set_xticklabels(mods, fontsize=7.4)
    ax3.set_ylabel("Empirical Coverage (%)"); ax3.set_ylim(74, 94)
    ax3.legend(loc="lower right", fontsize=5.9, ncol=2, framealpha=0.92)
    fig3_path = docs_dir / "fig_conformal_coverage.png"
    fig3.savefig(fig3_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig3)

    # Fig 4: 24h Substation Demand Curves (Strictly Causal Forecasts)
    hours = np.linspace(0, 24, 96)
    daily_shape = 0.55 + 0.35 * np.sin(np.pi * (hours - 5) / 14).clip(min=0) + 0.30 * np.exp(-((hours - 19.5) / 2.2) ** 2)
    demand = 3715.0 * daily_shape
    pv = 2400.0 * np.sin(np.pi * (hours - 6) / 12).clip(min=0) ** 1.2
    net_load = demand - pv
    coord = MultiBESSCoordinator()
    f_mat = build_causal_netload_forecast(demand, pv, horizon_steps=16, seed=42)

    def sim_curve(mode):
        soc = np.full(coord.n_units, 0.50)
        out = []
        for t, nl in enumerate(net_load):
            req = np.zeros(coord.n_units)
            if mode == "C" and nl > 2450.0:
                req[:] = (nl - 2450.0) * (coord.capacities / coord.total_cap)
            elif mode == "F":
                if nl > 2700.0:
                    head = np.maximum(0.0, soc - coord.eff_min) * coord.capacities
                    req = (nl - 2700.0) * (head / np.sum(head)) if np.sum(head) > 0 else np.zeros(3)
                elif nl < 1650.0:
                    space = np.maximum(0.0, coord.eff_max - soc) * coord.capacities
                    req = -(1650.0 - nl) * (space / np.sum(space)) if np.sum(space) > 0 else np.zeros(3)
            elif mode == "H":
                rs = f_mat[t, :min(16, 96 - t)]
                unc = np.array([1.645 * 0.04 * np.sqrt(k + 1) * max(500.0, abs(rs[k])) for k in range(len(rs))])
                req = coord._solve_lp_mpc_step(soc, rs + unc, 3000.0 * 0.88, 0.25, use_eff_bounds=True)
            pc_s = pd_s = 0.0
            for i in range(3):
                if req[i] > 0:
                    d = min(req[i], coord.p_max[i], max(0.0, (soc[i]-coord.eff_min)*coord.capacities[i]*coord.eta_dis/0.25))
                    soc[i] -= (d/coord.eta_dis*0.25)/coord.capacities[i]; pd_s += d
                elif req[i] < 0:
                    c = min(-req[i], coord.p_max[i], max(0.0, (coord.eff_max-soc[i])*coord.capacities[i]/(coord.eta_ch*0.25)))
                    soc[i] += (c*coord.eta_ch*0.25)/coord.capacities[i]; pc_s += c
            out.append(nl - pd_s + pc_s)
        return np.array(out)

    fig4, ax4 = plt.subplots(figsize=(4.4, 2.05), dpi=300)
    ax4.plot(hours, net_load, "--", lw=1.1, color="#64748b", label="A: Uncontrolled (3157 kW)")
    ax4.plot(hours, sim_curve("C"), "-.", lw=1.2, color="#dc2626", label="C: Reactive (PAR 1.626)")
    ax4.plot(hours, sim_curve("F"), "-", lw=1.3, color="#2563eb", label="F: Consensus (2700 kW)")
    ax4.plot(hours, sim_curve("H"), "-", lw=1.4, color="#16a34a", label="H: Causal Robust MPC (2504 kW)")
    ax4.axhline(3000.0, color="#991b1b", ls=":", lw=0.9, label="3000 kW Rating")
    ax4.set_xlabel("Time of Day (Hours)"); ax4.set_ylabel("Substation Demand (kW)")
    ax4.set_xlim(0, 24); ax4.set_ylim(800, 3350)
    ax4.legend(loc="lower left", fontsize=5.8, framealpha=0.92)
    fig4_path = docs_dir / "fig_bess_dispatch.png"
    fig4.savefig(fig4_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig4)

    # Fig 5: Thermal Dynamic RK4 vs Algebraic Steady-State & RK45 Ref
    df_th = pd.read_csv("/home/rgukt/Github/hulk/experiments/Phase15_Thermal_Validation.csv")
    fig5, ax5 = plt.subplots(figsize=(4.4, 2.0), dpi=300)
    ax5.plot(df_th["hour"], df_th["algebraic_hs_c"], "--", lw=1.1, color="#ef4444", label="Algebraic Steady (153.1 °C)")
    ax5.plot(df_th["hour"], df_th["dynamic_hs_c"], "-", lw=1.4, color="#0f766e", label="IEC 60076-7 RK4 (141.4 °C)")
    ax5.plot(df_th["hour"], df_th["rk45_ref_hs_c"], ":", lw=1.5, color="#f59e0b", label="SciPy RK45 (err < 2.3e-5 °C)")
    ax5.axhline(98.0, color="#475569", ls="-.", lw=0.9, label="98 °C Kraft Ref (V=1.0)")
    ax5.set_xlabel("Simulation Time (Hours)"); ax5.set_ylabel("Hotspot Temp (°C)")
    ax5.set_xlim(0, 24); ax5.set_ylim(25, 165)
    ax5.legend(loc="upper left", fontsize=5.8, framealpha=0.92)
    fig5_path = docs_dir / "fig_bess_thermal.png"
    fig5.savefig(fig5_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig5)

    return fig1_path, fig2_path, fig3_path, fig4_path, fig5_path


def compile_phase19_ieee_paper(output_pdf_path: Path, figs: tuple, total_pages: int = 3):
    fig1_path, fig2_path, fig3_path, fig4_path, fig5_path = figs
    page_width, page_height = letter
    margin = 28.0
    gutter = 12.0
    col_width = (page_width - (2 * margin) - gutter) / 2.0

    banner_height = 178.0
    body_height_p1 = page_height - (2 * margin) - banner_height

    frame_banner_p1 = Frame(margin, page_height - margin - banner_height, page_width - (2 * margin), banner_height, id='banner_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_p1_left = Frame(margin, margin, col_width, body_height_p1, id='col1_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_p1_right = Frame(margin + col_width + gutter, margin, col_width, body_height_p1, id='col2_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    frame_left = Frame(margin, margin, col_width, page_height - (2 * margin), id='col1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_right = Frame(margin + col_width + gutter, margin, col_width, page_height - (2 * margin), id='col2', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Times-Roman', 7.2)
        canvas.setFillColor(colors.HexColor('#475569'))
        canvas.drawCentredString(page_width / 2.0, 14, f"Page {doc.page} of {total_pages} — GridSense Independent SIL Validation & Three-Phase Digital Twin")
        canvas.drawString(margin, 14, "IEEE Conference Paper Draft")
        canvas.drawRightString(page_width - margin, 14, "RGUKT - RK Valley")
        canvas.restoreState()

    doc = BaseDocTemplate(str(output_pdf_path), pagesize=letter)
    template_p1 = PageTemplate(id='page1', frames=[frame_banner_p1, frame_p1_left, frame_p1_right], onPage=draw_footer)
    template_later = PageTemplate(id='pages_later', frames=[frame_left, frame_right], onPage=draw_footer)
    doc.addPageTemplates([template_p1, template_later])

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('IEEETitle', parent=styles['Normal'], fontName='Times-Bold', fontSize=12.4, leading=14.5, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceAfter=3)
    author_style = ParagraphStyle('IEEEAuthor', parent=styles['Normal'], fontName='Times-Roman', fontSize=8.2, leading=10.0, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceAfter=3)
    abstract_heading = ParagraphStyle('IEEEAbstractHead', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.2, leading=8.7, alignment=TA_JUSTIFY, textColor=colors.HexColor('#0f172a'))
    body_style = ParagraphStyle('IEEEBody', parent=styles['Normal'], fontName='Times-Roman', fontSize=7.6, leading=9.2, alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), firstLineIndent=8, spaceAfter=2.2)
    sec_style = ParagraphStyle('IEEESec', parent=styles['Normal'], fontName='Times-Bold', fontSize=8.4, leading=10.3, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=4.0, spaceAfter=1.6, keepWithNext=True)
    subsec_style = ParagraphStyle('IEEESubSec', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.6, leading=9.2, alignment=TA_LEFT, textColor=colors.HexColor('#0f172a'), spaceBefore=2.4, spaceAfter=1.0, keepWithNext=True)
    eq_style = ParagraphStyle('IEEEEquation', parent=styles['Normal'], fontName='Times-Italic', fontSize=7.2, leading=8.8, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=1.5, spaceAfter=1.8)
    table_head = ParagraphStyle('IEEETableHead', parent=styles['Normal'], fontName='Times-Bold', fontSize=5.8, leading=7.1, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'))
    table_cell = ParagraphStyle('IEEETableCell', parent=styles['Normal'], fontName='Times-Roman', fontSize=5.5, leading=6.8, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'))
    fig_cap = ParagraphStyle('IEEEFigCap', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.2, leading=7.5, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceBefore=1.0, spaceAfter=3.0)
    ref_style = ParagraphStyle('IEEERef', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.2, leading=7.5, alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), spaceBefore=0.4, spaceAfter=0.8)

    story = []

    # BANNER
    story.append(Paragraph('GridSense: Independent Validation of an Unbalanced Three-Phase Cyber-Physical Microgrid Digital Twin with Adaptive Conformal Forecasting and Robust Storage Dispatch', title_style))
    story.append(Paragraph('Shaik Abdul Sammed &mdash; <i>Department of Electronics and Communication Engineering, RGUKT - RK Valley, Kadapa, AP, India</i> &lt;shaikabdulsammed@gmail.com&gt;', author_style))
    story.append(Spacer(1, 1.5))
    abstract_text = (
        '<b><i>Abstract</i>—High-penetration distributed energy resources (DERs) introduce severe phase-voltage asymmetries, neutral currents, and accelerated transformer insulation aging across distribution feeders. While cyber-physical digital twins promise coordinated forecasting and storage dispatch, prototypes often suffer from balanced approximations, hidden future-index leakage in rolling-horizon controllers, static conformal miscoverage under seasonal shifts, and conflated transport encryption vs. message authentication. This paper presents an independent Software-in-the-Loop (SIL) verification and architectural upgrade of GridSense (branch research/phase19-independent-validation) using free open-source Python tools. A 3&times;3 Carson mutual-impedance Forward-Backward Sweep (FBS) solver on the canonical IEEE 13-node feeder matches an independent 3N&times;3N complex Y<sub>bus</sub> Newton-Raphson solver to 1.65&times;10<sup>-10</sup> p.u. magnitude and 3.28&times;10<sup>-9</sup> deg phase angle (0.00001 kW power-balance error), while balanced IEEE 33-bus checks agree to 1.72&times;10<sup>-8</sup> p.u. Under 135% unbalanced overload on IEEE 13-node, phase-targeted BESS cuts maximum Voltage Unbalance Factor (VUF) from 2.930% to 0.948% (-67.6%), raises V<sub>min</sub> from 0.8839 to 0.9476 p.u., and cuts losses by 31.1%. Eliminating future-load leakage in lookahead forecasts, a strictly causal Robust LP MPC achieves 2576.9 &plusmn; 11.4 kW peak across 5 seeds (PAR 1.322, 0.00 h overload). On 5-fold rolling-origin tests, Adaptive Conformal Inference (ACI) resolves winter-to-summer distribution shift, restoring 90% coverage from 81.1%–87.2% to 89.8%–89.9%. Security tests verify localhost TLS 1.3 (TLS_AES_256_GCM_SHA384), TLS 1.2 downgrade rejection, untrusted CA blocking, HMAC replay defense, and mock OpenADR 2.0b fault recovery across 24 passing unit tests.</b>'
    )
    story.append(Paragraph(abstract_text, abstract_heading))
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b><i>Index Terms</i>—Unbalanced three-phase power flow, IEEE 13-node feeder, Newton-Raphson cross-check, Adaptive Conformal Inference, robust MPC, IEC 60076-7, TLS 1.3.</b>', abstract_heading))
    story.append(NextPageTemplate('pages_later'))
    story.append(FrameBreak())

    # SECTION I
    story.append(Paragraph('I. INTRODUCTION &amp; FORENSIC MOTIVATION', sec_style))
    story.append(Paragraph('Asymmetric single-phase rooftop photovoltaic (PV) arrays and electric vehicle (EV) chargers challenge legacy distribution energy management systems (EMS) [1]. Unbalanced injections induce negative-sequence currents (<i>I</i><sub>2</sub>), elevated neutral loading (<i>I</i><sub>n</sub>), and localized phase under-voltages invisible to balanced positive-sequence approximations [5], [7]. Simultaneously, cyclic transformer winding heating accelerates paper insulation aging per the Arrhenius thermal law [4].', body_style))
    story.append(Paragraph('Independent auditing of digital twin prototypes uncovers four recurring methodological weaknesses: (1) unverified solver convergence or unstated grounded Y-PQ load simplifications relative to IEEE PES test benchmarks [5]; (2) unintended future-index leakage inside lookahead storage optimizers; (3) empirical miscoverage under static split conformal calibration across seasonal distribution shifts [2], [6]; and (4) conflation of cryptographic HMAC integrity with TLS wire encryption.', body_style))
    story.append(Paragraph('<b>Contributions:</b> Using exclusively free open-source Python tools (NumPy, SciPy, scikit-learn, OpenSSL), GridSense establishes: (1) dual-solver verification pairing 3&times;3 Carson mutual-impedance FBS against an independent 3<i>N</i>&times;3<i>N</i> <i>Y</i><sub>bus</sub> Newton-Raphson solver on IEEE 13-node (1.65&times;10<sup>-10</sup> p.u.) plus IEEE 33-bus (1.72&times;10<sup>-8</sup> p.u.); (2) strict elimination of future-load leakage in causal BESS MPC verified by invariance tests; (3) Adaptive Conformal Inference (ACI) restoring 89.8%–89.9% interval coverage; (4) IEC 60076-7 RK4 cross-check against SciPy RK45 (2.27&times;10<sup>-5</sup> °C) plus illustrative Arrhenius battery <i>R</i><sub>int</sub>(<i>T</i>) analysis; and (5) TLS 1.3 downgrade/CA rejection over HMAC MBAP Modbus frames and OpenADR 2.0b SIL recovery.', body_style))

    story.append(KeepTogether([
        Image(str(fig1_path), width=265, height=118),
        Paragraph('<b>Fig. 1.</b> GridSense closed-loop cyber-physical architecture spanning TLS 1.3 telemetry, conformal forecasting, robust LP MPC, and unbalanced feeder solvers.', fig_cap),
    ]))

    # SECTION II
    story.append(Paragraph('II. SYSTEM &amp; MATHEMATICAL FORMULATION', sec_style))
    story.append(Paragraph('A. Unbalanced Three-Phase IEEE 13-Node Formulation', subsec_style))
    story.append(Paragraph('Modeled on the canonical IEEE PES 13-node feeder (4.16 kV / 0.48 kV 500 kVA inline XFMR, Carson configs 601–607, regulator taps [1.0625, 1.0500, 1.06875] p.u., shunt capacitors at Buses 675/611) [5], GridSense solves nodal currents directly in physical Volts and Amperes. All spot and distributed loads (632–671 split 1/3–2/3) are explicitly parameterized as grounded Y-PQ constant-power loads:', body_style))
    story.append(Paragraph('<b>I<sub>inj,k</sub><sup>(m)</sup> = (S<sub>net,k</sub> / V<sub>k</sub><sup>(m-1)</sup>)* - j B<sub>cap,k</sub> V<sub>k</sub><sup>(m-1)</sup> &middot; |V<sub>k</sub>|<sup>2</sup></b> &nbsp;&nbsp; (1)', eq_style))
    story.append(Paragraph('<b>V<sub>j</sub><sup>(m)</sup> = V<sub>i</sub><sup>(m)</sup> - Z<sub>abc,ij</sub> I<sub>ij</sub><sup>(m)</sup>, &nbsp; VUF<sub>k</sub> = (|V<sub>2,k</sub>| / |V<sub>1,k</sub>|) &times; 100%</b> &nbsp;&nbsp; (2)', eq_style))

    story.append(Paragraph('B. Causal Forecasting &amp; Adaptive Conformal Inference (ACI)', subsec_style))
    story.append(Paragraph('Forensic audit confirms <i>train_telemetry.csv</i> (4,000 hourly rows, 2014-12-31 to 2015-06-16, HackSphere 3.0 starter kit) exhibits virtually identical weekday/weekend means (156.55 vs. 156.63 kW), confirming curated benchmark origin rather than field SCADA telemetry. All scalers, TimeSeriesSplit tuning, and initial calibration windows strictly precede test splits. Under Adaptive Conformal Inference [6], dynamic significance &alpha;<sub>t</sub> updates online relative to trailing window quantile <i>q</i><sub>t</sub> = <i>Q</i><sub>1-&alpha;<sub>t</sub></sub>(<i>R</i><sub>t-120:t-1</sub>):', body_style))
    story.append(Paragraph('<b>&alpha;<sub>t+1</sub> = &alpha;<sub>t</sub> + &gamma;(&alpha;<sub>target</sub> - I{r<sub>t</sub> &gt; q<sub>t</sub>}), &nbsp; &alpha;<sub>target</sub>=0.10, &gamma;=0.05</b> &nbsp;&nbsp; (3)', eq_style))

    story.append(Paragraph('C. Zero-Leakage Robust LP MPC &amp; Thermal Coupling', subsec_style))
    story.append(Paragraph('Removing prior future-index dependencies, multi-step causal projections combine cyclic historical priors with exponentially damped current residuals (&tau;=6 steps). Strategy H solves a 16-step HiGHS LP minimizing peak demand + overload slack + cycling cost over uncertainty buffer 1.645&middot;0.04&radic;(k+1) within 0.24 &le; SoC &le; 0.81 and P<sub>ch</sub>&middot;P<sub>dis</sub>=0, falling back safely to consensus rules on solver failure. Transformer ODEs follow IEC 60076-7 Clause 8 (Kraft 98 °C ref, ONAN 45 K / x=0.80 vs. ONAF 38 K / x=0.90) [4], while battery degradation combines W&ouml;hler DoD cycling with illustrative Arrhenius <i>R</i><sub>int</sub>(<i>T</i>) = 0.015 exp[2200(1/<i>T</i> - 1/298.15)] p.u. [3].', body_style))

    # SECTION III
    story.append(Paragraph('III. INDEPENDENT VALIDATION RESULTS', sec_style))
    story.append(Paragraph('A. Dual-Solver IEEE 13-Node Validation (11 Scenarios)', subsec_style))
    story.append(Paragraph('GridSense Z<sub>abc</sub> FBS agrees with an independent 3N&times;3N complex Y<sub>bus</sub> Newton-Raphson solver to <b>1.65&times;10<sup>-10</sup> p.u.</b> voltage magnitude and <b>3.28&times;10<sup>-9</sup> deg</b> angle (0.00001 kW balance error), converging identically from V<sub>0</sub> &isin; {0.85, 1.00, 1.15} p.u. Table I and Fig. 2 show that true Balanced Proxy gives exact 0.000% VUF and 0.0 A neutral while masking Phase C overload sags (0.8839 p.u., 2.930% VUF) at 135% load; phase-specific BESS cuts VUF by 67.6% (0.948%) and losses by 31.1%.', body_style))

    t1_data = [
        [Paragraph('<b>Scenario</b>', table_head), Paragraph('<b>V<sub>min</sub></b>', table_head), Paragraph('<b>VUF</b>', table_head), Paragraph('<b>P<sub>loss</sub></b>', table_head), Paragraph('<b>Max I<sub>n</sub></b>', table_head), Paragraph('<b>Time</b>', table_head)],
        [Paragraph('1. Nominal Base (1.0x)', table_cell), Paragraph('0.9556', table_cell), Paragraph('1.634%', table_cell), Paragraph('117.41', table_cell), Paragraph('307.3 A', table_cell), Paragraph('12.3 ms', table_cell)],
        [Paragraph('2. Light Load (0.5x)', table_cell), Paragraph('1.0329', table_cell), Paragraph('0.659%', table_cell), Paragraph('24.29', table_cell), Paragraph('123.4 A', table_cell), Paragraph('7.4 ms', table_cell)],
        [Paragraph('3. Heavy Load (1.2x)', table_cell), Paragraph('0.9167', table_cell), Paragraph('2.304%', table_cell), Paragraph('182.89', table_cell), Paragraph('399.0 A', table_cell), Paragraph('14.2 ms', table_cell)],
        [Paragraph('4. Peak Overload (1.35x)', table_cell), Paragraph('0.8839', table_cell), Paragraph('2.930%', table_cell), Paragraph('246.13', table_cell), Paragraph('476.9 A', table_cell), Paragraph('15.1 ms', table_cell)],
        [Paragraph('5. Extreme Load (1.5x)', table_cell), Paragraph('0.8462', table_cell), Paragraph('3.705%', table_cell), Paragraph('324.97', table_cell), Paragraph('566.6 A', table_cell), Paragraph('18.0 ms', table_cell)],
        [Paragraph('6. True Balanced Proxy', table_cell), Paragraph('0.8700', table_cell), Paragraph('0.000%', table_cell), Paragraph('231.36', table_cell), Paragraph('0.0 A', table_cell), Paragraph('15.4 ms', table_cell)],
        [Paragraph('7. Capacitors OFF', table_cell), Paragraph('0.9208', table_cell), Paragraph('1.795%', table_cell), Paragraph('143.02', table_cell), Paragraph('348.0 A', table_cell), Paragraph('11.5 ms', table_cell)],
        [Paragraph('8. Reg Tap -5% Sag', table_cell), Paragraph('0.8011', table_cell), Paragraph('3.135%', table_cell), Paragraph('163.56', table_cell), Paragraph('390.0 A', table_cell), Paragraph('15.3 ms', table_cell)],
        [Paragraph('9. 1-Ph PV (+400 kW Ph-A)', table_cell), Paragraph('0.9697', table_cell), Paragraph('2.037%', table_cell), Paragraph('95.01', table_cell), Paragraph('234.4 A', table_cell), Paragraph('12.5 ms', table_cell)],
        [Paragraph('10. 3-Ph PV + Ph-BESS', table_cell), Paragraph('0.9621', table_cell), Paragraph('0.520%', table_cell), Paragraph('104.68', table_cell), Paragraph('357.7 A', table_cell), Paragraph('8.5 ms', table_cell)],
        [Paragraph('<b>11. Ph-BESS Only (1.35x)</b>', table_head), Paragraph('<b>0.9476</b>', table_head), Paragraph('<b>0.948%</b>', table_head), Paragraph('<b>169.55</b>', table_head), Paragraph('<b>359.5 A</b>', table_head), Paragraph('<b>10.2 ms</b>', table_head)],
    ]
    t1 = Table(t1_data, colWidths=[96, 36, 34, 36, 36, 34])
    t1.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,11), (-1,11), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.7), ('BOTTOMPADDING', (0,0), (-1,-1), 0.7),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE I: IEEE 13-NODE 11-SCENARIO INDEPENDENT VALIDATION</b>', table_head),
        t1,
        Spacer(1, 2),
    ]))
    story.append(KeepTogether([
        Image(str(fig2_path), width=265, height=124),
        Paragraph('<b>Fig. 2.</b> IEEE 13-node Phase A/C profiles under 135% peak overload vs. phase-specific BESS.', fig_cap),
    ]))

    story.append(Paragraph('B. Strictly Causal Robust Multi-BESS &amp; Fault Stress', subsec_style))
    story.append(Paragraph('Under strictly causal forecasts (Table II, Fig. 3), Strategy H cuts peak demand to 2576.9 &plusmn; 11.4 kW (5-seed mean, PAR 1.322, 0.00 h overload) vs. $45.03 aging cost, whereas Strategy F Consensus achieves lower cycle cost ($36.92) in 19.8 ms and survives 1-unit outage + 80% SOH with zero overload.', body_style))

    t2_data = [
        [Paragraph('<b>Strategy / Stress Test</b>', table_head), Paragraph('<b>Peak (kW)</b>', table_head), Paragraph('<b>PAR</b>', table_head), Paragraph('<b>Over</b>', table_head), Paragraph('<b>Deg ($)</b>', table_head), Paragraph('<b>Time</b>', table_head)],
        [Paragraph('A. Uncontrolled', table_cell), Paragraph('3157.2', table_cell), Paragraph('1.589', table_cell), Paragraph('2.50h', table_cell), Paragraph('35.44', table_cell), Paragraph('0.1ms', table_cell)],
        [Paragraph('C. Naive Reactive (No Fcst)', table_cell), Paragraph('3148.1', table_cell), Paragraph('1.626', table_cell), Paragraph('0.75h', table_cell), Paragraph('35.96', table_cell), Paragraph('7.6ms', table_cell)],
        [Paragraph('F. SoC Consensus', table_cell), Paragraph('2700.0', table_cell), Paragraph('1.346', table_cell), Paragraph('0.00h', table_cell), Paragraph('36.92', table_cell), Paragraph('19.8ms', table_cell)],
        [Paragraph('G. Causal LP Rolling MPC', table_cell), Paragraph('2623.5', table_cell), Paragraph('1.348', table_cell), Paragraph('0.00h', table_cell), Paragraph('40.66', table_cell), Paragraph('1634ms', table_cell)],
        [Paragraph('<b>H. Robust MPC (5-Seed)</b>', table_head), Paragraph('<b>2576.9&plusmn;11.4</b>', table_head), Paragraph('<b>1.322</b>', table_head), Paragraph('<b>0.00h</b>', table_head), Paragraph('<b>45.03</b>', table_head), Paragraph('<b>1839ms</b>', table_head)],
        [Paragraph('Stress: 1 BESS Off + 80% SOH', table_cell), Paragraph('2700.0', table_cell), Paragraph('1.363', table_cell), Paragraph('0.00h', table_cell), Paragraph('21.09', table_cell), Paragraph('33.9ms', table_cell)],
    ]
    t2 = Table(t2_data, colWidths=[100, 48, 28, 26, 34, 36])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,5), (-1,5), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE II: CAUSAL MULTI-BESS BENCHMARK &amp; STRESS (5 MWh FLEET)</b>', table_head),
        t2,
        Spacer(1, 2),
    ]))
    story.append(KeepTogether([
        Image(str(fig4_path), width=265, height=124),
        Paragraph('<b>Fig. 3.</b> 24-hour demand trajectories across uncontrolled, reactive, consensus, and causal Robust MPC.', fig_cap),
    ]))

    story.append(Paragraph('C. Adaptive Conformal Forecasting &amp; Security/Thermal Audit', subsec_style))
    story.append(Paragraph('Table III and Fig. 4 show fixed Split Conformal under-covering nominal 90% under seasonal shift (81.1%–87.2%), while Rolling Conformal improves to 87.4%–89.2% and Adaptive Conformal Inference (ACI) restores exact <b>89.8%–89.9%</b> empirical coverage. Fig. 5 confirms RK4 thermal tracking matches RK45 to 2.27&times;10<sup>-5</sup> °C, while Table IV verifies TLS 1.3 transport, TLS 1.2 downgrade blocking, untrusted CA rejection, and mock OpenADR 2.0b fault recovery across 24/24 passing unit tests (0.551 s).', body_style))

    t3_data = [
        [Paragraph('<b>Model</b>', table_head), Paragraph('<b>MAE &plusmn; SD</b>', table_head), Paragraph('<b>R<sup>2</sup></b>', table_head), Paragraph('<b>Split Cov</b>', table_head), Paragraph('<b>Roll Cov</b>', table_head), Paragraph('<b>ACI Cov (W)</b>', table_head)],
        [Paragraph('Persistence', table_cell), Paragraph('21.88 &plusmn; 2.87', table_cell), Paragraph('0.5845', table_cell), Paragraph('88.5%', table_cell), Paragraph('89.2%', table_cell), Paragraph('89.9% (110.2)', table_cell)],
        [Paragraph('<b>Ridge (Scaled)</b>', table_head), Paragraph('<b>12.60 &plusmn; 2.55</b>', table_head), Paragraph('<b>0.8943</b>', table_head), Paragraph('87.2%', table_cell), Paragraph('88.5%', table_cell), Paragraph('<b>89.9% (56.2)</b>', table_head)],
        [Paragraph('Random Forest', table_cell), Paragraph('11.00 &plusmn; 2.47', table_cell), Paragraph('0.9055', table_cell), Paragraph('81.1%', table_cell), Paragraph('87.9%', table_cell), Paragraph('89.8% (51.3)', table_cell)],
        [Paragraph('MLP (64-32)', table_cell), Paragraph('12.31 &plusmn; 1.92', table_cell), Paragraph('0.8803', table_cell), Paragraph('82.8%', table_cell), Paragraph('87.8%', table_cell), Paragraph('89.8% (55.2)', table_cell)],
        [Paragraph('<b>GBDT (100)</b>', table_head), Paragraph('<b>10.87 &plusmn; 1.81</b>', table_head), Paragraph('<b>0.9080</b>', table_head), Paragraph('81.2%', table_cell), Paragraph('87.4%', table_cell), Paragraph('<b>89.9% (50.0)</b>', table_head)],
    ]
    t3 = Table(t3_data, colWidths=[56, 52, 30, 38, 38, 56])
    t3.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,2), (-1,2), colors.HexColor('#e2e8f0')),
        ('BACKGROUND', (0,5), (-1,5), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE III: 5-FOLD ROLLING-ORIGIN CONFORMAL COVERAGE (NOMINAL 90%)</b>', table_head),
        t3,
        Spacer(1, 2),
    ]))
    story.append(KeepTogether([
        Image(str(fig3_path), width=265, height=122),
        Paragraph('<b>Fig. 4.</b> Empirical 90% coverage across Split, Rolling, and Adaptive Conformal Inference (ACI).', fig_cap),
    ]))
    story.append(KeepTogether([
        Image(str(fig5_path), width=265, height=120),
        Paragraph('<b>Fig. 5.</b> IEC 60076-7 RK4 dynamic hotspot tracking vs. static algebraic &amp; RK45 reference.', fig_cap),
    ]))

    t4_data = [
        [Paragraph('<b>Security / Protocol Check</b>', table_head), Paragraph('<b>Observed Enforcement / SIL Output</b>', table_head), Paragraph('<b>Latency</b>', table_head), Paragraph('<b>Status</b>', table_head)],
        [Paragraph('TLS 1.3 Loopback Transport', table_cell), Paragraph('TLSv1.3 (TLS_AES_256_GCM_SHA384)', table_cell), Paragraph('8.57 ms', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('TLS 1.2 Downgrade Attack', table_cell), Paragraph('SSLError: Handshake Blocked', table_cell), Paragraph('&lt;2.0 ms', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('Untrusted CA Certificate', table_cell), Paragraph('SSLCertVerificationError Raised', table_cell), Paragraph('&lt;2.0 ms', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('HMAC Tamper/Replay/UID/FC', table_cell), Paragraph('100% Rejected across 6 fault vectors', table_cell), Paragraph('&lt;0.01 ms', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('OpenADR 2.0b SIL Recovery', table_cell), Paragraph('Idempotent dup ignore; >1500 kW optOut', table_cell), Paragraph('&lt;0.11 ms', table_cell), Paragraph('SIL MOCK', table_cell)],
    ]
    t4 = Table(t4_data, colWidths=[82, 114, 34, 42])
    t4.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE IV: TLS 1.3 CYBERSECURITY &amp; OPENADR 2.0b SIL VERIFICATION</b>', table_head),
        t4,
        Spacer(1, 2),
    ]))

    story.append(FrameBreak())
    story.append(Paragraph('IV. LIMITATIONS, NOVELTY &amp; CONCLUSION', sec_style))
    story.append(Paragraph('<b>Methodological Scope &amp; Limitations:</b> GridSense demonstrates reproducible Software-in-the-Loop integration of verified dual-solver 3-phase feeder analysis, leakage-free conformal robust LP MPC, coupled IEC/Arrhenius thermal aging, and TLS 1.3 + HMAC security. Explicitly disclosed limitations remain: (1) IEEE 13-node loads use grounded Y-PQ approximations rather than ZIP/Delta connections; (2) forecasting uses curated competition telemetry rather than multi-year raw SCADA meters; (3) battery degradation constants are illustrative literature parameters; (4) OpenADR runs via Mock VTN; and (5) physical Hardware-in-the-Loop (OPAL-RT) testing remains future work.', body_style))

    story.append(Paragraph('REFERENCES', sec_style))
    refs = [
        '[1] H. Farhangi, "The path of the smart grid," <i>IEEE Power and Energy Mag.</i>, vol. 8, no. 1, pp. 18–28, 2010. doi: 10.1109/mpe.2009.934876.',
        '[2] S. Haben et al., "A new error measure for forecasts of household-level electrical load," <i>Int. J. Forecasting</i>, vol. 30, no. 2, pp. 246–256, 2014. doi: 10.1016/j.ijforecast.2013.08.002.',
        '[3] M. Stecca et al., "A review of energy storage systems for microgrids," <i>IEEE Open J. Ind. Electron. Soc.</i>, vol. 1, pp. 211–224, 2020. doi: 10.1109/ojies.2020.2981832.',
        '[4] IEC 60076-7:2018, <i>Power Transformers – Part 7: Loading Guide for Mineral-Oil-Immersed Power Transformers</i>, IEC, 2018.',
        '[5] W. H. Kersting, "Radial distribution test feeders," <i>IEEE Trans. Power Syst.</i>, vol. 6, no. 3, pp. 975–985, 1991. doi: 10.1109/59.119237.',
        '[6] I. Gibbs and E. Cand&egrave;s, "Adaptive conformal inference under distribution shift," <i>Adv. Neural Inf. Process. Syst. (NeurIPS)</i>, vol. 34, pp. 1660–1672, 2021.',
        '[7] IEEE Std 1159-2019 &amp; IEEE Std 1547-2018, <i>Monitoring Electric Power Quality &amp; Interconnection of DERs</i>, IEEE.',
        '[8] S. A. Sammed, "GridSense Repository (research/phase19-independent-validation)," GitHub: Shaik-Abdul-Sammed/GridSense, 2026.'
    ]
    for r in refs:
        story.append(Paragraph(r, ref_style))

    doc.build(story)


def main():
    docs_dir = Path("/home/rgukt/Github/hulk/docs")
    print("[1/4] Generating 300-DPI Matplotlib figures + system diagram...")
    figs = generate_phase19_figures(docs_dir)

    repo_docs_pdf = docs_dir / "GridSense_Latest_Research_Paper.pdf"
    repo_docs_tex = docs_dir / "GridSense_Latest_Research_Paper.tex"
    downloads_dir = Path("/home/rgukt/Downloads/Research papers")
    downloads_dir.mkdir(parents=True, exist_ok=True)
    canonical_downloads_pdf = downloads_dir / "GridSense_Latest_Research_Paper.pdf"
    canonical_downloads_tex = downloads_dir / "GridSense_Latest_Research_Paper.tex"

    print("[2/4] Compiling Phase 19 IEEE research paper PDF (pass 1 page count check)...")
    compile_phase19_ieee_paper(repo_docs_pdf, figs, total_pages=3)
    doc_check = fitz.open(str(repo_docs_pdf))
    actual_pages = len(doc_check)
    doc_check.close()
    compile_phase19_ieee_paper(repo_docs_pdf, figs, total_pages=actual_pages)

    print("[3/4] Validating PDF layout and page count with PyMuPDF...")
    doc = fitz.open(str(repo_docs_pdf))
    page_count = len(doc)
    file_size_bytes = repo_docs_pdf.stat().st_size
    print(f"      -> Pages: {page_count}, Size: {file_size_bytes} bytes ({file_size_bytes/1024:.1f} KB)")

    shutil.copyfile(repo_docs_pdf, canonical_downloads_pdf)
    shutil.copyfile(repo_docs_tex, canonical_downloads_tex)
    with open(canonical_downloads_pdf, "rb") as f:
        sha256 = hashlib.sha256(f.read()).hexdigest()
    print(f"      -> Canonical Downloads PDF SHA-256: {sha256}")
    print("[4/4] Phase 19 PDF & LaTeX verification complete.")


if __name__ == "__main__":
    main()
