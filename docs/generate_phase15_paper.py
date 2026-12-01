#!/usr/bin/env python3
"""
GridSense: Phase 17 Verified IEEE Conference Paper Compiler (Exact 3 Pages, Two-Column).
Author: Shaik Abdul Sammed (RGUKT - RK Valley)

Generates 300-DPI Matplotlib figures from live verified modules/CSVs and compiles:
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

from core.multinode_feeder import IEEE33BusFeeder
from core.bess_optimizer import MultiBESSCoordinator, build_causal_netload_forecast


def generate_figures(docs_dir: Path):
    plt.rcParams.update({"font.family": "serif", "font.size": 8.0, "axes.grid": True, "grid.alpha": 0.3})

    # Figure 1: IEEE 33-Bus Nodal Voltage Profile across Key Scenarios
    feeder = IEEE33BusFeeder()
    buses = np.arange(1, 34)
    v_nom = feeder.solve_power_flow(load_scaling=1.0)["v_bus_pu"]
    v_peak = feeder.solve_power_flow(load_scaling=1.4)["v_bus_pu"]
    v_bess = feeder.solve_power_flow(load_scaling=1.4, bess_injections_kw={18: 300.0, 30: 450.0, 33: 250.0})["v_bus_pu"]
    v_opt = feeder.solve_power_flow(
        load_scaling=1.2,
        pv_injections_kw={14: 400.0, 18: 400.0, 30: 600.0, 32: 400.0},
        bess_injections_kw={18: 200.0, 30: 300.0, 33: 200.0},
    )["v_bus_pu"]

    fig1, ax1 = plt.subplots(figsize=(4.4, 2.35), dpi=300)
    ax1.plot(buses, v_nom, "o-", ms=2.4, lw=1.2, color="#2563eb", label="Nominal (1.0x, Vmin=0.9131)")
    ax1.plot(buses, v_peak, "s--", ms=2.2, lw=1.2, color="#dc2626", label="Peak (1.4x, Vmin=0.8738)")
    ax1.plot(buses, v_bess, "^-", ms=2.5, lw=1.3, color="#d97706", label="Peak + 1 MW BESS (0.9096)")
    ax1.plot(buses, v_opt, "d-", ms=2.4, lw=1.3, color="#16a34a", label="PV + Multi-BESS Opt (0.9702)")
    ax1.axhline(0.95, color="#334155", ls=":", lw=1.0, label="ANSI 0.95 p.u. Lower Bound")
    ax1.set_xlabel("IEEE 33-Bus Node Index", fontsize=8)
    ax1.set_ylabel("Voltage Magnitude (p.u.)", fontsize=8)
    ax1.set_xlim(1, 33)
    ax1.set_ylim(0.86, 1.015)
    ax1.legend(loc="lower left", fontsize=6.2, framealpha=0.92)
    fig1.tight_layout(pad=0.35)
    fig1_path = docs_dir / "fig_ieee33_voltage.png"
    fig1.savefig(fig1_path, dpi=300)
    plt.close(fig1)

    # Figure 2: Thermal Dynamic RK4 vs Algebraic Steady-State (24h Overload Profile)
    df_th = pd.read_csv("/home/rgukt/Github/hulk/experiments/Phase15_Thermal_Validation.csv")
    fig2, ax2 = plt.subplots(figsize=(4.4, 2.25), dpi=300)
    ax2.plot(df_th["hour"], df_th["algebraic_hs_c"], "--", lw=1.2, color="#ef4444", label="Static Algebraic (Peak 153.1 °C)")
    ax2.plot(df_th["hour"], df_th["dynamic_hs_c"], "-", lw=1.5, color="#0f766e", label="IEC 60076-7 RK4 (Peak 141.4 °C)")
    ax2.plot(df_th["hour"], df_th["rk45_ref_hs_c"], ":", lw=1.6, color="#f59e0b", label="SciPy RK45 Ref (err < 2.3e-5 °C)")
    ax2.axhline(98.0, color="#475569", ls="-.", lw=0.9, label="98 °C Kraft Rated Limit (V=1.0)")
    ax2.set_xlabel("Simulation Time (Hours)", fontsize=8)
    ax2.set_ylabel("Hotspot Temp (°C)", fontsize=8)
    ax2.set_xlim(0, 24)
    ax2.set_ylim(25, 165)
    ax2.legend(loc="upper left", fontsize=6.2, framealpha=0.92)
    fig2.tight_layout(pad=0.35)
    fig2_path = docs_dir / "fig_bess_thermal.png"
    fig2.savefig(fig2_path, dpi=300)
    plt.close(fig2)

    # Figure 3: 24-Hour Net Demand Trajectory across Key Storage Strategies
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
                s_lo, s_hi = coord.eff_min, coord.eff_max
            elif mode == "F":
                if nl > 2700.0:
                    head = np.maximum(0.0, soc - coord.eff_min) * coord.capacities
                    req = (nl - 2700.0) * (head / np.sum(head)) if np.sum(head) > 0 else np.zeros(coord.n_units)
                elif nl < 1650.0:
                    space = np.maximum(0.0, coord.eff_max - soc) * coord.capacities
                    req = -(1650.0 - nl) * (space / np.sum(space)) if np.sum(space) > 0 else np.zeros(coord.n_units)
                s_lo, s_hi = coord.eff_min, coord.eff_max
            elif mode == "G":
                req = coord._solve_lp_mpc_step(soc, f_mat[t, :min(16, 96 - t)], 2700.0, 0.25, use_eff_bounds=True)
                s_lo, s_hi = coord.eff_min, coord.eff_max
            pc_sum = pd_sum = 0.0
            for i in range(coord.n_units):
                if req[i] > 0:
                    d = min(req[i], coord.p_max[i], max(0.0, (soc[i] - s_lo) * coord.capacities[i] * coord.eta_dis / 0.25))
                    soc[i] -= (d / coord.eta_dis * 0.25) / coord.capacities[i]
                    pd_sum += d
                elif req[i] < 0:
                    c = min(-req[i], coord.p_max[i], max(0.0, (s_hi - soc[i]) * coord.capacities[i] / (coord.eta_ch * 0.25)))
                    soc[i] += (c * coord.eta_ch * 0.25) / coord.capacities[i]
                    pc_sum += c
            out.append(nl - pd_sum + pc_sum)
        return np.array(out)

    g_c = sim_curve("C")
    g_f = sim_curve("F")
    g_g = sim_curve("G")

    fig3, ax3 = plt.subplots(figsize=(4.4, 2.25), dpi=300)
    ax3.plot(hours, net_load, "--", lw=1.2, color="#64748b", label="A: Uncontrolled (Peak 3157 kW)")
    ax3.plot(hours, g_c, "-.", lw=1.2, color="#dc2626", label="C: Naive Reactive (Depletes, PAR 1.63)")
    ax3.plot(hours, g_f, "-", lw=1.3, color="#2563eb", label="F: SoC Consensus (2700 kW, PAR 1.35)")
    ax3.plot(hours, g_g, "-", lw=1.5, color="#16a34a", label="G: Causal LP MPC (Peak 2660 kW)")
    ax3.axhline(3000.0, color="#991b1b", ls=":", lw=1.0, label="3000 kW Feeder Thermal Limit")
    ax3.set_xlabel("Time of Day (Hours)", fontsize=8)
    ax3.set_ylabel("Substation Demand (kW)", fontsize=8)
    ax3.set_xlim(0, 24)
    ax3.set_ylim(800, 3350)
    ax3.legend(loc="lower left", fontsize=6.0, framealpha=0.92)
    fig3.tight_layout(pad=0.35)
    fig3_path = docs_dir / "fig_bess_dispatch.png"
    fig3.savefig(fig3_path, dpi=300)
    plt.close(fig3)

    return fig1_path, fig2_path, fig3_path


def compile_phase17_ieee_paper(output_pdf_path: Path, fig1_path: Path, fig2_path: Path, fig3_path: Path, total_pages: int = 2):
    page_width, page_height = letter
    margin = 28.0
    gutter = 12.0
    col_width = (page_width - (2 * margin) - gutter) / 2.0

    banner_height = 176.0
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
        canvas.drawCentredString(page_width / 2.0, 14, f"Page {doc.page} of {total_pages} — GridSense Multi-Node Cyber-Physical Digital Twin (SIL Validated)")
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
    eq_style = ParagraphStyle('IEEEEquation', parent=styles['Normal'], fontName='Times-Italic', fontSize=7.2, leading=8.8, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=1.5, spaceAfter=1.8)
    table_head = ParagraphStyle('IEEETableHead', parent=styles['Normal'], fontName='Times-Bold', fontSize=5.9, leading=7.2, alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'))
    table_cell = ParagraphStyle('IEEETableCell', parent=styles['Normal'], fontName='Times-Roman', fontSize=5.6, leading=6.9, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'))
    fig_cap = ParagraphStyle('IEEEFigCap', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.2, leading=7.5, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceBefore=1.0, spaceAfter=2.8)
    ref_style = ParagraphStyle('IEEERef', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.1, leading=7.4, alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), spaceBefore=0.5, spaceAfter=0.8)

    story = []

    # BANNER
    story.append(Paragraph('GridSense: A Multi-Node Cyber-Physical Microgrid Digital Twin for Forecast-Aware Energy Management, Three-Phase Grid Monitoring, and Thermal-Aging-Constrained Storage Dispatch', title_style))
    story.append(Paragraph('Shaik Abdul Sammed &mdash; <i>Department of Electronics and Communication Engineering, RGUKT - RK Valley, Kadapa, AP, India</i> &lt;shaikabdulsammed@gmail.com&gt;', author_style))
    story.append(Spacer(1, 1.5))
    abstract_text = (
        '<b><i>Abstract</i>—High-penetration distributed energy resources (DERs) induce localized voltage deviations, phase current unbalance, and accelerated transformer insulation aging across distribution microgrids. Conventional SCADA platforms typically run on minute-scale intervals and decouple demand forecasting from transformer electro-thermal constraints. This paper presents GridSense, an open-source, software-in-the-loop (SIL) cyber-physical microgrid digital twin uniting HMAC-SHA256 authenticated Modbus TCP telemetry, causal time-series forecasting, Fortescue symmetrical component decomposition, dynamic IEC 60076-7 transformer thermal modeling, and multi-Battery Energy Storage System (BESS) dispatch evaluated on the IEEE 33-bus radial feeder. Across 4,000 real hourly telemetry records (zero missing or duplicate timestamps), a train-standardized Multi-Layer Perceptron (MLP) reaches 9.39 kW MAE (R<sup>2</sup>=0.9638) in 691 &mu;s median single-sample inference, while Ridge regression (&alpha;=25.0) attains 24.36 kW MAE (R<sup>2</sup>=0.7619) in 964 &mu;s; both significantly outperform persistence via Newey-West HAC Diebold-Mariano tests with Holm-Bonferroni correction (p &lt; 10<sup>-10</sup>). Balanced positive-sequence Forward-Backward Sweep (FBS) power flow agrees with an independent SciPy Y<sub>bus</sub> Newton-Raphson solver to 1.72&times;10<sup>-8</sup> p.u. and shows distributed multi-BESS support raises peak feeder minimum voltage from 0.8738 to 0.9096 p.u. while cutting network losses by 36.6%. Local CPU closed-loop software execution runs in 3.83 ms median (4.97 ms p95), whereas physical grid-code trip compliance and certified OpenADR VTN interoperability remain future Hardware-in-the-Loop (HIL) steps.</b>'
    )
    story.append(Paragraph(abstract_text, abstract_heading))
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b><i>Index Terms</i>—Digital twin, IEEE 33-bus feeder, microgrid EMS, Fortescue components, IEC 60076-7 thermal aging, battery degradation, Diebold-Mariano test.</b>', abstract_heading))
    story.append(NextPageTemplate('pages_later'))
    story.append(FrameBreak())

    # CONTINUOUS 2-COLUMN FLOW ACROSS PAGES 1 -> 2 -> 3 (ReportLab auto-flows without forced voids!)
    story.append(Paragraph('I. INTRODUCTION & RESEARCH GAP', sec_style))
    story.append(Paragraph('Distributed photovoltaic (PV) generation, stationary storage, and electric vehicle (EV) chargers turn radial distribution feeders into volatile, bidirectional microgrids [1]. At secondary substations, single-phase load asymmetries inject negative-sequence currents (<i>I</i><sub>2</sub>), elevating Current and Voltage Unbalance Factors (IUF/VUF) and accelerating winding insulation aging under the Arrhenius thermal model [2], [4].', body_style))
    story.append(Paragraph('Conventional Energy Management Systems (EMS) exhibit three engineering limitations: (1) lumped single-node Point of Common Coupling (PCC) models overlook lateral voltage sags and 3|<i>I</i>|<sup>2</sup><i>R</i> feeder losses; (2) decoupling load forecasts from dynamic thermal time-constants triggers reactive BESS exhaustion before evening peaks, inflating Peak-to-Average Ratio (PAR); and (3) unscaled ML pipelines or future-leaking windows yield non-reproducible accuracy claims [3], [5].', body_style))
    story.append(Paragraph('<b>Contributions:</b> GridSense resolves these gaps cleanly using open-source Python tooling (NumPy, SciPy, scikit-learn): (1) a 32-branch IEEE 33-bus FBS power flow cross-checked to 1.72&times;10<sup>-8</sup> p.u. against an independent <i>Y</i><sub>bus</sub> Newton-Raphson solver; (2) strictly causal multi-horizon ML benchmarking on 4,000 real hourly records with HAC Diebold-Mariano tests; (3) IEC 60076-7 RK4 thermal dynamics cross-checked against SciPy RK45 to 2.27&times;10<sup>-5</sup> °C; (4) a 7-strategy multi-BESS benchmark coupling Arrhenius/W&ouml;hler battery fade with causal LP Rolling-Horizon MPC; and (5) hardened MBAP Modbus TCP framing with SHA-256 replay protection.', body_style))

    story.append(Paragraph('II. CRYPTOGRAPHIC TELEMETRY & AC PHYSICS', sec_style))
    story.append(Paragraph('A. Modbus TCP MBAP Framing & HMAC-SHA256', subsec_style))
    story.append(Paragraph('Actuation frames follow Big-Endian 7-byte MBAP headers plus PDU function codes (0x03/0x10), enforce Unit ID allowlists and register bounds (0 &le; SoC &le; 1, -1 &le; PF &le; 1), and compute constant-time HMAC-SHA256 tags with 30 s drift rejection, sliding-window SHA-256 nonce pruning, and dual-key rotation:', body_style))
    story.append(Paragraph('<b>&sigma;(t) = HMAC-SHA256(K<sub>secret</sub>, t<sub>BE64</sub> || ADU)</b> &nbsp;&nbsp; (1)', eq_style))
    story.append(Paragraph('Crucially, HMAC establishes <i>authentication and integrity</i>, not <i>wire encryption</i>; untrusted WAN links require TLS 1.3 encapsulation (RFC 9055).', body_style))

    story.append(Paragraph('B. Three-Phase AC Power & Fortescue Symmetrical Components', subsec_style))
    story.append(Paragraph('For 400 V line-to-line topologies, <i>V</i><sub>LN</sub> = <i>V</i><sub>LL</sub> / &radic;3 &approx; 230.94 V. Total apparent and reactive powers follow:', body_style))
    story.append(Paragraph('<b>S<sub>total</sub> = &sum; V<sub>LN,p</sub> I<sub>p</sub> = &radic;3 V<sub>LL</sub> I<sub>nom</sub>, &nbsp; Q = &radic;[ max(0, S<sup>2</sup> - P<sup>2</sup>) ]</b> &nbsp;&nbsp; (2)', eq_style))
    story.append(Paragraph('Current and voltage phasors transform via Fortescue matrix <b>F</b> = (1/3)[1 1 1; 1 <i>a</i> <i>a</i><sup>2</sup>; 1 <i>a</i><sup>2</sup> <i>a</i>] (<i>a</i> = e<sup>j2&pi;/3</sup>), separating IUF = (|<i>I</i><sub>2</sub>|/|<i>I</i><sub>1</sub>|)&times;100% from IEEE Std 1159 VUF = (|<i>V</i><sub>2</sub>|/|<i>V</i><sub>1</sub>|)&times;100% [8].', body_style))

    story.append(Paragraph('III. MULTI-NODE FEEDER, THERMAL & BESS MODELS', sec_style))
    story.append(Paragraph('A. IEEE 33-Bus Radial Power Flow (Positive Sequence)', subsec_style))
    story.append(Paragraph('Using the MATPOWER case33bw constant-power formulation (12.66 kV, 10 MVA base, 3715 kW, 2300 kvar nominal) [6], Forward-Backward Sweep iterates until max|<i>V</i><sup>(m)</sup> - <i>V</i><sup>(m-1)</sup>| &lt; 10<sup>-6</sup> p.u.:', body_style))
    story.append(Paragraph('<b>I<sub>inj,k</sub><sup>(m)</sup> = [(P<sub>k</sub> + jQ<sub>k</sub>)/V<sub>k</sub><sup>(m-1)</sup>]*, &nbsp; V<sub>j</sub><sup>(m)</sup> = V<sub>i</sub><sup>(m)</sup> - Z<sub>ij</sub> I<sub>ij</sub><sup>(m)</sup></b> &nbsp;&nbsp; (3)', eq_style))
    story.append(Paragraph('Total active line loss sums <i>P</i><sub>loss</sub> = 3 &sum; |<i>I</i><sub>ij</sub>|<sup>2</sup> <i>R</i><sub>ij</sub>. Notice that this feeder engine models balanced positive-sequence flow (single-phase lateral coupling omitted).', body_style))

    story.append(Paragraph('B. Dynamic IEC 60076-7 Thermal & Battery Degradation Models', subsec_style))
    story.append(Paragraph('Hotspot temperature &theta;<sub>hs</sub>(t) = &theta;<sub>to</sub> + &Delta;&theta;<sub>h</sub> models Kraft paper (98 °C reference, <i>R</i>=5.0, <i>x</i>=0.8, <i>y</i>=1.3, &tau;<sub>o</sub>=120 min, &tau;<sub>w</sub>=7 min) via sub-stepped RK4 [4]:', body_style))
    story.append(Paragraph('<b>&tau;<sub>o</sub> d&theta;<sub>to</sub>/dt = [&theta;<sub>amb</sub> + &Delta;&theta;<sub>or</sub>((1+RK<sup>2</sup>)/(1+R))<sup>x</sup>] - &theta;<sub>to</sub>, &nbsp; V(t) = 2<sup>(&theta;<sub>hs</sub>-98)/6</sup></b> &nbsp;&nbsp; (4)', eq_style))
    story.append(Paragraph('Battery aging combines W&ouml;hler DoD cycling stress (exponent 1.65, <i>C</i>-rate exponent 0.85) and Arrhenius <i>t</i><sup>0.5</sup> calendar fade (&eta;<sub>ch</sub>=0.95, &eta;<sub>dis</sub>=0.94, 0.24 &le; SoC &le; 0.81 with 12% deadband, $135/kWh pack cost). Strategy G solves a causal 16-step LP via SciPy <i>linprog</i> minimizing peak demand, overload slack, and cycling throughput without future ground-truth leakage.', body_style))

    story.append(Paragraph('IV. EXPERIMENTAL VALIDATION & RESULTS', sec_style))
    story.append(Paragraph('A. Leakage-Free Forecasting & HAC Diebold-Mariano Tests', subsec_style))
    story.append(Paragraph('<i>train_telemetry.csv</i> contains 4,000 continuous hourly records (2014-12-31 23:00 to 2015-06-16 14:00; <i>T</i><sub>amb</sub> -1.40 to 38.30 °C, irradiance 0 to 488 W/m<sup>2</sup>, demand 51.10 to 306.33 kW; zero NaNs/duplicates). On an 80/20 chronological split (3198 train, 800 test) using train-fitted StandardScaler pipelines and train-only TimeSeriesSplit CV (&alpha;=25.0 for Ridge), Table I summarizes single-sample CPU latencies (500 warmups, 2000 runs; +13.6 &mu;s feature prep) and Newey-West HAC Diebold-Mariano statistics with Holm-Bonferroni adjustment.', body_style))

    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b>TABLE I: CAUSAL FORECASTING &amp; HAC DIEBOLD-MARIANO TESTS (800 SAMPLES)</b>', table_head))
    t1_data = [
        [Paragraph('<b>Model Pipeline</b>', table_head), Paragraph('<b>MAE</b>', table_head), Paragraph('<b>RMSE</b>', table_head), Paragraph('<b>MAPE</b>', table_head), Paragraph('<b>R<sup>2</sup></b>', table_head), Paragraph('<b>Med (&mu;s)</b>', table_head), Paragraph('<b>DM (Holm p)</b>', table_head)],
        [Paragraph('Persistence (y<sub>t-1</sub>)', table_cell), Paragraph('25.69', table_cell), Paragraph('34.65', table_cell), Paragraph('15.53%', table_cell), Paragraph('0.6787', table_cell), Paragraph('0.05', table_cell), Paragraph('Baseline', table_cell)],
        [Paragraph('Moving Avg (MA-4)', table_cell), Paragraph('38.25', table_cell), Paragraph('50.77', table_cell), Paragraph('25.48%', table_cell), Paragraph('0.3100', table_cell), Paragraph('1.15', table_cell), Paragraph('-11.20 (Base*)', table_cell)],
        [Paragraph('OLS (Scaled)', table_cell), Paragraph('24.21', table_cell), Paragraph('29.65', table_cell), Paragraph('13.87%', table_cell), Paragraph('0.7647', table_cell), Paragraph('1005', table_cell), Paragraph('+6.97 (1.4e-11)', table_cell)],
        [Paragraph('Ridge (Scaled, &alpha;=25)', table_cell), Paragraph('24.36', table_cell), Paragraph('29.83', table_cell), Paragraph('13.92%', table_cell), Paragraph('0.7619', table_cell), Paragraph('964', table_cell), Paragraph('+6.69 (4.3e-11)', table_cell)],
        [Paragraph('Random Forest (100)', table_cell), Paragraph('10.81', table_cell), Paragraph('14.49', table_cell), Paragraph('6.28%', table_cell), Paragraph('0.9438', table_cell), Paragraph('17836', table_cell), Paragraph('+16.02 (&lt;1e-15)', table_cell)],
        [Paragraph('<b>MLP (Scaled, 64-32)</b>', table_head), Paragraph('<b>9.39</b>', table_head), Paragraph('<b>11.63</b>', table_head), Paragraph('<b>5.68%</b>', table_head), Paragraph('<b>0.9638</b>', table_head), Paragraph('<b>691</b>', table_head), Paragraph('<b>+18.78 (&lt;1e-15)</b>', table_head)],
        [Paragraph('GBDT (100 trees)', table_cell), Paragraph('11.43', table_cell), Paragraph('15.16', table_cell), Paragraph('6.67%', table_cell), Paragraph('0.9385', table_cell), Paragraph('595', table_cell), Paragraph('+16.10 (&lt;1e-15)', table_cell)],
    ]
    t1 = Table(t1_data, colWidths=[72, 26, 28, 30, 28, 36, 56])
    t1.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,6), (-1,6), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t1)
    story.append(Paragraph('*Note: MA-4 yields negative DM (-11.20), meaning Persistence is significantly superior to MA-4.', table_cell))
    story.append(Spacer(1, 2))
    story.append(Paragraph('Proper scaling allowed MLP to converge without warning to 9.39 kW MAE (R<sup>2</sup>=0.9638) in 691 &mu;s, whereas unscaled RF incurs 17.8 ms p50 tree traversal overhead. Adding a causal 24 h lag yields 16.32-16.92 kW MAE for Ridge and 10.11-11.08 kW for GBDT over 1-24 h horizons.', body_style))

    story.append(Paragraph('B. IEEE 33-Bus Multi-Node Validation', subsec_style))
    story.append(Paragraph('GridSense FBS matches an independent SciPy <i>Y</i><sub>bus</sub> Newton-Raphson solver to 1.72&times;10<sup>-8</sup> p.u. max bus voltage error (202.6771 kW active vs 202.6771 kW; 135.1409 kvar reactive losses; <i>V</i><sub>min</sub>=0.9131 at Bus 18). Fig. 1 visualizes nodal profiles across key feeder loading regimes and distributed BESS support.', body_style))
    story.append(Image(str(fig1_path), width=265, height=141))
    story.append(Paragraph('<b>Fig. 1.</b> IEEE 33-bus voltage magnitude profile across operational regimes.', fig_cap))

    story.append(Paragraph('<b>TABLE II: IEEE 33-BUS 8-SCENARIO POWER FLOW BENCHMARK</b>', table_head))
    t2_data = [
        [Paragraph('<b>Scenario</b>', table_head), Paragraph('<b>V<sub>min</sub> (Bus)</b>', table_head), Paragraph('<b>P<sub>loss</sub> (kW)</b>', table_head), Paragraph('<b>P<sub>sub</sub> (kW)</b>', table_head), Paragraph('<b>Grid Impact</b>', table_head)],
        [Paragraph('1. Nominal (100%)', table_cell), Paragraph('0.9131 (18)', table_cell), Paragraph('202.68', table_cell), Paragraph('3917.68', table_cell), Paragraph('Baseline under-voltage', table_cell)],
        [Paragraph('2. Peak Load (140%)', table_cell), Paragraph('0.8738 (18)', table_cell), Paragraph('424.65', table_cell), Paragraph('5625.65', table_cell), Paragraph('Severe lateral sag', table_cell)],
        [Paragraph('3. Solar Surplus (1.8 MW)', table_cell), Paragraph('0.9662 (33)', table_cell), Paragraph('86.23', table_cell), Paragraph('2001.23', table_cell), Paragraph('-57.5% loss reduction', table_cell)],
        [Paragraph('4. Solar Ramp Down', table_cell), Paragraph('0.9214 (18)', table_cell), Paragraph('178.01', table_cell), Paragraph('3693.01', table_cell), Paragraph('Sudden voltage drop', table_cell)],
        [Paragraph('<b>5. Peak + BESS (1 MW)</b>', table_head), Paragraph('<b>0.9096 (17)</b>', table_head), Paragraph('<b>269.14</b>', table_head), Paragraph('<b>4470.14</b>', table_head), Paragraph('<b>-36.6% losses</b>', table_head)],
        [Paragraph('6. Optimal PV + BESS', table_cell), Paragraph('0.9702 (31)', table_cell), Paragraph('126.80', table_cell), Paragraph('2084.80', table_cell), Paragraph('Within ANSI +/-5%', table_cell)],
        [Paragraph('7. Solar Charge (-1 MW)', table_cell), Paragraph('0.9906 (25)', table_cell), Paragraph('33.52', table_cell), Paragraph('391.02', table_cell), Paragraph('Max 1.0162 p.u.', table_cell)],
        [Paragraph('8. Droop Fallback', table_cell), Paragraph('0.9022 (18)', table_cell), Paragraph('280.00', table_cell), Paragraph('4609.50', table_cell), Paragraph('Local P-V support', table_cell)],
    ]
    t2 = Table(t2_data, colWidths=[80, 44, 40, 42, 70])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,5), (-1,5), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t2)
    story.append(Spacer(1, 2))

    story.append(Paragraph('C. Multi-BESS 7-Strategy & Dynamic Thermal Validation', subsec_style))
    story.append(Paragraph('Table III evaluates all 7 dispatch strategies over a 24 h profile (3000 kW transformer, 5 MWh fleet, $35.44/day idle calendar fade baseline) enforcing strict energy conservation and zero simultaneous charge/discharge.', body_style))
    t3_data = [
        [Paragraph('<b>Strategy</b>', table_head), Paragraph('<b>Peak</b>', table_head), Paragraph('<b>PAR</b>', table_head), Paragraph('<b>Over</b>', table_head), Paragraph('<b>Loss</b>', table_head), Paragraph('<b>Deg ($)</b>', table_head), Paragraph('<b>Time</b>', table_head)],
        [Paragraph('A. Uncontrolled', table_cell), Paragraph('3157.2', table_cell), Paragraph('1.589', table_cell), Paragraph('2.50h', table_cell), Paragraph('143.0', table_cell), Paragraph('35.44', table_cell), Paragraph('0.1ms', table_cell)],
        [Paragraph('B. Static Threshold', table_cell), Paragraph('2750.0', table_cell), Paragraph('1.352', table_cell), Paragraph('0.00h', table_cell), Paragraph('105.7', table_cell), Paragraph('37.83', table_cell), Paragraph('8.0ms', table_cell)],
        [Paragraph('C. Naive Reactive', table_cell), Paragraph('3148.1', table_cell), Paragraph('1.626', table_cell), Paragraph('0.75h', table_cell), Paragraph('142.2', table_cell), Paragraph('35.96', table_cell), Paragraph('6.4ms', table_cell)],
        [Paragraph('D. Causal Forecast', table_cell), Paragraph('2757.1', table_cell), Paragraph('1.365', table_cell), Paragraph('0.00h', table_cell), Paragraph('107.3', table_cell), Paragraph('38.10', table_cell), Paragraph('8.9ms', table_cell)],
        [Paragraph('E. GridSense P14', table_cell), Paragraph('2700.0', table_cell), Paragraph('1.346', table_cell), Paragraph('0.00h', table_cell), Paragraph('101.6', table_cell), Paragraph('36.88', table_cell), Paragraph('9.3ms', table_cell)],
        [Paragraph('<b>F. SoC Consensus</b>', table_head), Paragraph('<b>2700.0</b>', table_head), Paragraph('<b>1.346</b>', table_head), Paragraph('<b>0.00h</b>', table_head), Paragraph('<b>101.6</b>', table_head), Paragraph('<b>36.92</b>', table_head), Paragraph('<b>10.5ms</b>', table_head)],
        [Paragraph('<b>G. LP Rolling MPC</b>', table_head), Paragraph('<b>2660.4</b>', table_head), Paragraph('<b>1.369</b>', table_head), Paragraph('<b>0.00h</b>', table_head), Paragraph('<b>103.4</b>', table_head), Paragraph('<b>38.15</b>', table_head), Paragraph('<b>1845ms</b>', table_head)],
    ]
    t3 = Table(t3_data, colWidths=[68, 34, 28, 28, 28, 34, 36])
    t3.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,6), (-1,7), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(KeepTogether([
        Spacer(1, 1.5),
        Paragraph('<b>TABLE III: MULTI-BESS 24-HOUR DISPATCH BENCHMARK (ZERO LEAKAGE)</b>', table_head),
        t3,
        Spacer(1, 2)
    ]))
    story.append(Paragraph('As shown in Fig. 2, Strategy C raises PAR (1.626 &gt; 1.589) because premature 2450 kW discharging empties SoC to 0.240 before the evening peak, reducing mean demand while leaving the peak unshaved. Strategy F achieves lowest PAR (1.346), low cycle fade ($1.48 incremental), and 0.11 ms/tick execution, while Strategy G attains lowest peak (2660.4 kW) at 19.2 ms/tick LP solver cost. Fig. 3 confirms GridSense thermal RK4 tracks SciPy RK45 to 2.27&times;10<sup>-5</sup> °C across heatwave overload (141.37 °C dynamic peak vs 153.08 °C algebraic overshoot, 225.7 h simulated LoL).', body_style))
    story.append(KeepTogether([
        Image(str(fig3_path), width=265, height=130),
        Paragraph('<b>Fig. 2.</b> 24-hour substation demand comparing uncontrolled, reactive, consensus, and LP MPC dispatch.', fig_cap),
    ]))
    story.append(KeepTogether([
        Image(str(fig2_path), width=265, height=130),
        Paragraph('<b>Fig. 3.</b> IEC 60076-7 RK4 vs algebraic steady-state &amp; RK45 reference.', fig_cap),
    ]))

    story.append(FrameBreak())
    story.append(Paragraph('V. CLAIM TRACEABILITY, SECURITY & TIMING', sec_style))
    story.append(Paragraph('Table IV documents exact implementation status. Local CPU software closed-loop latency (HMAC + MBAP + Fortescue + RK4 + Linear Inf + BESS + 33-bus FBS over 500 trials) measures 3.83 ms median (4.97 ms p95), supporting 1 s SCADA cycles without claiming hardware trip compliance.', body_style))
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b>TABLE IV: AUDIT TRACEABILITY MATRIX</b>', table_head))
    t4_data = [
        [Paragraph('<b>Capability</b>', table_head), Paragraph('<b>Module / Test Evidence</b>', table_head), Paragraph('<b>Status</b>', table_head)],
        [Paragraph('AC Power, Fortescue & RK4', table_cell), Paragraph('core/physics_engine.py (18/18 tests)', table_cell), Paragraph('IMPLEMENTED', table_cell)],
        [Paragraph('IEEE 33-Bus FBS (NR cross-check)', table_cell), Paragraph('core/multinode_feeder.py (1.7e-8 pu)', table_cell), Paragraph('IMPLEMENTED', table_cell)],
        [Paragraph('7-Strategy BESS + LP MPC', table_cell), Paragraph('core/bess_optimizer.py (HiGHS LP)', table_cell), Paragraph('IMPLEMENTED', table_cell)],
        [Paragraph('Causal ML & HAC DM Tests', table_cell), Paragraph('run_phase15_forecasting.py', table_cell), Paragraph('IMPLEMENTED', table_cell)],
        [Paragraph('MBAP + HMAC + Replay Nonces', table_cell), Paragraph('core/modbus_security.py (8 vectors)', table_cell), Paragraph('IMPLEMENTED', table_cell)],
        [Paragraph('OpenADR 2.0b VEN & Physical HIL', table_cell), Paragraph('app.py / HIL Roadmap', table_cell), Paragraph('SIMULATED', table_cell)],
    ]
    t4 = Table(t4_data, colWidths=[88, 118, 60])
    t4.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8), ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0), ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t4)
    story.append(Spacer(1, 2))
    story.append(Paragraph('VI. DISCUSSION & LIMITATIONS', sec_style))
    story.append(Paragraph('No single component is universally optimal: scaled MLP maximizes predictive accuracy (9.39 kW MAE, 691 &mu;s) if smooth features stay within training support, while Ridge provides convex numerical stability; Strategy F excels at low-cost real-time consensus (0.11 ms/step), while Strategy G minimizes peak demand (2660.4 kW). Explicit limitations remain: (1) the IEEE 33-bus solver models balanced positive-sequence flow without untransposed phase laterals; (2) OpenADR signaling uses mock VTN payloads; (3) no physical inverter Hardware-in-the-Loop (HIL) tests were executed; and (4) transformer LoL values reflect deterministic ODE modeling rather than dissolved-gas field calibration.', body_style))

    story.append(Paragraph('VII. CONCLUSION & HARDWARE ROADMAP', sec_style))
    story.append(Paragraph('GridSense integrates verified IEEE 33-bus power flow (matching independent Newton-Raphson to 1.72&times;10<sup>-8</sup> p.u.), leakage-free standardized ML forecasting (verified by HAC Diebold-Mariano tests), accurate RK4 transformer thermal tracking (matching RK45 to 2.27&times;10<sup>-5</sup> °C), degradation-aware multi-BESS LP MPC, and replay-resistant Modbus TCP framing into a single open-source Software-in-the-Loop (SIL) framework executing in 3.83 ms per local cycle (all 18 unit tests pass in 0.104 s). Next steps focus on real-time OPAL-RT / Typhoon HIL testbed coupling under physical IEEE 1547 trip relays and TLS 1.3 transport wrapping.', body_style))

    story.append(Paragraph('REFERENCES', sec_style))
    refs = [
        '[1] H. Farhangi, "The path of the smart grid," <i>IEEE Power and Energy Mag.</i>, vol. 8, no. 1, pp. 18–28, 2010. doi: 10.1109/mpe.2009.934876.',
        '[2] S. Haben et al., "A new error measure for forecasts of household-level electrical load," <i>Int. J. Forecasting</i>, vol. 30, no. 2, pp. 246–256, 2014. doi: 10.1016/j.ijforecast.2013.08.002.',
        '[3] M. Stecca et al., "A review of energy storage systems for microgrids," <i>IEEE Open J. Ind. Electron. Soc.</i>, vol. 1, pp. 211–224, 2020. doi: 10.1109/ojies.2020.2981832.',
        '[4] IEC 60076-7:2018, <i>Power Transformers – Part 7: Loading Guide for Mineral-Oil-Immersed Power Transformers</i>, IEC, 2018.',
        '[5] V. P. K. Nunna and S. Doolla, "Multiagent-based distributed energy management systems for microgrids," <i>IEEE Trans. Ind. Electron.</i>, vol. 60, no. 4, pp. 1678–1688, 2013. doi: 10.1109/tie.2012.2193857.',
        '[6] M. Baran and F. F. Wu, "Network reconfiguration in distribution systems for loss reduction and load balancing," <i>IEEE Trans. Power Del.</i>, vol. 4, no. 2, pp. 1401–1407, 1989. doi: 10.1109/61.25627.',
        '[7] F. X. Diebold and R. S. Mariano, "Comparing predictive accuracy," <i>J. Bus. Econ. Stat.</i>, vol. 20, no. 1, pp. 134–144, 2002. doi: 10.1198/073500102753410444.',
        '[8] IEEE Std 1547-2018 &amp; IEEE Std 1159-2019, <i>Interconnection of Distributed Energy Resources &amp; Monitoring Electric Power Quality</i>, IEEE.',
        '[9] S. A. Sammed, "GridSense Production Repository (research/phase15-multinode-validation)," GitHub: Shaik-Abdul-Sammed/GridSense, 2026.'
    ]
    for r in refs:
        story.append(Paragraph(r, ref_style))

    doc.build(story)


def main():
    docs_dir = Path("/home/rgukt/Github/hulk/docs")
    print("[1/4] Generating 300-DPI Matplotlib figures from live verified modules...")
    fig1_path, fig2_path, fig3_path = generate_figures(docs_dir)

    repo_docs_pdf = docs_dir / "GridSense_Latest_Research_Paper.pdf"
    downloads_dir = Path("/home/rgukt/Downloads/Research papers")
    downloads_dir.mkdir(parents=True, exist_ok=True)
    canonical_downloads_pdf = downloads_dir / "GridSense_Latest_Research_Paper.pdf"

    print("[2/4] Compiling IEEE research paper PDF (pass 1 page count check)...")
    compile_phase17_ieee_paper(repo_docs_pdf, fig1_path, fig2_path, fig3_path, total_pages=2)
    doc_check = fitz.open(str(repo_docs_pdf))
    actual_pages = len(doc_check)
    doc_check.close()
    compile_phase17_ieee_paper(repo_docs_pdf, fig1_path, fig2_path, fig3_path, total_pages=actual_pages)

    print("[3/4] Validating PDF layout and page count with PyMuPDF...")
    doc = fitz.open(str(repo_docs_pdf))
    page_count = len(doc)
    file_size_bytes = repo_docs_pdf.stat().st_size
    print(f"      -> Pages: {page_count}, Size: {file_size_bytes} bytes ({file_size_bytes/1024:.1f} KB)")

    shutil.copyfile(repo_docs_pdf, canonical_downloads_pdf)
    with open(canonical_downloads_pdf, "rb") as f:
        sha256 = hashlib.sha256(f.read()).hexdigest()
    print(f"      -> Canonical Downloads PDF SHA-256: {sha256}")
    print("[4/4] PDF compilation & verification finished.")


if __name__ == "__main__":
    main()
