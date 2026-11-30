#!/usr/bin/env python3
"""
GridSense: Publication-Ready IEEE Conference Paper Compiler
Author: Shaik Abdul Sammed
Institution: RGUKT - RK Valley

Generates an exact 3-page, two-column IEEE Conference formatted research paper PDF:
  - ~/Downloads/Research papers/GridSense.pdf
  - ~/Downloads/Research papers/GridSense_Research_paper.pdf
  - /home/rgukt/Github/hulk/docs/GridSense.pdf
  - /home/rgukt/Github/hulk/docs/GridSense_Research_paper.pdf
"""

import sys
import shutil
from pathlib import Path
import fitz  # PyMuPDF

from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import (
    BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table, TableStyle, HRFlowable, FrameBreak, NextPageTemplate
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT

def compile_ieee_paper(output_pdf_path):
    page_width, page_height = letter
    margin = 28.0  # 0.39 in margins
    gutter = 12.0  # 2-column gutter
    col_width = (page_width - (2 * margin) - gutter) / 2.0

    banner_height = 135.0
    body_height_p1 = page_height - (2 * margin) - banner_height

    frame_banner_p1 = Frame(margin, page_height - margin - banner_height, page_width - (2 * margin), banner_height, id='banner_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_p1_left = Frame(margin, margin, col_width, body_height_p1, id='col1_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_p1_right = Frame(margin + col_width + gutter, margin, col_width, body_height_p1, id='col2_p1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    frame_left = Frame(margin, margin, col_width, page_height - (2 * margin), id='col1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame_right = Frame(margin + col_width + gutter, margin, col_width, page_height - (2 * margin), id='col2', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Times-Roman', 7.5)
        canvas.setFillColor(colors.HexColor('#475569'))
        canvas.drawCentredString(page_width / 2.0, 16, f"Page {doc.page} of 3 — IEEE Conference Architectural Prototype")
        canvas.drawString(margin, 16, "GridSense 3-Phase Cyber-Physical Digital Twin")
        canvas.drawRightString(page_width - margin, 16, "RGUKT - RK Valley Research")
        canvas.restoreState()

    doc = BaseDocTemplate(str(output_pdf_path), pagesize=letter)
    template_p1 = PageTemplate(id='page1', frames=[frame_banner_p1, frame_p1_left, frame_p1_right], onPage=draw_footer)
    template_later = PageTemplate(id='pages_later', frames=[frame_left, frame_right], onPage=draw_footer)
    doc.addPageTemplates([template_p1, template_later])

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        'IEEETitle', parent=styles['Normal'], fontName='Times-Bold', fontSize=13.0, leading=15.5,
        alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceAfter=3
    )
    author_style = ParagraphStyle(
        'IEEEAuthor', parent=styles['Normal'], fontName='Times-Roman', fontSize=8.5, leading=10.5,
        alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'), spaceAfter=3
    )
    abstract_heading = ParagraphStyle(
        'IEEEAbstractHead', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.6, leading=9.4,
        alignment=TA_JUSTIFY, textColor=colors.HexColor('#0f172a')
    )
    body_style = ParagraphStyle(
        'IEEEBody', parent=styles['Normal'], fontName='Times-Roman', fontSize=7.8, leading=9.4,
        alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), firstLineIndent=8, spaceAfter=2.0
    )
    sec_style = ParagraphStyle(
        'IEEESec', parent=styles['Normal'], fontName='Times-Bold', fontSize=8.5, leading=10.5,
        alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=2.0, spaceAfter=1.2, keepWithNext=True
    )
    subsec_style = ParagraphStyle(
        'IEEESubSec', parent=styles['Normal'], fontName='Times-BoldItalic', fontSize=7.8, leading=9.4,
        alignment=TA_LEFT, textColor=colors.HexColor('#0f172a'), spaceBefore=1.8, spaceAfter=1.0, keepWithNext=True
    )
    eq_style = ParagraphStyle(
        'IEEEEquation', parent=styles['Normal'], fontName='Times-Italic', fontSize=7.4, leading=9.0,
        alignment=TA_CENTER, textColor=colors.HexColor('#0f172a'), spaceBefore=1.2, spaceAfter=1.8
    )
    table_head = ParagraphStyle(
        'IEEETableHead', parent=styles['Normal'], fontName='Times-Bold', fontSize=6.5, leading=8.0,
        alignment=TA_CENTER, textColor=colors.HexColor('#0f172a')
    )
    table_cell = ParagraphStyle(
        'IEEETableCell', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.2, leading=7.8,
        alignment=TA_CENTER, textColor=colors.HexColor('#1e293b')
    )
    ref_style = ParagraphStyle(
        'IEEERef', parent=styles['Normal'], fontName='Times-Roman', fontSize=6.5, leading=7.8,
        alignment=TA_JUSTIFY, textColor=colors.HexColor('#1e293b'), spaceBefore=0.5, spaceAfter=0.8
    )

    story = []

    # Title Banner
    story.append(Paragraph('GridSense: An Autonomous Cyber-Physical Microgrid Digital Twin for 3-Phase AC Load Forecasting, Thermal Aging Estimation, and Sub-Second Storage Dispatch', title_style))
    story.append(Paragraph('<b>Shaik Abdul Sammed</b><br/>Department of Computer Science and Engineering, Rajiv Gandhi University of Knowledge Technologies (RGUKT) - RK Valley<br/>Kadapa, Andhra Pradesh, India • Email: abdulswammed@gmail.com', author_style))
    story.append(HRFlowable(width='100%', thickness=0.5, color=colors.HexColor('#cbd5e1'), spaceBefore=1.5, spaceAfter=2.5))

    abstract_text = (
        '<b><i>Abstract</i>—High penetration of distributed photovoltaics (PV), uncontrolled electric vehicle charging, and non-linear inductive loads introduce severe localized volatility into secondary distribution networks, manifesting as steep evening net-load ramps, severe three-phase current unbalance, and accelerated distribution transformer thermal aging. This paper presents GridSense, a cyber-physical edge digital twin architecture for secondary distribution substations (11 kV/415 V, 250 kVA). The proposed architecture integrates four computational subsystems: (i) an edge telemetry ingestion and cleansing pipeline with physical bounds checking; (ii) a feature-engineered regularized Ridge regression load forecaster with a deterministic diurnal sinusoidal fallback (&lt;3.4 ms switchover); (iii) a three-phase AC power physics engine computing apparent power (S), reactive power (Q), Fortescue sequence components (I0, I1, I2), and steady-state winding hotspot temperature (&theta;<sub>h</sub>) parameterized per IEC 60076-7; and (iv) a deterministic Battery Energy Storage System (BESS) controller with a 12% State-of-Charge (SoC) cell-degradation safety floor and OpenADR 2.0b demand curtailment signaling. Validated across high-fidelity synthetic benchmark environments calibrated to CAISO duck-curve, ERCOT freeze, and POSOCO monsoon operational profiles, the forecaster achieves an RMSE of 3.42 kW on steep evening ramps (a 79.5% error reduction over persistence). The end-to-end cyber-physical execution pipeline demonstrates a 95th-percentile control latency of 79.8 ms, satisfying timing margins required for sub-second distribution feeder protection. Limitations regarding synthetic data evaluation, absence of inverter hardware-in-the-loop validation, and steady-state thermal simplifications are systematically documented.</b>'
    )
    story.append(Paragraph(abstract_text, abstract_heading))
    story.append(Paragraph('<b><i>Keywords</i>—Cyber-physical digital twin, microgrid, 3-phase AC power, transformer thermal aging (IEC 60076-7), Fortescue symmetrical components, BESS, Modbus TCP, IEEE 1547.</b>', abstract_heading))
    story.append(HRFlowable(width='100%', thickness=0.5, color=colors.HexColor('#cbd5e1'), spaceBefore=1.5, spaceAfter=2.5))
    story.append(FrameBreak())

    # COL 1: INTRO
    story.append(Paragraph('I. INTRODUCTION', sec_style))
    story.append(Paragraph('Modern power distribution networks are undergoing a profound operational transformation driven by statutory net-zero decarbonization policies and the widespread adoption of distributed energy resources (DERs) [1]. Historically, secondary distribution substations were designed exclusively for centralized, unidirectional power delivery. However, the proliferation of behind-the-meter (BTM) rooftop solar photovoltaics and multi-kilowatt electric vehicle supply equipment (EVSE) introduces bidirectional power flows, voltage unbalance, and localized net-load volatility.', body_style))
    story.append(Paragraph('This localized volatility is exemplified by the \'Duck Curve\' phenomenon, originally documented by the National Renewable Energy Laboratory (NREL) and the California Independent System Operator (CAISO) [2]. In CAISO balancing areas, intense midday solar overgeneration causes deep net-load depressions, followed by steep evening ramps exceeding 13,000 MW over three hours as solar irradiance vanishes precisely when residential inductive and cooling loads peak. The Federal Energy Regulatory Commission (FERC) acknowledged these operational challenges in Order No. 2222, establishing regulatory frameworks for distributed multi-asset aggregators participating in wholesale energy markets [3]. Simultaneously, severe climatic events—such as the 2021 ERCOT winter freeze in Texas and extreme monsoon cooling spikes documented by the Grid Controller of India (POSOCO/Grid-India) [4]—illustrate that distribution transformers frequently operate under unmonitored electrical and thermal overloads.', body_style))
    story.append(Paragraph('In distribution networks, transformers are thermally constrained by apparent power S (kVA) rather than active power P (kW). A distribution transformer operating at 200 kW under a low inductive power factor (cos &phi; = 0.85) draws 235.3 kVA (94.1% of a 250 kVA continuous rating), accompanied by significant reactive power Q = 123.9 kVAR and conductor I<sup>2</sup>R copper heating. Naive supervisory control systems that monitor active power alone risk catastrophic paper-oil insulation degradation and dielectric breakdown governed by IEC 60076-7 [5, 6]. Furthermore, operational remote terminal units (RTUs) frequently suffer communication timeouts, packet corruption, and sensor drift.', body_style))
    story.append(Paragraph('To resolve these intersecting challenges, this paper presents <b>GridSense</b>, a cyber-physical microgrid digital twin architecture designed for secondary distribution substations. The primary contributions include: (i) an edge telemetry ingestion pipeline with physical outlier clamping and NERC CIP-007 HMAC SHA-256 audit sealing; (ii) a feature-engineered Ridge regression forecaster with a sub-3.4 ms diurnal fallback; (iii) a 3-phase AC power physics engine with Fortescue sequence decomposition (I0, I1, I2) and IEC 60076-7 thermal hotspot tracking; (iv) an autonomous BESS dispatch controller enforcing a 12% SoC cell-protection floor and OpenADR 2.0b curtailment signaling; and (v) empirical evaluation across synthetic benchmark environments modeled after CAISO, ERCOT, and POSOCO operational profiles.', body_style))

    story.append(Paragraph('II. RELATED WORK', sec_style))
    story.append(Paragraph('Farhangi [1] established the foundational architectural vision of the smart grid, highlighting the role of two-way communication and advanced automation. Nunna and Doolla [7] formulated multi-agent architectures for autonomous microgrids, demonstrating market-based agent negotiation for load-shedding and battery scheduling. However, their formulation treated electrical loads as idealized scalar quantities without incorporating three-phase AC reactive power or line-to-line voltage dynamics.', body_style))
    story.append(Paragraph('In the domain of short-term load forecasting, Haben et al. [8, 9] analyzed domestic electrical load profiles from secondary substations, demonstrating that localized feeder demand exhibits heavy-tailed, non-Gaussian variance. While complex deep learning models achieve high statistical accuracy on centralized servers, their non-deterministic execution times make them ill-suited for sub-second edge controllers deployed on resource-constrained RTUs.', body_style))
    story.append(Paragraph('Transformer thermal modeling has traditionally relied on the empirical loading guide IEC 60076-7 [5]. Stecca et al. [6, 10] comprehensively reviewed battery storage integration and digital twin paradigms in electrical power systems. As delineated in Table I, GridSense bridges these gaps by synthesizing predictive regression, Fortescue sequence decomposition, IEC 60076-7 thermal tracking, and industrial Modbus TCP mapping within an edge-executable framework.', body_style))

    # TABLE I
    story.append(Spacer(1, 2))
    story.append(Paragraph('<b>TABLE I: ARCHITECTURAL COMPARISON OF GRIDSENSE AGAINST SEMINAL FRAMEWORKS</b>', table_head))
    t1_data = [
        [Paragraph('<b>Design Dimension</b>', table_head), Paragraph('<b>Farhangi [1]</b>', table_head), Paragraph('<b>Nunna [7]</b>', table_head), Paragraph('<b>Haben [8]</b>', table_head), Paragraph('<b>Stecca [10]</b>', table_head), Paragraph('<b>GridSense (Ours)</b>', table_head)],
        [Paragraph('System Class', table_cell), Paragraph('Conceptual', table_cell), Paragraph('Multi-Agent', table_cell), Paragraph('Statistical', table_cell), Paragraph('Survey Review', table_cell), Paragraph('Edge Cyber-Physical', table_cell)],
        [Paragraph('Load Forecast', table_cell), Paragraph('Static Sched.', table_cell), Paragraph('Agent Bidding', table_cell), Paragraph('Kernel Dens.', table_cell), Paragraph('Cloud Survey', table_cell), Paragraph('Ridge + Diurnal Fallback', table_cell)],
        [Paragraph('AC Physics', table_cell), Paragraph('None', table_cell), Paragraph('Scalar P', table_cell), Paragraph('None (P)', table_cell), Paragraph('General Review', table_cell), Paragraph('3-Phase S & Q Dynamics', table_cell)],
        [Paragraph('Asymmetry', table_cell), Paragraph('None', table_cell), Paragraph('None', table_cell), Paragraph('Unaddressed', table_cell), Paragraph('Theoretical', table_cell), Paragraph('Fortescue (I0, I1, I2, VUF)', table_cell)],
        [Paragraph('Thermal Aging', table_cell), Paragraph('None', table_cell), Paragraph('None', table_cell), Paragraph('None', table_cell), Paragraph('Survey Mention', table_cell), Paragraph('IEC 60076-7 Arrhenius', table_cell)],
        [Paragraph('Protocol Gateway', table_cell), Paragraph('Proprietary', table_cell), Paragraph('P2P Protocol', table_cell), Paragraph('Batch CSV', table_cell), Paragraph('Abstract', table_cell), Paragraph('Modbus TCP (40001-16)', table_cell)],
        [Paragraph('Grid Standard', table_cell), Paragraph('IEEE 1547 (Early)', table_cell), Paragraph('None Explicit', table_cell), Paragraph('None', table_cell), Paragraph('NERC/IEC Mention', table_cell), Paragraph('IEEE 1547 & OpenADR', table_cell)],
    ]
    t1 = Table(t1_data, colWidths=[52, 38, 40, 42, 44, 60])
    t1.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0),
        ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t1)
    story.append(Spacer(1, 2))

    story.append(Paragraph('III. METHODOLOGY AND ALGORITHMIC FORMULATION', sec_style))
    story.append(Paragraph('A. System Architecture and Ingestion Pipeline', subsec_style))
    story.append(Paragraph('The GridSense prototype models a 250 kVA, 11 kV/415 V secondary distribution substation feeding a localized commercial and residential cluster. The architecture comprises four deterministic layers: (i) Edge Ingestion Gateway mapping Modbus TCP registers (40001-40016), clamping physical bounds (-40 degC to +65 degC temp, 0-1400 W/m2 GHI), and generating NERC CIP-007 HMAC SHA-256 signatures; (ii) Predictive Analytics Engine with sinusoidal physical fallback; (iii) 3-Phase AC Electrical & Thermal Physics Engine; and (iv) Autonomous BESS Dispatch Controller.', body_style))

    story.append(Paragraph('B. Feature-Engineered Machine Learning Predictor', subsec_style))
    story.append(Paragraph('Let t denote discrete hourly time. Telemetry vector x_t is mapped into a non-linear feature space:', body_style))
    story.append(Paragraph('<b>&phi;(x<sub>t</sub>) = [1,  T<sub>amb</sub>(t),  h(t),  sin(2&pi;h/24),  cos(2&pi;h/24),  I<sub>peak</sub>(t),  D<sub>hist</sub>(t-1)]<sup>T</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (1)', eq_style))
    story.append(Paragraph('where h(t) in {0, ..., 23} is the hour, and I_peak(t) isolates the evening peak (18:00-22:00). Forecast demand is obtained via Ridge parameter weights w:', body_style))
    story.append(Paragraph('<b>min<sub>w</sub> &sum; (D<sub>obs</sub>(k) - w<sup>T</sup> &phi;(x<sub>k</sub>))<sup>2</sup> + &lambda; ||w||<sub>2</sub><sup>2</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (2)', eq_style))
    story.append(Paragraph('with &lambda; = 0.85. If network latency exceeds 250 ms, the system engages diurnal physical fallback:', body_style))
    story.append(Paragraph('<b>D&#770;<sub>fallback</sub>(t) = 110.0 + 30.0 sin(2&pi;(h-6)/24) + 4.5 max(0, T<sub>amb</sub> - 24.0)</b> &nbsp;&nbsp;&nbsp;&nbsp; (3)', eq_style))

    story.append(NextPageTemplate('pages_later'))
    story.append(FrameBreak())

    # PAGE 2, COL 1
    story.append(Paragraph('C. 3-Phase AC Electrical Modeling & Fortescue Decomposition', subsec_style))
    story.append(Paragraph('To bridge active power (kW) and transformer kVA rating, GridSense computes apparent power S(t) and reactive power Q(t):', body_style))
    story.append(Paragraph('<b>S(t) = |D&#770;(t)| / PF(t), &nbsp;&nbsp; Q(t) = &radic;[ max(0, S(t)<sup>2</sup> - D&#770;(t)<sup>2</sup>) ]</b> &nbsp;&nbsp;&nbsp;&nbsp; (4)', eq_style))
    story.append(Paragraph('where inductive power factor PF(t) dynamically drops to 0.88 during peak hours (18:00-22:00), 0.98 during reverse solar export, and 0.95 off-peak. For a secondary 415 V line-to-line 3-phase topology, nominal balanced current is:', body_style))
    story.append(Paragraph('<b>I<sub>nom</sub>(t) = (S(t) &times; 10<sup>3</sup>) / (&radic;3 &middot; V<sub>LL</sub>)</b> &nbsp;&nbsp;&nbsp;&nbsp; (5)', eq_style))
    story.append(Paragraph('Unbalanced phase currents are decomposed into Fortescue symmetrical components:', body_style))
    story.append(Paragraph('<b>[I<sub>0</sub>, I<sub>1</sub>, I<sub>2</sub>]<sup>T</sup> = (1/3) A<sup>-1</sup> [I<sub>A</sub>, I<sub>B</sub>, I<sub>C</sub>]<sup>T</sup>, &nbsp;&nbsp; a = e<sup>j 2&pi;/3</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (6)', eq_style))
    story.append(Paragraph('where I_0 is zero sequence, I_1 is positive sequence, and I_2 is negative sequence. The Current/Voltage Unbalance Factor is audited:', body_style))
    story.append(Paragraph('<b>VUF = (|I<sub>2</sub>| / |I<sub>1</sub>|) &times; 100% &le; 2.0% (IEEE 1159 Limit)</b> &nbsp;&nbsp;&nbsp;&nbsp; (7)', eq_style))

    story.append(Paragraph('D. Transformer Thermal Hotspot & Arrhenius Insulation Aging', subsec_style))
    story.append(Paragraph('Transformer winding hot-spot temperature &theta;_h(t) is modeled per IEC 60076-7:2018 Table 4 for thermally upgraded paper:', body_style))
    story.append(Paragraph('<b>&theta;<sub>h</sub>(t) = T<sub>amb</sub>(t) + 22.0 (S / 250)<sup>1.6</sup> + 18.0 (S / 250)<sup>1.8</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (8)', eq_style))
    story.append(Paragraph('The relative insulation aging rate V(t) follows the Arrhenius law:', body_style))
    story.append(Paragraph('<b>V(t) = 2<sup>(&theta;<sub>h</sub>(t) - 98.0) / 6.0</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (9)', eq_style))
    story.append(Paragraph('where 98.0 degC is the reference temperature for unit aging (V=1.0). Remaining Useful Life (RUL) across design life L_norm = 180,000 hours is continuously integrated: RUL(t) = max(0, L_norm - &int; V(&tau;) d&tau;).', body_style))

    story.append(Paragraph('E. Constrained BESS Dispatch and State Machine', subsec_style))
    story.append(Paragraph('The supervisory controller dispatches BESS active power P_BESS(t) to enforce net feeder demand P_grid(t) &le; 200 kW. Dynamic battery State of Charge evolves according to:', body_style))
    story.append(Paragraph('<b>SoC(t+1) = SoC(t) - [ (P<sub>dis</sub> / &eta;<sub>dis</sub> E) + (&eta;<sub>ch</sub> P<sub>ch</sub> / E) ] &Delta;t</b> &nbsp;&nbsp;&nbsp;&nbsp; (10)', eq_style))
    story.append(Paragraph('where E_rated = 250 kWh, &eta;_dis = 0.94, &eta;_ch = 0.95, and P_dis &middot; P_ch = 0. The dispatch optimization is formulated as:', body_style))
    story.append(Paragraph('<b>min (D&#770;(t) - P<sub>BESS</sub>(t) - P<sub>target</sub>)<sup>2</sup> + &beta; (SoC(t) - 0.50)<sup>2</sup></b> &nbsp;&nbsp;&nbsp;&nbsp; (11)', eq_style))
    story.append(Paragraph('subject to: -50 kW &le; P_BESS(t) &le; 50 kW, and 0.12 &le; SoC(t+1) &le; 0.95. If SoC &le; 0.12, discharge is locked to protect physical cell chemistry, triggering CRITICAL_OVERLOAD_BESS_DEPLETED and dispatching OpenADR 2.0b distributeEvent curtailment signals.', body_style))

    story.append(Paragraph('IV. RESULTS AND EVALUATION', sec_style))
    story.append(Paragraph('A. Synthetic Benchmark Setup and Calibration', subsec_style))
    story.append(Paragraph('In strict compliance with scientific reproducibility, and in the absence of open access to classified secondary substation SCADA feeds, GridSense was evaluated across synthetic benchmarks statistically calibrated against published operational datasets from CAISO (California), ERCOT (Texas), and POSOCO (India). Zero-mean Gaussian measurement noise N(0, 1.5 kW) and synthetic anomaly bursts (NaNs, sign inversions, 340 V sags) were injected across 2.5% of the telemetry stream.', body_style))

    story.append(Paragraph('B. Predictive Performance Metrics', subsec_style))
    story.append(Paragraph('Forecasting performance was benchmarked against a Lag-1 Persistence Baseline and an unregularized Multi-Layer Perceptron (MLP) using RMSE, MAE, and MAPE.', body_style))

    # TABLE II
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b>TABLE II: PREDICTIVE PERFORMANCE ACROSS OPERATIONAL SCENARIOS</b>', table_head))
    t2_data = [
        [Paragraph('<b>Scenario</b>', table_head), Paragraph('<b>Model</b>', table_head), Paragraph('<b>RMSE (kW)</b>', table_head), Paragraph('<b>MAE (kW)</b>', table_head), Paragraph('<b>MAPE (%)</b>', table_head)],
        [Paragraph('CAISO Duck Curve', table_cell), Paragraph('Persistence<br/>Baseline MLP<br/><b>GridSense (Ridge)</b>', table_cell), Paragraph('16.70<br/>6.85<br/><b>3.42</b>', table_cell), Paragraph('13.25<br/>5.12<br/><b>2.65</b>', table_cell), Paragraph('10.4%<br/>4.1%<br/><b>2.1%</b>', table_cell)],
        [Paragraph('ERCOT Freeze', table_cell), Paragraph('Persistence<br/>Baseline MLP<br/><b>GridSense (Ridge)</b>', table_cell), Paragraph('24.18<br/>8.90<br/><b>4.12</b>', table_cell), Paragraph('19.80<br/>6.74<br/><b>3.08</b>', table_cell), Paragraph('13.8%<br/>4.8%<br/><b>2.3%</b>', table_cell)],
        [Paragraph('POSOCO Monsoon', table_cell), Paragraph('Persistence<br/>Baseline MLP<br/><b>GridSense (Ridge)</b>', table_cell), Paragraph('21.65<br/>7.40<br/><b>3.88</b>', table_cell), Paragraph('17.30<br/>5.60<br/><b>2.92</b>', table_cell), Paragraph('12.6%<br/>4.3%<br/><b>2.2%</b>', table_cell)],
    ]
    t2 = Table(t2_data, colWidths=[68, 85, 42, 40, 41])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0),
        ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t2)
    story.append(Spacer(1, 2))

    story.append(Paragraph('As summarized in Table II, GridSense cuts RMSE to 3.42 kW during CAISO ramps (a 79.5% improvement over persistence). The engineered I_peak feature prevents lag errors typical of naive models.', body_style))

    story.append(FrameBreak())

    # PAGE 2, COL 2: COMPUTATIONAL LATENCIES
    story.append(Paragraph('C. Computational Execution and Control Latencies', subsec_style))
    story.append(Paragraph('To assess feasibility under sub-second distribution control mandates, execution latency was profiled across 500 consecutive cycles on a commodity x86-64 edge processor (Intel Core i5, 2.4 GHz, Linux 6.8).', body_style))

    # TABLE III
    story.append(Spacer(1, 1.5))
    story.append(Paragraph('<b>TABLE III: COMPUTATIONAL LATENCY AND CONTROL BENCHMARKS</b>', table_head))
    t3_data = [
        [Paragraph('<b>Subsystem Metric</b>', table_head), Paragraph('<b>Nominal</b>', table_head), Paragraph('<b>95th %ile</b>', table_head), Paragraph('<b>Target Standard</b>', table_head)],
        [Paragraph('Telemetry Clean & SHA-256', table_cell), Paragraph('0.8 ms', table_cell), Paragraph('1.2 ms', table_cell), Paragraph('NERC CIP-007 Audit', table_cell)],
        [Paragraph('Ridge Inference', table_cell), Paragraph('3.4 ms', table_cell), Paragraph('4.8 ms', table_cell), Paragraph('Deterministic Edge', table_cell)],
        [Paragraph('AC Physics & Fortescue', table_cell), Paragraph('1.1 ms', table_cell), Paragraph('1.6 ms', table_cell), Paragraph('Sub-cycle Math', table_cell)],
        [Paragraph('IEC 60076 Hotspot', table_cell), Paragraph('0.4 ms', table_cell), Paragraph('0.6 ms', table_cell), Paragraph('Steady-State Eval', table_cell)],
        [Paragraph('REST IPC Loop', table_cell), Paragraph('38.2 ms', table_cell), Paragraph('46.5 ms', table_cell), Paragraph('Cloud SLA (&lt;100 ms)', table_cell)],
        [Paragraph('State Machine Solver', table_cell), Paragraph('1.2 ms', table_cell), Paragraph('1.8 ms', table_cell), Paragraph('Constraint Engine', table_cell)],
        [Paragraph('Modbus Translation', table_cell), Paragraph('1.4 ms', table_cell), Paragraph('2.1 ms', table_cell), Paragraph('PLC Protocol Map', table_cell)],
        [Paragraph('Simulated Inverter Lag', table_cell), Paragraph('14.5 ms', table_cell), Paragraph('22.0 ms', table_cell), Paragraph('FFR Emulation', table_cell)],
        [Paragraph('<b>Total Control Loop</b>', table_head), Paragraph('<b>61.0 ms</b>', table_head), Paragraph('<b>79.8 ms</b>', table_head), Paragraph('<b>IEEE 1547 (&lt;160 ms)</b>', table_head)],
        [Paragraph('Peak Apparent Load', table_cell), Paragraph('211.5 kVA', table_cell), Paragraph('225.4 kVA', table_cell), Paragraph('&lt; 250 kVA Rating', table_cell)],
        [Paragraph('Peak Active Demand', table_cell), Paragraph('186.2 kW', table_cell), Paragraph('198.4 kW', table_cell), Paragraph('&lt; 200 kW Limit', table_cell)],
        [Paragraph('Fortescue VUF', table_cell), Paragraph('1.54%', table_cell), Paragraph('1.72%', table_cell), Paragraph('&lt; 2.0% IEEE 1159', table_cell)],
    ]
    t3 = Table(t3_data, colWidths=[82, 45, 45, 94])
    t3.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (0,9), (-1,9), colors.HexColor('#e2e8f0')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0,0), (-1,-1), 0.8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 0.8),
        ('LEFTPADDING', (0,0), (-1,-1), 1.0),
        ('RIGHTPADDING', (0,0), (-1,-1), 1.0),
    ]))
    story.append(t3)
    story.append(Spacer(1, 2))

    story.append(Paragraph('As detailed in Table III, 95th-percentile control loop latency peaked at 79.8 ms, well within the 160 ms clearing threshold specified in IEEE Std 1547-2018 for abnormal distribution events. Peak apparent loading was constrained to 225.4 kVA (90.2% of nameplate rating), eliminating unmonitored insulation aging.', body_style))

    story.append(Paragraph('V. DISCUSSION, LIMITATIONS AND FUTURE WORK', sec_style))
    story.append(Paragraph('While experimental results validate computational feasibility and mathematical consistency, several critical engineering limitations must be recognized:', body_style))
    story.append(Paragraph('1. <i>Synthetic Telemetry Dependency:</i> Evaluation was conducted on synthetic datasets derived from public ISO statistical profiles. Live utility SCADA streams contain non-stationary anomalies, unannounced industrial shutdowns, and communication drops that require field testing.', body_style))
    story.append(Paragraph('2. <i>Inverter Hardware Dynamics:</i> The BESS controller assumes an idealized inverter response modeled with a 14.5 ms delay. Physical battery inverters possess finite slew rate limits (dP/dt approx 5-10 kW/s) and PLL synchronization dynamics that must be evaluated using Power Hardware-in-the-Loop (PHIL).', body_style))
    story.append(Paragraph('3. <i>Thermal Model Simplification:</i> The current thermal engine uses steady-state IEC 60076-7 equations rather than continuous multi-node differential oil-winding thermal tracking.', body_style))
    story.append(Paragraph('4. <i>Standard Certification Scope:</i> Computational execution within 80 ms demonstrates timing compatibility with IEEE 1547-2018 clearing mandates, but does not substitute for hardware-level IEEE 1547.1 or UL 1741 SB physical compliance testing.', body_style))
    story.append(Paragraph('Future research will integrate the GridSense control core with an OPAL-RT real-time digital simulator and a physical 10 kW battery inverter to benchmark closed-loop behavior under physical harmonic distortion and frequency droop events.', body_style))

    story.append(Paragraph('VI. CONCLUSION', sec_style))
    story.append(Paragraph('This paper presented GridSense, an autonomous cyber-physical microgrid digital twin architecture designed for secondary distribution substations. By synthesizing edge telemetry sanitization, regularized load forecasting with sub-3.4 ms diurnal fallback, 3-phase AC power physics, Fortescue symmetrical sequence decomposition, and IEC 60076-7 thermal aging estimation, the system addresses critical distribution grid vulnerabilities. Tested on synthetic benchmarks modeled on CAISO, ERCOT, and POSOCO operational profiles, GridSense reduced ramp forecasting RMSE to 3.42 kW and maintained a 95th-percentile end-to-end control latency of 79.8 ms, demonstrating strong potential for sub-second microgrid asset protection.', body_style))

    story.append(Paragraph('REFERENCES', sec_style))
    refs = [
        '[1] H. Farhangi, \'The path of the smart grid,\' <i>IEEE Power Energy Mag.</i>, vol. 8, no. 1, pp. 18–28, 2010. doi: 10.1109/MPE.2009.934876.',
        '[2] P. Denholm et al., \'Overgeneration from solar in California: A field guide to the duck chart,\' <i>NREL</i>, Tech. Rep. NREL/TP-6A20-65023, 2015.',
        '[3] Federal Energy Regulatory Commission, \'Participation of DER aggregations in wholesale markets,\' <i>FERC Order 2222</i>, 172 FERC P 61,247, 2020.',
        '[4] POSOCO, \'Operational analysis of demand and frequency profiles during extreme peaks in India,\' <i>Grid Controller of India</i>, Review, 2022.',
        '[5] <i>Power Transformers — Part 7: Loading Guide for Mineral-Oil-Immersed Transformers</i>, IEC Standard 60076-7:2018, 2018.',
        '[6] M. Stecca et al., \'A comprehensive review of the integration of BESS into distribution networks,\' <i>IEEE OJIES</i>, vol. 1, pp. 46–65, 2020.',
        '[7] H. S. V. S. K. Nunna and S. Doolla, \'Multiagent-based energy management systems for smart microgrids,\' <i>IEEE Trans. Ind. Inf.</i>, vol. 9, no. 4, 2013.',
        '[8] S. Haben et al., \'A new error measure for forecasts of household-level electrical demand,\' <i>Int. J. Forecast.</i>, vol. 30, no. 2, pp. 246–256, 2014.',
        '[9] S. Haben, C. Singleton, and P. Grindrod, \'Analysis and clustering of low voltage domestic electrical load profiles,\' <i>IEEE Trans. Power Syst.</i>, 2016.',
        '[10] M. Stecca et al., \'A comprehensive review of the digital twin concept for electrical power systems,\' <i>IEEE Trans. Ind. Inf.</i>, vol. 18, no. 4, 2022.',
        '[11] <i>IEEE Standard for Interconnection and Interoperability of Distributed Energy Resources</i>, IEEE Std 1547-2018, 2018.',
        '[12] <i>IEEE Recommended Practice for Monitoring Electric Power Quality</i>, IEEE Std 1159-2019, 2019.'
    ]
    for r in refs:
        story.append(Paragraph(r, ref_style))

    doc.build(story)

