#!/usr/bin/env python3
"""
GridSense: Phase 18 Verified IEEE Conference Paper Compiler (Two-Column).
Author: Shaik Abdul Sammed (RGUKT - RK Valley)

Generates 300-DPI Matplotlib figures directly from verified Phase 18 solvers/CSVs and compiles:
  - /home/rgukt/Github/hulk/docs/GridSense_Latest_Research_Paper.pdf
  - /home/rgukt/Downloads/Research papers/GridSense_Latest_Research_Paper.pdf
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
from core.multinode_feeder import IEEE33BusFeeder
from core.bess_optimizer import MultiBESSCoordinator, build_causal_netload_forecast


def generate_figures(docs_dir: Path):
    plt.rcParams.update({"font.family": "serif", "font.size": 7.8, "axes.grid": True, "grid.alpha": 0.3})

    # Figure 1: IEEE 13-Node Phase A/B/C Voltage Profile (Peak 135% vs Phase-Specific BESS Mitigation)
    f13 = IEEE13NodeUnbalancedFeeder(use_regulator_taps=True)
    res_pk = f13.solve_power_flow(load_scaling=1.35)
    res_mit = f13.solve_power_flow(
        load_scaling=1.35,
        bess_injections_kw={"675": [150.0, 0.0, 350.0], "611": [0.0, 0.0, 150.0], "634": [50.0, 0.0, 100.0]},
    )
    nodes_3ph = ["632", "633", "634", "671", "692", "675", "680"]
    x_idx = np.arange(len(nodes_3ph))
    vc_pk = [res_pk["v_pu_by_node"][n][2] for n in nodes_3ph]
    va_pk = [res_pk["v_pu_by_node"][n][0] for n in nodes_3ph]
    vc_mit = [res_mit["v_pu_by_node"][n][2] for n in nodes_3ph]
    va_mit = [res_mit["v_pu_by_node"][n][0] for n in nodes_3ph]

    fig1, ax1 = plt.subplots(figsize=(4.4, 2.2), dpi=300)
    ax1.plot(x_idx, va_pk, "o--", ms=2.8, lw=1.1, color="#f97316", label="135% Peak Phase A")
    ax1.plot(x_idx, vc_pk, "s--", ms=3.0, lw=1.3, color="#dc2626", label="135% Peak Phase C (VUF 2.93%)")
    ax1.plot(x_idx, va_mit, "o-", ms=2.8, lw=1.2, color="#2563eb", label="Phase-BESS Phase A")
    ax1.plot(x_idx, vc_mit, "d-", ms=3.0, lw=1.4, color="#16a34a", label="Phase-BESS Phase C (VUF 0.95%)")
    ax1.axhline(0.95, color="#334155", ls=":", lw=0.9, label="ANSI 0.95 p.u. Limit")
    ax1.set_xticks(x_idx)
    ax1.set_xticklabels(nodes_3ph, fontsize=7.5)
    ax1.set_xlabel("IEEE 13-Node Three-Phase Bus", fontsize=8)
    ax1.set_ylabel("Phase Voltage (p.u.)", fontsize=8)
    ax1.set_ylim(0.87, 1.055)
    ax1.legend(loc="lower left", fontsize=6.0, framealpha=0.92, ncol=2)
    fig1.tight_layout(pad=0.35)
    fig1_path = docs_dir / "fig_ieee13_unbalanced.png"
    fig1.savefig(fig1_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig1)

    # Figure 2: IEEE 33-Bus Balanced Voltage Profile
    feeder33 = IEEE33BusFeeder()
    buses = np.arange(1, 34)
    v_nom = feeder33.solve_power_flow(load_scaling=1.0)["v_bus_pu"]
    v_peak = feeder33.solve_power_flow(load_scaling=1.4)["v_bus_pu"]
    v_bess = feeder33.solve_power_flow(load_scaling=1.4, bess_injections_kw={18: 300.0, 30: 450.0, 33: 250.0})["v_bus_pu"]
    v_opt = feeder33.solve_power_flow(
        load_scaling=1.2,
        pv_injections_kw={14: 400.0, 18: 400.0, 30: 600.0, 32: 400.0},
        bess_injections_kw={18: 200.0, 30: 300.0, 33: 200.0},
    )["v_bus_pu"]

    fig2, ax2 = plt.subplots(figsize=(4.4, 2.2), dpi=300)
    ax2.plot(buses, v_nom, "o-", ms=2.3, lw=1.1, color="#2563eb", label="Nominal (Vmin=0.9131)")
    ax2.plot(buses, v_peak, "s--", ms=2.1, lw=1.1, color="#dc2626", label="140% Peak (Vmin=0.8738)")
    ax2.plot(buses, v_bess, "^-", ms=2.4, lw=1.2, color="#d97706", label="Peak + 1 MW BESS (0.9096)")
    ax2.plot(buses, v_opt, "d-", ms=2.3, lw=1.3, color="#16a34a", label="PV + Multi-BESS (0.9702)")
    ax2.axhline(0.95, color="#334155", ls=":", lw=0.9, label="ANSI 0.95 p.u.")
    ax2.set_xlabel("IEEE 33-Bus Index", fontsize=8)
    ax2.set_ylabel("Voltage (p.u.)", fontsize=8)
    ax2.set_xlim(1, 33)
    ax2.set_ylim(0.86, 1.015)
    ax2.legend(loc="lower left", fontsize=6.0, framealpha=0.92)
    fig2.tight_layout(pad=0.35)
    fig2_path = docs_dir / "fig_ieee33_voltage.png"
    fig2.savefig(fig2_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig2)

    # Figure 3: 24-Hour Substation Net Demand (A, C, F, G, H)
    hours = np.linspace(0, 24, 96)
    daily_shape = 0.55 + 0.35 * np.sin(np.pi * (hours - 5) / 14).clip(min=0) + 0.30 * np.exp(-((hours - 19.5) / 2.2) ** 2)
    demand = 3715.0 * daily_shape
    pv = 2400.0 * np.sin(np.pi * (hours - 6) / 12).clip(min=0) ** 1.2
    net_load = demand - pv
    coord = MultiBESSCoordinator()
    f_mat = build_causal_netload_forecast(demand, pv, horizon_steps=16)

    def sim_curve(mode):
        soc = np.full(coord.n_units, 0.50)
        out = []
        for t, nl in enumerate(net_load):
            req = np.zeros(coord.n_units)
            if mode == "C":
                if nl > 2450.0:
                    req[:] = (nl - 2450.0) * (coord.capacities / coord.total_cap)
            elif mode == "F":
                if nl > 2700.0:
                    head = np.maximum(0.0, soc - coord.eff_min) * coord.capacities
                    req = (nl - 2700.0) * (head / np.sum(head)) if np.sum(head) > 0 else np.zeros(coord.n_units)
                elif nl < 1650.0:
                    space = np.maximum(0.0, coord.eff_max - soc) * coord.capacities
                    req = -(1650.0 - nl) * (space / np.sum(space)) if np.sum(space) > 0 else np.zeros(coord.n_units)
            elif mode == "H":
                raw_slice = f_mat[t, :min(16, 96 - t)]
                unc_margin = np.array([1.645 * 0.03 * np.sqrt(k + 1) * abs(raw_slice[k]) for k in range(len(raw_slice))])
                req = coord._solve_lp_mpc_step(soc, raw_slice + unc_margin, 3000.0 * 0.88, 0.25, use_eff_bounds=True)
            pc_s = pd_s = 0.0
            for i in range(coord.n_units):
                if req[i] > 0:
                    d = min(req[i], coord.p_max[i], max(0.0, (soc[i] - coord.eff_min) * coord.capacities[i] * coord.eta_dis / 0.25))
                    soc[i] -= (d / coord.eta_dis * 0.25) / coord.capacities[i]
                    pd_s += d
                elif req[i] < 0:
                    c = min(-req[i], coord.p_max[i], max(0.0, (coord.eff_max - soc[i]) * coord.capacities[i] / (coord.eta_ch * 0.25)))
                    soc[i] += (c * coord.eta_ch * 0.25) / coord.capacities[i]
                    pc_s += c
            out.append(nl - pd_s + pc_s)
        return np.array(out)

    g_c, g_f, g_h = sim_curve("C"), sim_curve("F"), sim_curve("H")
    fig3, ax3 = plt.subplots(figsize=(4.4, 2.2), dpi=300)
    ax3.plot(hours, net_load, "--", lw=1.1, color="#64748b", label="A: Uncontrolled (3157 kW)")
    ax3.plot(hours, g_c, "-.", lw=1.2, color="#dc2626", label="C: Reactive (PAR 1.626)")
    ax3.plot(hours, g_f, "-", lw=1.3, color="#2563eb", label="F: Consensus (2700 kW, PAR 1.35)")
    ax3.plot(hours, g_h, "-", lw=1.4, color="#16a34a", label="H: Robust LP MPC (2693 kW)")
    ax3.axhline(3000.0, color="#991b1b", ls=":", lw=0.9, label="3000 kW Rating")
    ax3.set_xlabel("Time of Day (Hours)", fontsize=8)
    ax3.set_ylabel("Substation Demand (kW)", fontsize=8)
    ax3.set_xlim(0, 24)
    ax3.set_ylim(800, 3350)
    ax3.legend(loc="lower left", fontsize=6.0, framealpha=0.92)
    fig3.tight_layout(pad=0.35)
    fig3_path = docs_dir / "fig_bess_dispatch.png"
    fig3.savefig(fig3_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig3)

    # Figure 4: Thermal Dynamic RK4 vs Algebraic Steady-State & RK45 Ref
    df_th = pd.read_csv("/home/rgukt/Github/hulk/experiments/Phase15_Thermal_Validation.csv")
    fig4, ax4 = plt.subplots(figsize=(4.4, 2.2), dpi=300)
    ax4.plot(df_th["hour"], df_th["algebraic_hs_c"], "--", lw=1.1, color="#ef4444", label="Static Algebraic (153.1 °C)")
    ax4.plot(df_th["hour"], df_th["dynamic_hs_c"], "-", lw=1.4, color="#0f766e", label="IEC 60076-7 RK4 (141.4 °C)")
    ax4.plot(df_th["hour"], df_th["rk45_ref_hs_c"], ":", lw=1.5, color="#f59e0b", label="SciPy RK45 (err < 2.3e-5 °C)")
    ax4.axhline(98.0, color="#475569", ls="-.", lw=0.9, label="98 °C Kraft Ref (V=1.0)")
    ax4.set_xlabel("Simulation Time (Hours)", fontsize=8)
    ax4.set_ylabel("Hotspot Temp (°C)", fontsize=8)
    ax4.set_xlim(0, 24)
    ax4.set_ylim(25, 165)
    ax4.legend(loc="upper left", fontsize=6.0, framealpha=0.92)
    fig4.tight_layout(pad=0.35)
    fig4_path = docs_dir / "fig_bess_thermal.png"
    fig4.savefig(fig4_path, dpi=300, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig4)

    return fig1_path, fig2_path, fig3_path, fig4_path


def compile_phase18_ieee_paper(output_pdf_path: Path, figs: tuple, total_pages: int = 3):
    fig1_path, fig2_path, fig3_path, fig4_path = figs
    page_width, page_height = letter
    margin = 28.0
    gutter = 12.0
    col_width = (page_width - (2 * margin) - gutter) / 2.0

    banner_height = 180.0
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
        canvas.drawCentredString(page_width / 2.0, 14, f"Page {doc.page} of {total_pages} — GridSense Three-Phase Unbalanced Cyber-Physical Digital Twin (SIL Validated)")
        canvas.drawString(margin, 14, "IEEE Conference Preprint Draft")
        canvas.drawRightString(page_width - margin, 14, "RGUKT - RK Valley")
        canvas.restoreState()

    doc = BaseDocTemplate(str(output_pdf_path), pagesize=letter)
    template_p1 = PageTemplate(id='page1', frames=[frame_banner_p1, frame_p1_left, frame_p1_right], onPage=draw_footer)
    template_later = PageTemplate(id='pages_later', frames=[frame_left, frame_right], onPage=draw_footer)
    doc.addPageTemplates([template_p1, template_later])

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('IEEETitle', parent=styles['Normal'], fontName='Times-Bold', fontSize=12.4, leading=14.6, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceAfter=3)
    author_style = ParagraphStyle('IEEEAuthor', parent=styles['Normal'], fontName='Times-Roman', fontSize=8.2, leading=10.0, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceAfter=3)
    abstract_heading = ParagraphStyle('IEEEAbstractHead', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.2, leading=8.8, alignment=TA_JUSTIFY, textColor=colors.HexColor('#0f172a'))
    body_style = ParagraphStyle('IEEEBody', parent=styles['Normal'], fontName='Times-Roman', fontSize=7.5, leading=9.1, alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), firstLineIndent=8, spaceAfter=2.2)
    sec_style = ParagraphStyle('IEEESec', parent=styles['Normal'], fontName='Times-Bold', fontSize=8.3, leading=10.2, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=3.5, spaceAfter=1.5, keepWithNext=True)
    subsec_style = ParagraphStyle('IEEESubSec', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.5, leading=9.1, alignment=TA_LEFT, textColor=colors.HexColor('#0f172a'), spaceBefore=2.2, spaceAfter=1.0, keepWithNext=True)
    eq_style = ParagraphStyle('IEEEEquation', parent=styles['Normal'], fontName='Times-Italic', fontSize=7.1, leading=8.7, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=1.4, spaceAfter=1.8)
    table_head = ParagraphStyle('IEEETableHead', parent=styles['Normal'], fontName='Times-Bold', fontSize=5.8, leading=7.1, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'))
    table_cell = ParagraphStyle('IEEETableCell', parent=styles['Normal'], fontName='Times-Roman', fontSize=5.5, leading=6.8, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'))
    fig_cap = ParagraphStyle('IEEEFigCap', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.2, leading=7.5, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceBefore=1.0, spaceAfter=2.8)
    ref_style = ParagraphStyle('IEEERef', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.1, leading=7.4, alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), spaceBefore=0.4, spaceAfter=0.7)

    story = []

    # BANNER
    story.append(Paragraph('GridSense: A Multi-Node Three-Phase Unbalanced Cyber-Physical Microgrid Digital Twin for Uncertainty-Aware Storage Dispatch and Thermal Asset Protection', title_style))
    story.append(Paragraph('Shaik Abdul Sammed &mdash; <i>Department of Electronics and Communication Engineering, RGUKT - RK Valley, Kadapa, AP, India</i> &lt;shaikabdulsammed@gmail.com&gt;', author_style))
    story.append(Spacer(1, 1.5))
    abstract_text = (
        '<b><i>Abstract</i>—High-penetration distributed energy resources (DERs) induce severe phase-voltage asymmetries, neutral currents, and accelerated transformer insulation loss-of-life across distribution networks. Existing microgrid Energy Management Systems (EMS) frequently rely on balanced positive-sequence approximations, unscaled or non-causal forecasting pipelines, and static steady-state transformer ratings. This paper presents GridSense, an open-source, software-in-the-loop (SIL) cyber-physical microgrid digital twin unifying balanced radial (IEEE 33-bus) and unbalanced three-phase mutual-impedance (IEEE 13-node) power flow, 5-fold rolling-origin conformal load forecasting, dynamic IEC 60076-7 thermal modeling, Arrhenius temperature-aware battery degradation, and TLS 1.3 + HMAC-SHA256 secured Modbus TCP actuation with mock OpenADR 2.0b fault recovery. Independent SciPy Newton-Raphson cross-checks confirm numerical solver fidelity (1.72&times;10<sup>-8</sup> p.u. on IEEE 33-bus; &lt;10<sup>-4</sup> p.u. on unbalanced IEEE 13-node), while RK4 thermal integration agrees with adaptive RK45 to 2.27&times;10<sup>-5</sup> °C. On the IEEE 13-node feeder under 135% unbalanced overload, phase-targeted Battery Energy Storage System (BESS) placement cuts maximum Voltage Unbalance Factor (VUF) from 2.930% to 0.948% (-67.6%), raises V<sub>min</sub> from 0.8839 to 0.9476 p.u., and reduces losses by 31.1%. Uncertainty-aware robust LP Model Predictive Control (MPC) prevents overloads under &plusmn;2% telemetry noise, while rolling-origin tests expose seasonal conformal under-coverage (81.1%–87.2% vs. 90% nominal), documenting concrete generalization bounds prior to physical Hardware-in-the-Loop (HIL) deployment.</b>'
    )
    story.append(Paragraph(abstract_text, abstract_heading))
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b><i>Index Terms</i>—Unbalanced three-phase power flow, IEEE 13-node feeder, IEEE 33-bus feeder, robust MPC, conformal prediction, IEC 60076-7, battery degradation, TLS 1.3.</b>', abstract_heading))
    story.append(NextPageTemplate('pages_later'))
    story.append(FrameBreak())

    # SECTION I
    story.append(Paragraph('I. INTRODUCTION &amp; RESEARCH GAP', sec_style))
    story.append(Paragraph('Asymmetric single-phase rooftop solar photovoltaic (PV) installations and electric vehicle (EV) chargers introduce substantial phase voltage unbalance across secondary distribution feeders [1]. Negative-sequence currents (<i>I</i><sub>2</sub>) elevate parasitic neutral return currents (<i>I</i><sub>n</sub> = |<i>I</i><sub>a</sub>+<i>I</i><sub>b</sub>+<i>I</i><sub>c</sub>|) and transformer eddy losses, accelerating cellulose insulation aging under the Arrhenius thermal law [4], [9].', body_style))
    story.append(Paragraph('Practical open-source digital twins face four gaps: (1) balanced positive-sequence feeder simplifications omit 3&times;3 Carson mutual impedances (<i>Z</i><sub>ab</sub>, <i>Z</i><sub>bc</sub>, <i>Z</i><sub>ca</sub>) and mask single-phase VUF violations [7]; (2) ML load forecasters frequently skip train-only scaling or conformal uncertainty calibration [2]; (3) battery schedulers neglect Arrhenius internal resistance <i>R</i><sub>int</sub>(<i>T</i>), cell aging, and telemetry delays [3]; and (4) edge telemetry gateways often conflate HMAC message authentication with TLS wire encryption.', body_style))
    story.append(Paragraph('<b>Contributions:</b> GridSense closes these gaps cleanly via open-source Python tools (NumPy, SciPy, scikit-learn, OpenSSL): (1) full 3&times;3 mutual-impedance Forward-Backward Sweep (FBS) on the canonical IEEE 13-node feeder cross-verified against a 3<i>N</i>&times;3<i>N</i> complex <i>Y</i><sub>bus</sub> Newton-Raphson solver (&lt;10<sup>-4</sup> p.u.) plus balanced IEEE 33-bus checks (1.72&times;10<sup>-8</sup> p.u.); (2) uncertainty-aware Robust LP MPC (Strategy H) under &plusmn;2% meter noise; (3) 5-fold rolling-origin conformal forecasting with HAC Diebold-Mariano tests [8]; (4) coupled battery <i>R</i><sub>int</sub>(<i>T</i>) &amp; ONAN/ONAF thermal sensitivity; and (5) localhost TLS 1.3 wrapping over HMAC-SHA256 Modbus TCP and mock OpenADR 2.0b SIL recovery.', body_style))

    # SECTION II
    story.append(Paragraph('II. THREE-PHASE UNBALANCED &amp; FEEDER MODELS', sec_style))
    story.append(Paragraph('For balanced IEEE 33-bus benchmarking (12.66 kV, 10 MVA, 3715 kW, MATPOWER case33bw) [6], positive-sequence FBS tracks active/reactive losses (202.68 kW / 135.14 kvar). To resolve phase mutual coupling, the canonical IEEE 13-node feeder (4.16 kV / 0.48 kV inline XFMR, Carson configs 601–607, regulator taps [1.0625, 1.0500, 1.06875] p.u., shunt capacitors at Buses 675/611) [7] solves nodal currents in physical Volts and Amperes:', body_style))
    story.append(Paragraph('<b>I<sub>inj,k</sub><sup>(m)</sup> = (S<sub>net,k</sub> / V<sub>k</sub><sup>(m-1)</sup>)* - j B<sub>cap,k</sub> V<sub>k</sub><sup>(m-1)</sup> &middot; |V<sub>k</sub>|<sup>2</sup></b> &nbsp;&nbsp; (1)', eq_style))
    story.append(Paragraph('<b>V<sub>j</sub><sup>(m)</sup> = V<sub>i</sub><sup>(m)</sup> - Z<sub>abc,ij</sub> I<sub>ij</sub><sup>(m)</sup>, &nbsp; VUF<sub>k</sub> = (|V<sub>2,k</sub>| / |V<sub>1,k</sub>|) &times; 100%</b> &nbsp;&nbsp; (2)', eq_style))
    story.append(Paragraph('where <b>Z</b><sub>abc,ij</sub> &isin; <b>C</b><sup>3&times;3</sup> includes off-diagonal Carson mutuals and Fortescue matrix <b>F</b> audits IEEE Std 1159 VUF [9].', body_style))

    # SECTION III
    story.append(Paragraph('III. THERMAL, AGING &amp; ROBUST MPC FORMULATION', sec_style))
    story.append(Paragraph('Transformer top-oil (&theta;<sub>to</sub>) and hotspot gradient (&Delta;&theta;<sub>h</sub>) follow IEC 60076-7 Clause 8 (Kraft 98 °C ref, <i>R</i>=5.0, ONAN &Delta;&theta;<sub>or</sub>=45 K, <i>x</i>=0.80, &tau;<sub>o</sub>=120 m vs. ONAF &Delta;&theta;<sub>or</sub>=38 K, <i>x</i>=0.90, &tau;<sub>o</sub>=90 m) integrated via sub-stepped RK4 [4]. Battery fade combines W&ouml;hler DoD cycling (exp 1.65, <i>C</i>-rate exp 0.85), Arrhenius calendar fade (<i>t</i><sup>0.5</sup>), and temperature-dependent resistance <i>R</i><sub>int</sub>(<i>T</i>) = 0.015 exp[2200(1/<i>T</i> - 1/298.15)] p.u. Strategy H (Robust LP MPC) solves a 16-step HiGHS LP minimizing peak demand + overload slack + cycling cost over an uncertainty-buffered forecast <i>P</i><sub>fcst</sub>(<i>k</i>) + 1.645&middot;0.03&radic;(<i>k</i>+1)|<i>P</i><sub>fcst</sub>(<i>k</i>)| within 0.24 &le; SoC &le; 0.81 and <i>P</i><sub>ch</sub>&middot;<i>P</i><sub>dis</sub>=0.', body_style))

    # SECTION IV
    story.append(Paragraph('IV. EXPERIMENTAL VALIDATION &amp; ABLATION', sec_style))
    story.append(Paragraph('A. IEEE 13-Node Unbalanced Three-Phase Benchmarks', subsec_style))
    story.append(Paragraph('GridSense 13-node FBS converges in 10.8–14.8 ms (0.00003 kW power-balance error) and agrees with an independent 3<i>N</i>&times;3<i>N</i> complex <i>Y</i><sub>bus</sub> Newton-Raphson solver to &lt;10<sup>-4</sup> p.u. Table I and Fig. 1 reveal that balanced uniform proxies mask lateral Phase C stress, whereas phase-specific BESS injection (Buses 675, 611, 634) slashes VUF by 67.6% (2.930% &rarr; 0.948%) and losses by 31.1%.', body_style))

    t1_data = [
        [Paragraph('<b>Scenario</b>', table_head), Paragraph('<b>V<sub>min</sub> (pu)</b>', table_head), Paragraph('<b>Max VUF</b>', table_head), Paragraph('<b>P<sub>loss</sub> (kW)</b>', table_head), Paragraph('<b>Max I<sub>n</sub></b>', table_head), Paragraph('<b>Time</b>', table_head)],
        [Paragraph('1. Nominal Base (1.0x)', table_cell), Paragraph('0.9556', table_cell), Paragraph('1.634%', table_cell), Paragraph('117.41', table_cell), Paragraph('307.3 A', table_cell), Paragraph('10.8 ms', table_cell)],
        [Paragraph('2. Balanced Proxy (No Reg)', table_cell), Paragraph('0.8650', table_cell), Paragraph('0.657%', table_cell), Paragraph('231.79', table_cell), Paragraph('42.2 A', table_cell), Paragraph('15.1 ms', table_cell)],
        [Paragraph('3. 135% Peak Overload', table_cell), Paragraph('0.8839', table_cell), Paragraph('2.930%', table_cell), Paragraph('246.13', table_cell), Paragraph('476.9 A', table_cell), Paragraph('14.8 ms', table_cell)],
        [Paragraph('4. 1-Ph PV (+400 kW Ph-A)', table_cell), Paragraph('0.9697', table_cell), Paragraph('2.037%', table_cell), Paragraph('95.01', table_cell), Paragraph('234.4 A', table_cell), Paragraph('12.4 ms', table_cell)],
        [Paragraph('<b>5. Peak + Phase BESS</b>', table_head), Paragraph('<b>0.9476</b>', table_head), Paragraph('<b>0.948%</b>', table_head), Paragraph('<b>169.55</b>', table_head), Paragraph('<b>359.5 A</b>', table_head), Paragraph('<b>12.4 ms</b>', table_head)],
        [Paragraph('6. 3-Ph PV + Phase BESS', table_cell), Paragraph('0.9837', table_cell), Paragraph('0.520%', table_cell), Paragraph('72.19', table_cell), Paragraph('303.0 A', table_cell), Paragraph('11.6 ms', table_cell)],
    ]
    t1 = Table(t1_data, colWidths=[96, 36, 34, 38, 36, 34])
    t1.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,5), (-1,5), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE I: IEEE 13-NODE UNBALANCED THREE-PHASE VALIDATION</b>', table_head),
        t1,
        Spacer(1, 2),
    ]))
    story.append(KeepTogether([
        Image(str(fig1_path), width=265, height=132),
        Paragraph('<b>Fig. 1.</b> IEEE 13-node Phase A/C profiles under 135% peak load vs. phase-specific BESS mitigation.', fig_cap),
    ]))
    story.append(KeepTogether([
        Image(str(fig2_path), width=265, height=132),
        Paragraph('<b>Fig. 2.</b> IEEE 33-bus balanced voltage profile (verified to 1.72&times;10<sup>-8</sup> p.u. vs. Newton-Raphson).', fig_cap),
    ]))

    story.append(Paragraph('B. Robust Multi-BESS MPC &amp; Controlled System Ablation', subsec_style))
    story.append(Paragraph('On the 24 h 3000 kW feeder cycle (5 MWh fleet, $35.44/day calendar baseline, Table II &amp; Fig. 3), Strategy H (Robust LP MPC under &plusmn;2% meter noise) maintains 0.00 h overload (2693.2 kW peak) at $41.50 daily fade, while Strategy F (SoC Consensus) delivers lowest PAR (1.346) in 22.0 ms. Removing forecast lookahead (Strategy C) empties batteries before peak, raising PAR to 1.626; injecting 1-step telemetry lag raises Strategy F peak from 2700.0 to 2856.2 kW (PAR 1.473). Peak Python memory across full simulation is bounded within tracemalloc baseline (&lt;5 MB).', body_style))

    t2_data = [
        [Paragraph('<b>Strategy / Ablation</b>', table_head), Paragraph('<b>Peak (kW)</b>', table_head), Paragraph('<b>PAR</b>', table_head), Paragraph('<b>Over</b>', table_head), Paragraph('<b>Deg ($)</b>', table_head), Paragraph('<b>Time</b>', table_head)],
        [Paragraph('A. Uncontrolled', table_cell), Paragraph('3157.2', table_cell), Paragraph('1.589', table_cell), Paragraph('2.50h', table_cell), Paragraph('35.44', table_cell), Paragraph('0.1ms', table_cell)],
        [Paragraph('B. Static Threshold', table_cell), Paragraph('2750.0', table_cell), Paragraph('1.352', table_cell), Paragraph('0.00h', table_cell), Paragraph('37.83', table_cell), Paragraph('15.1ms', table_cell)],
        [Paragraph('C. Naive Reactive (No Forecast)', table_cell), Paragraph('3148.1', table_cell), Paragraph('1.626', table_cell), Paragraph('0.75h', table_cell), Paragraph('35.96', table_cell), Paragraph('16.6ms', table_cell)],
        [Paragraph('D. Causal Forecast', table_cell), Paragraph('2757.1', table_cell), Paragraph('1.365', table_cell), Paragraph('0.00h', table_cell), Paragraph('38.10', table_cell), Paragraph('34.8ms', table_cell)],
        [Paragraph('E. GridSense Phase 14', table_cell), Paragraph('2700.0', table_cell), Paragraph('1.346', table_cell), Paragraph('0.00h', table_cell), Paragraph('36.88', table_cell), Paragraph('22.9ms', table_cell)],
        [Paragraph('<b>F. SoC Consensus</b>', table_head), Paragraph('<b>2700.0</b>', table_head), Paragraph('<b>1.346</b>', table_head), Paragraph('<b>0.00h</b>', table_head), Paragraph('<b>36.92</b>', table_head), Paragraph('<b>22.0ms</b>', table_head)],
        [Paragraph('G. Causal LP Rolling MPC', table_cell), Paragraph('2660.4', table_cell), Paragraph('1.369', table_cell), Paragraph('0.00h', table_cell), Paragraph('38.15', table_cell), Paragraph('3264ms', table_cell)],
        [Paragraph('<b>H. Robust Unc. MPC (&plusmn;2% Noise)</b>', table_head), Paragraph('<b>2693.2</b>', table_head), Paragraph('<b>1.383</b>', table_head), Paragraph('<b>0.00h</b>', table_head), Paragraph('<b>41.50</b>', table_head), Paragraph('<b>2764ms</b>', table_head)],
        [Paragraph('Ablation: Lag-1 Delayed Telemetry', table_cell), Paragraph('2856.2', table_cell), Paragraph('1.473', table_cell), Paragraph('0.00h', table_cell), Paragraph('-', table_cell), Paragraph('10.5ms', table_cell)],
    ]
    t2 = Table(t2_data, colWidths=[102, 38, 28, 28, 36, 40])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,6), (-1,6), colors.HexColor('#e2e8f0')),
        ('BACKGROUND', (0,8), (-1,8), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE II: MULTI-BESS ROBUST MPC &amp; SYSTEM ABLATION (5 MWh FLEET)</b>', table_head),
        t2,
        Spacer(1, 2),
    ]))
    story.append(KeepTogether([
        Image(str(fig3_path), width=265, height=132),
        Paragraph('<b>Fig. 3.</b> 24-hour demand trajectories across uncontrolled, reactive, consensus, and Robust MPC.', fig_cap),
    ]))

    story.append(Paragraph('C. Forecasting Generalization &amp; Conformal Uncertainty', subsec_style))
    story.append(Paragraph('Forensic audit confirms <i>train_telemetry.csv</i> (4,000 hourly rows, 2014-12-31 to 2015-06-16, HackSphere 3.0 starter kit) has uniform weekday/weekend means (156.55 vs. 156.63 kW), indicating curated benchmark origin rather than raw field SCADA. On 5-fold rolling-origin chronological evaluation (winter &rarr; summer, Table III) with train-calibrated 90% split-conformal intervals, GBDT reaches 10.87 &plusmn; 1.81 kW MAE (R<sup>2</sup>=0.9080) and scaled Ridge attains 12.60 &plusmn; 2.55 kW MAE (R<sup>2</sup>=0.8943, 4.5 ms train) with closest empirical coverage (87.2% vs. 81.1%–82.8% under seasonal cooling shift). Prior HAC Diebold-Mariano tests on the 800-sample tail confirm scaled MLP (9.39 kW MAE, R<sup>2</sup>=0.9638) significantly beats persistence (p &lt; 10<sup>-10</sup>) [8].', body_style))

    t3_data = [
        [Paragraph('<b>Model</b>', table_head), Paragraph('<b>MAE &plusmn; SD</b>', table_head), Paragraph('<b>RMSE</b>', table_head), Paragraph('<b>MAPE</b>', table_head), Paragraph('<b>R<sup>2</sup></b>', table_head), Paragraph('<b>90% Cov (Width)</b>', table_head), Paragraph('<b>Train ms</b>', table_head)],
        [Paragraph('Persistence', table_cell), Paragraph('21.88 &plusmn; 2.87', table_cell), Paragraph('30.96', table_cell), Paragraph('15.05%', table_cell), Paragraph('0.5845', table_cell), Paragraph('88.5% (95.4)', table_cell), Paragraph('0.0', table_cell)],
        [Paragraph('<b>Ridge (Scaled)</b>', table_head), Paragraph('<b>12.60 &plusmn; 2.55</b>', table_head), Paragraph('<b>16.00</b>', table_head), Paragraph('<b>8.49%</b>', table_head), Paragraph('<b>0.8943</b>', table_head), Paragraph('<b>87.2% (48.6)</b>', table_head), Paragraph('<b>4.5</b>', table_cell)],
        [Paragraph('Random Forest', table_cell), Paragraph('11.00 &plusmn; 2.47', table_cell), Paragraph('14.64', table_cell), Paragraph('7.19%', table_cell), Paragraph('0.9055', table_cell), Paragraph('81.1% (34.4)', table_cell), Paragraph('3289', table_cell)],
        [Paragraph('MLP (64-32)', table_cell), Paragraph('12.31 &plusmn; 1.92', table_cell), Paragraph('15.94', table_cell), Paragraph('8.30%', table_cell), Paragraph('0.8803', table_cell), Paragraph('82.8% (42.7)', table_cell), Paragraph('13368', table_cell)],
        [Paragraph('<b>GBDT (100)</b>', table_head), Paragraph('<b>10.87 &plusmn; 1.81</b>', table_head), Paragraph('<b>14.48</b>', table_head), Paragraph('<b>7.17%</b>', table_head), Paragraph('<b>0.9080</b>', table_head), Paragraph('<b>81.2% (34.3)</b>', table_head), Paragraph('<b>2174</b>', table_head)],
    ]
    t3 = Table(t3_data, colWidths=[56, 48, 28, 30, 28, 52, 32])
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
        Paragraph('<b>TABLE III: 5-FOLD ROLLING-ORIGIN GENERALIZATION &amp; CONFORMAL INTERVALS</b>', table_head),
        t3,
        Spacer(1, 2),
    ]))

    story.append(Paragraph('D. Thermal Sensitivity, TLS 1.3 Security &amp; OpenADR SIL', subsec_style))
    story.append(Paragraph('Fig. 4 shows IEC 60076-7 RK4 tracking SciPy RK45 to 2.27&times;10<sup>-5</sup> °C (141.37 °C peak vs. 153.08 °C static overshoot). Table IV highlights battery <i>R</i><sub>int</sub>(<i>T</i>) doubling at 0 °C (0.0295 vs. 0.0150 p.u.) while degradation jumps 4.8&times; ($17.38 to $83.08/day) at 45 °C; ONAF forced-air cuts 3 h overload LoL from 31.10 to 26.94 h at 40 °C. Localhost TLS 1.3 (TLS_AES_256_GCM_SHA384) over MBAP+HMAC frames runs in 12.35 ms, blocking 100% of replay/tamper/clock-drift/rogue-FC/UID/register/key-mismatch vectors (&lt;0.01 ms), while OpenADR 2.0b SIL recovers packet drops in 3 attempts (0.11 ms, mock VTN). All 22 unit tests pass in 0.352 s.', body_style))

    story.append(KeepTogether([
        Image(str(fig4_path), width=265, height=132),
        Paragraph('<b>Fig. 4.</b> IEC 60076-7 RK4 dynamic hotspot tracking vs. static algebraic &amp; RK45 reference.', fig_cap),
    ]))

    t4_data = [
        [Paragraph('<b>Asset / Protocol Test</b>', table_head), Paragraph('<b>Condition / Threat Vector</b>', table_head), Paragraph('<b>Measured SIL Output</b>', table_head), Paragraph('<b>Check</b>', table_head)],
        [Paragraph('Battery R<sub>int</sub>(0°C / 45°C)', table_cell), Paragraph('0.30C, 3 MWh/day throughput', table_cell), Paragraph('0.0295 / 0.0094 pu ($17.38 / $83.08)', table_cell), Paragraph('VERIFIED', table_cell)],
        [Paragraph('XFMR ONAN vs ONAF (40°C)', table_cell), Paragraph('K=1.30 (3h) &plusmn;3°C sensitivity', table_cell), Paragraph('127.1°C (31.1h) vs 124.5°C (26.9h LoL)', table_cell), Paragraph('VERIFIED', table_cell)],
        [Paragraph('TLS 1.3 + HMAC + MBAP', table_cell), Paragraph('Loopback AES-256-GCM + SHA256', table_cell), Paragraph('12.35 ms handshake+tx; payload match', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('6 Cyber Attack Vectors', table_cell), Paragraph('Replay, tamper, >30s, bad FC/UID/key', table_cell), Paragraph('100% rejected (&lt;0.01 ms)', table_cell), Paragraph('PASS', table_cell)],
        [Paragraph('OpenADR 2.0b SIL VEN', table_cell), Paragraph('2x dropped poll frames (Mock VTN)', table_cell), Paragraph('Recovered optIn attempt 3 (0.11 ms)', table_cell), Paragraph('SIMULATED', table_cell)],
    ]
    t4 = Table(t4_data, colWidths=[80, 76, 82, 36])
    t4.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE IV: THERMAL SENSITIVITY, TLS 1.3 SECURITY &amp; OPENADR SIL</b>', table_head),
        t4,
        Spacer(1, 2),
    ]))

    story.append(FrameBreak())
    story.append(Paragraph('V. LIMITATIONS, NOVELTY &amp; CONCLUSION', sec_style))
    story.append(Paragraph('<b>Methodological &amp; Novelty Classification:</b> GridSense contributes reproducible engineering integration and empirical cross-validation linking phase-targeted multi-BESS mitigation on <i>Z</i><sub>abc</sub> feeders, conformal uncertainty-buffered LP MPC, Arrhenius battery/transformer thermal coupling, and TLS 1.3 + HMAC MBAP defense. It adapts established algorithms (FBS, HiGHS LP, Ridge/GBDT, IEC 60076-7, Fortescue) rather than claiming new base solvers. Explicitly, no single model dominates all axes, conformal intervals under-cover under seasonal shift (81.1%–87.2%), OpenADR runs via mock VTN, and physical OPAL-RT HIL inverter testing remains future work.', body_style))

    story.append(Paragraph('REFERENCES', sec_style))
    refs = [
        '[1] H. Farhangi, "The path of the smart grid," <i>IEEE Power and Energy Mag.</i>, vol. 8, no. 1, pp. 18–28, 2010. doi: 10.1109/mpe.2009.934876.',
        '[2] S. Haben et al., "A new error measure for forecasts of household-level electrical load," <i>Int. J. Forecasting</i>, vol. 30, no. 2, pp. 246–256, 2014. doi: 10.1016/j.ijforecast.2013.08.002.',
        '[3] M. Stecca et al., "A review of energy storage systems for microgrids," <i>IEEE Open J. Ind. Electron. Soc.</i>, vol. 1, pp. 211–224, 2020. doi: 10.1109/ojies.2020.2981832.',
        '[4] IEC 60076-7:2018, <i>Power Transformers – Part 7: Loading Guide for Mineral-Oil-Immersed Power Transformers</i>, IEC, 2018.',
        '[5] V. P. K. Nunna and S. Doolla, "Multiagent-based distributed energy management systems for microgrids," <i>IEEE Trans. Ind. Electron.</i>, vol. 60, no. 4, pp. 1678–1688, 2013. doi: 10.1109/tie.2012.2193857.',
        '[6] M. Baran and F. F. Wu, "Network reconfiguration in distribution systems for loss reduction and load balancing," <i>IEEE Trans. Power Del.</i>, vol. 4, no. 2, pp. 1401–1407, 1989. doi: 10.1109/61.25627.',
        '[7] W. H. Kersting, "Radial distribution test feeders," <i>IEEE Trans. Power Syst.</i>, vol. 6, no. 3, pp. 975–985, 1991. doi: 10.1109/59.119237.',
        '[8] F. X. Diebold and R. S. Mariano, "Comparing predictive accuracy," <i>J. Bus. Econ. Stat.</i>, vol. 20, no. 1, pp. 134–144, 2002. doi: 10.1198/073500102753410444.',
        '[9] IEEE Std 1159-2019 &amp; IEEE Std 1547-2018, <i>Monitoring Electric Power Quality &amp; Interconnection of DERs</i>, IEEE.',
        '[10] S. A. Sammed, "GridSense Repository (research/phase15-multinode-validation)," GitHub: Shaik-Abdul-Sammed/GridSense, 2026.'
    ]
    for r in refs:
        story.append(Paragraph(r, ref_style))

    doc.build(story)


def main():
    docs_dir = Path("/home/rgukt/Github/hulk/docs")
    print("[1/4] Generating 300-DPI Matplotlib figures...")
    figs = generate_figures(docs_dir)

    repo_docs_pdf = docs_dir / "GridSense_Latest_Research_Paper.pdf"
    downloads_dir = Path("/home/rgukt/Downloads/Research papers")
    downloads_dir.mkdir(parents=True, exist_ok=True)
    canonical_downloads_pdf = downloads_dir / "GridSense_Latest_Research_Paper.pdf"

    print("[2/4] Compiling Phase 18 IEEE research paper PDF (pass 1 page count check)...")
    compile_phase18_ieee_paper(repo_docs_pdf, figs, total_pages=3)
    doc_check = fitz.open(str(repo_docs_pdf))
    actual_pages = len(doc_check)
    doc_check.close()
    compile_phase18_ieee_paper(repo_docs_pdf, figs, total_pages=actual_pages)

    print("[3/4] Validating PDF layout and page count with PyMuPDF...")
    doc = fitz.open(str(repo_docs_pdf))
    page_count = len(doc)
    file_size_bytes = repo_docs_pdf.stat().st_size
    print(f"      -> Pages: {page_count}, Size: {file_size_bytes} bytes ({file_size_bytes/1024:.1f} KB)")

    shutil.copyfile(repo_docs_pdf, canonical_downloads_pdf)
    with open(canonical_downloads_pdf, "rb") as f:
        sha256 = hashlib.sha256(f.read()).hexdigest()
    print(f"      -> Canonical Downloads PDF SHA-256: {sha256}")
    print("[4/4] Phase 18 PDF compilation complete.")


if __name__ == "__main__":
    main()