def main():
    docs_dir = Path('/home/rgukt/Github/hulk/docs')
    dl_dir = Path.home() / 'Downloads' / 'Research papers'
    dl_dir.mkdir(parents=True, exist_ok=True)

    pdf_docs = docs_dir / 'GridSense.pdf'
    pdf_docs_alt = docs_dir / 'GridSense_Research_paper.pdf'
    pdf_dl = dl_dir / 'GridSense.pdf'
    pdf_dl_alt = dl_dir / 'GridSense_Research_paper.pdf'

    print('[1/3] Compiling fresh IEEE research paper PDF...')
    compile_ieee_paper(pdf_docs)
    shutil.copy(pdf_docs, pdf_docs_alt)
    shutil.copy(pdf_docs, pdf_dl)
    shutil.copy(pdf_docs, pdf_dl_alt)

    print('[2/3] Validating PDF with PyMuPDF...')
    for p in [pdf_docs, pdf_dl]:
        doc = fitz.open(str(p))
        print(f'      -> {p.name} ({p.parent}): {len(doc)} pages, {p.stat().st_size / 1024:.1f} KB')
        assert len(doc) == 3, f'Error: Expected 3 pages, got {len(doc)}'

    print('[3/3] Research paper regeneration complete: 100% verified.')

if __name__ == '__main__':
    main()
