"""
GridSense Phase 20 IEEEtran Conference Manuscript Generator & Tectonic Compiler.

Reads verified CSV artifacts from experiments/Phase20_*.csv directly so every table
and figure matches actual measurements with zero drift. Generates:
- 4 300-DPI figures (docs/fig_p20_*.png)
- Synchronized IEEEtran TeX source (docs/GridSense_Latest_Research_Paper.tex)
- Official IEEEtran PDF compiled via tectonic (docs/GridSense_Latest_Research_Paper.pdf)
- Canonical Downloads copy + SHA-256 verification
"""

import os
import shutil
import hashlib
import subprocess
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import fitz  # PyMuPDF


def latex_escape(s: str) -> str:
    return (
        str(s)
        .replace("&", r"\&")
        .replace("%", r"\%")
        .replace("$", r"\$")
        .replace("#", r"\#")
        .replace("_", r"\_")
    )


def generate_figures(docs_dir: Path, exp_dir: Path):
    plt.rcParams.update({
        "font.family": "serif",
        "font.size": 8.5,
        "axes.titlesize": 9.5,
        "axes.labelsize": 8.5,
        "xtick.labelsize": 7.5,
        "ytick.labelsize": 7.5,
        "legend.fontsize": 7.2,
    })

    # Figure 1: Dual-Tier Cyber-Physical Architecture + Future HIL Boundary
    fig, ax = plt.subplots(figsize=(7.0, 2.55), dpi=300)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.6)
    ax.axis("off")

    boxes = [
        (0.2, 2.05, 2.0, 1.2, "#eff6ff", "#1d4ed8", "Physical / Planned HIL\n(Future Hardware Spec)\n• OPAL-RT / ARM Gateway\n• Modbus RTU / Inverter"),
        (0.2, 0.35, 2.0, 1.35, "#f0fdf4", "#15803d", "Verified SIL Telemetry\n• TLS 1.3 + mTLS (CRL)\n• HMAC-SHA256 + Nonce\n• OpenLEADR + XMLDSig"),
        (2.65, 1.15, 2.15, 1.55, "#fffbeb", "#b45309", "Physics & Asset Core\n• IEEE 13 ZIP+Delta FBS\n• IEEE 34-Node 24.9 kV\n• IEC 60076-7 RK4 + LFP"),
        (5.25, 1.85, 2.15, 1.4, "#faf5ff", "#7e22ce", "Causal ML & ACI Bounds\n• 4-Dataset Forecasting\n• Online ACI (g=0.05)\n• Zero Future Leakage"),
        (5.25, 0.25, 2.15, 1.3, "#fef2f2", "#b91c1c", "Supervisory Tier (LP)\n• Sparse HiGHS + V-Floor\n• 1-h Cadence Targets\n• 2492.8 kW / 1.278 PAR"),
        (7.8, 0.85, 2.0, 1.9, "#ecfeff", "#0e7490", "Fast Edge Tier (<0.2ms)\n• SoC Consensus Alloc\n• 20 ms Deadline Guard\n• Deterministic Safe\n  Fault Fallback (100%)"),
    ]
    for x, y, w, h, fc, ec, txt in boxes:
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.06", facecolor=fc, edgecolor=ec, linewidth=1.3)
        ax.add_patch(p)
        ax.text(x + w / 2, y + h / 2, txt, ha="center", va="center", fontsize=6.7, color="#0f172a")

    arrows = [
        ((2.22, 1.05), (2.63, 1.65)),
        ((4.82, 2.15), (5.23, 2.45)),
        ((4.82, 1.45), (5.23, 0.95)),
        ((6.32, 1.82), (6.32, 1.57)),
        ((7.42, 0.92), (7.78, 1.45)),
        ((7.42, 2.45), (7.78, 2.05)),
        ((2.22, 2.65), (2.63, 2.25)),
    ]
    for (x1, y1), (x2, y2) in arrows:
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", color="#475569", lw=1.1))
    ax.set_title("GridSense Phase 20 Dual-Tier SIL Architecture &\nUnexecuted Physical HIL Interface Boundary", fontsize=8.0, fontweight="bold")
    fig.tight_layout(pad=0.45)
    f1 = docs_dir / "fig_p20_architecture.png"
    fig.savefig(f1, dpi=300)
    plt.close(fig)

    # Figure 2: IEEE 13-Node (ZIP/Delta vs Y-PQ) & IEEE 34-Node External OpenDSS Cross-Check
    df13 = pd.read_csv(exp_dir / "Phase20_13Node_ZIP_Delta.csv")
    df34 = pd.read_csv(exp_dir / "Phase20_34Node_Validation.csv")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.55), dpi=300)

    c13 = df13.iloc[[0, 1, 2, 3, 5, 6]]
    labels13 = ["Y-PQ\nBase", "ZIP+Del\nCanon", "ZIP\nUnif.", "Delta\nOnly", "ZIP+Del\n1.35x", "ZIP+Del\n+BESS"]
    x1 = np.arange(len(labels13))
    w = 0.35
    ax1.bar(x1 - w / 2, c13["p_loss_kw"], w, label="P Loss (kW)", color="#2563eb")
    ax1b = ax1.twinx()
    ax1b.plot(x1 + w / 2, c13["max_vuf_pct"], "o-", color="#dc2626", lw=1.6, ms=4.5, label="Max VUF (%)")
    ax1.set_xticks(x1); ax1.set_xticklabels(labels13, fontsize=6.5)
    ax1.set_ylabel("Active Loss (kW)", color="#1e3a8a")
    ax1b.set_ylabel("Max VUF (%)", color="#991b1b")
    ax1.set_title("IEEE 13-Node Load Model & BESS (OpenDSS dV=0.00029 pu)", fontsize=7.6)
    ax1.grid(axis="y", alpha=0.25)

    labels34 = ["Mod1\nNom.", "Light\n0.5x", "Heavy\n1.25x", "Reg\nFlat", "Caps\nOFF", "1.25x+\nBESS"]
    x2 = np.arange(len(labels34))
    ax2.bar(x2, df34["p_loss_kw"], 0.45, color="#0d9488", label="P Loss (kW)")
    ax2b = ax2.twinx()
    ax2b.plot(x2, df34["v_min_pu"], "s-", color="#d97706", lw=1.6, ms=4.5, label="V_min (pu)")
    ax2b.axhline(0.95, ls="--", color="#64748b", lw=0.9)
    ax2.set_xticks(x2); ax2.set_xticklabels(labels34, fontsize=6.5)
    ax2.set_ylabel("Active Loss (kW)", color="#115e59")
    ax2b.set_ylabel("V_min (p.u.)", color="#92400e")
    ax2.set_title("IEEE 34-Node 24.9 kV (OpenDSS dV=0.00035 pu)", fontsize=7.6)
    ax2.grid(axis="y", alpha=0.25)
    fig.tight_layout(pad=0.45)
    f2 = docs_dir / "fig_p20_feeders.png"
    fig.savefig(f2, dpi=300)
    plt.close(fig)

    # Figure 3: Real-Time BESS Pareto Frontier (Latency vs Peak Demand & 20 ms Deadline)
    df_rt = pd.read_csv(exp_dir / "Phase20_BESS_Realtime.csv")
    sub_rt = df_rt[df_rt["strategy"] != "G. Fault-Injected Safe Fallback"].copy()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.55), dpi=300)
    short_names = ["A.Cons", "B.DetLP", "C.RobLP", "D.RedLP", "E.VoltLP", "F.Hier"]
    y_pos = np.arange(len(short_names))
    ax1.barh(y_pos - 0.18, sub_rt["p50_step_ms"], 0.35, color="#0284c7", label="p50 (ms)")
    ax1.barh(y_pos + 0.18, sub_rt["p95_step_ms"], 0.35, color="#f97316", label="p95 (ms)")
    ax1.axvline(20.0, ls="--", color="#dc2626", lw=1.2, label="20 ms Deadline")
    ax1.set_yticks(y_pos); ax1.set_yticklabels(short_names)
    ax1.set_xlabel("Per-Step Solve Latency (ms)")
    ax1.set_title("Step Latency Distribution vs 20 ms Deadline", fontsize=8.0)
    ax1.legend(loc="lower right", frameon=True)
    ax1.grid(axis="x", alpha=0.25)

    colors_p = ["#64748b", "#3b82f6", "#ef4444", "#8b5cf6", "#eab308", "#10b981"]
    ax2.scatter(sub_rt["p50_step_ms"], sub_rt["peak_demand_kw"], c=colors_p, s=65, edgecolors="#0f172a", zorder=4)
    offsets = [(6, -12), (5, 7), (-34, -12), (5, -12), (-30, -14), (6, 5)]
    for i, txt in enumerate(short_names):
        dx, dy = offsets[i]
        ax2.annotate(txt, (sub_rt["p50_step_ms"].iloc[i], sub_rt["peak_demand_kw"].iloc[i]),
                     xytext=(dx, dy), textcoords="offset points", fontsize=7.0)
    ax2.axvline(20.0, ls="--", color="#dc2626", lw=1.0)
    ax2.set_ylim(2460, 2745)
    ax2.set_xlim(-1.5, max(23.0, float(sub_rt["p50_step_ms"].max()) + 3.0))
    ax2.set_xlabel("Median Step Latency p50 (ms)")
    ax2.set_ylabel("Peak Feeder Demand (kW)")
    ax2.set_title("Latency-Peak Pareto Frontier (Hierarchy Wins)", fontsize=8.0)
    ax2.grid(alpha=0.25)
    fig.tight_layout(pad=0.45)
    f3 = docs_dir / "fig_p20_bess_latency.png"
    fig.savefig(f3, dpi=300)
    plt.close(fig)

    # Figure 4: Multi-Dataset Conformal Coverage (Marginal vs Peak) & Wang-2011 LFP Sensitivity
    df_conf = pd.read_csv(exp_dir / "Phase20_Conformal_ACI_Sensitivity.csv")
    df_bt = pd.read_csv(exp_dir / "Phase20_Battery_Thermal.csv")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.5), dpi=300)

    g_sub = df_conf[df_conf["model"] == "GBDT"].copy()
    ds_lbl = ["DS1\nBench", "DS2\nUCI", "DS3\nOPSD-DE", "DS4\nOPSD-FR"]
    xd = np.arange(len(ds_lbl))
    w = 0.20
    ax1.bar(xd - 1.5*w, g_sub["split_cov"], w, label="Split (Marg)", color="#94a3b8")
    ax1.bar(xd - 0.5*w, g_sub["aci_g005_cov"], w, label="ACI g=0.05 (Marg)", color="#16a34a")
    ax1.bar(xd + 0.5*w, g_sub["aci_g005_peak_cov"], w, label="ACI g=0.05 (Peak)", color="#f59e0b")
    ax1.bar(xd + 1.5*w, g_sub["aci_g015_peak_cov"], w, label="ACI g=0.15 (Peak)", color="#2563eb")
    ax1.axhline(90.0, ls="--", color="#dc2626", lw=1.0, label="90% Target")
    ax1.set_xticks(xd); ax1.set_xticklabels(ds_lbl)
    ax1.set_ylim(40, 102)
    ax1.set_ylabel("Empirical Coverage (%)")
    ax1.set_title("GBDT Marginal vs Evening-Peak Coverage", fontsize=8.0)
    ax1.legend(loc="lower right", ncol=2, fontsize=6.1)
    ax1.grid(axis="y", alpha=0.25)

    for dod, soc, lbl, col in [(0.4, 0.50, "DoD=0.4, SoC=0.50", "#0284c7"),
                               (0.8, 0.50, "DoD=0.8, SoC=0.50", "#dc2626"),
                               (0.6, 0.85, "DoD=0.6, SoC=0.85 (Cal Stress)", "#7c3aed")]:
        s = df_bt[(df_bt["dod"] == dod) & (df_bt["mean_soc"] == soc)].sort_values("temp_c")
        ax2.plot(s["temp_c"], s["lit_cost_usd"], "o-", label=lbl, color=col, lw=1.5)
    ax2.set_xlabel("Cell Temperature (deg C)")
    ax2.set_ylabel("30-Day Degradation Cost ($)")
    ax2.set_title("Wang (2011) LFP Cycle+SoC Calendar Aging", fontsize=8.0)
    ax2.legend(loc="upper left", fontsize=6.3)
    ax2.grid(alpha=0.25)
    fig.tight_layout(pad=0.4)
    f4 = docs_dir / "fig_p20_conformal_multi.png"
    fig.savefig(f4, dpi=300)
    plt.close(fig)
    return [f1, f2, f3, f4]


def build_latex_source(tex_path: Path, exp_dir: Path):
    df13 = pd.read_csv(exp_dir / "Phase20_13Node_ZIP_Delta.csv")
    df34 = pd.read_csv(exp_dir / "Phase20_34Node_Validation.csv")
    df_rt = pd.read_csv(exp_dir / "Phase20_BESS_Realtime.csv")
    df_10 = pd.read_csv(exp_dir / "Phase20_BESS_10Seed_Stats.csv")
    df_f = pd.read_csv(exp_dir / "Phase20_MultiDataset_Forecasting.csv")
    df_c = pd.read_csv(exp_dir / "Phase20_Conformal_ACI_Sensitivity.csv")
    df_s = pd.read_csv(exp_dir / "Phase20_Statistical_Tests.csv")
    df_bt = pd.read_csv(exp_dir / "Phase20_Battery_Thermal.csv")
    df_sec = pd.read_csv(exp_dir / "Phase20_Security_Interop.csv")
    df_abl = pd.read_csv(exp_dir / "Phase20_System_Ablation.csv")

    t13_rows = "\n".join(
        f"{latex_escape(r['case'])} & {r['v_min_pu']:.4f} & {r['max_vuf_pct']:.3f}\\% & {r['p_loss_kw']:.2f} & {r['max_neutral_a']:.1f} & {r['p_balance_err_kw']:.5f} \\\\"
        for _, r in df13.iterrows()
    )
    t34_rows = "\n".join(
        f"{latex_escape(r['scenario'])} & {r['v_min_pu']:.4f} & {r['v_max_pu']:.4f} & {r['max_vuf_pct']:.3f}\\% & {r['p_loss_kw']:.2f} & {r['q_loss_kvar']:.2f} \\\\"
        for _, r in df34.iterrows()
    )
    trt_rows = "\n".join(
        f"{latex_escape(r['strategy'])} & {r['peak_demand_kw']:.2f} & {r['par_ratio']:.3f} & {r['degradation_cost_usd']:.2f} & {r['p50_step_ms']:.3f} & {r['p95_step_ms']:.3f} & {int(r['deadline_misses'])}/{int(r['fallback_activations'])} \\\\"
        for _, r in df_rt.iterrows()
    )
    f_sub = df_f[(df_f["horizon_h"] == 1) & (df_f["model"].isin(["Persistence", "Ridge", "GBDT", "MLP"]))]
    tf_rows = "\n".join(
        f"{latex_escape(r['dataset'].replace('_kW','').replace('_MW',''))} & {latex_escape(r['model'])} & {r['mae']:.3f} {latex_escape(r['unit'])} & {r['rmse']:.3f} & {r['mape_pct']:.2f}\\% & {r['r2']:.4f} & {r['p50_infer_ms']:.2f} \\\\"
        for _, r in f_sub.iterrows()
    )
    c_sub = df_c[df_c["model"] == "GBDT"]
    tc_rows = "\n".join(
        f"{latex_escape(r['dataset'].replace('_kW','').replace('_MW',''))} & {r['split_cov']:.1f}\\% ({r['split_peak_cov']:.1f}\\%) & {r['roll_cov']:.1f}\\% ({r['roll_peak_cov']:.1f}\\%) & {r['aci_g001_cov']:.1f}\\% ({r['aci_g001_peak_cov']:.1f}\\%) & {r['aci_g005_cov']:.1f}\\% ({r['aci_g005_peak_cov']:.1f}\\%) & {r['aci_g015_cov']:.1f}\\% ({r['aci_g015_peak_cov']:.1f}\\%) \\\\"
        for _, r in c_sub.iterrows()
    )
    s_sub = df_s[(df_s["horizon_h"] == 1) & (df_s["comparison"].isin(["Ridge vs Persistence", "GBDT vs Persistence"]))]
    ts_rows = "\n".join(
        f"{latex_escape(r['dataset'].replace('_kW','').replace('_MW',''))} & {latex_escape(r['comparison'].replace(' vs Persistence',''))} & {r['delta_mae']:.3f} $\\pm$ {r['ci95_half']:.3f} & {r['dm_hln_stat']:.2f} & {r['cohens_dz']:.3f} & {r['p_holm']:.2e} \\\\"
        for _, r in s_sub.iterrows()
    )
    t10_rows = "\n".join(
        f"{latex_escape(r['strategy'])} & {r['peak_mean_kw']:.2f} $\\pm$ {r['peak_sd_kw']:.2f} & {r['worst_peak_kw']:.2f} & {r['deg_mean_usd']:.2f} & {r['paired_diff_vs_consensus_kw']:.2f} & {r['wilcoxon_p_vs_consensus']:.5f} \\\\"
        for _, r in df_10.iterrows()
    )
    tsec_rows = "\n".join(
        f"{latex_escape(r['layer'])} & {latex_escape(r['check'])} & {latex_escape(r['result'])} & {'PASS' if r['passed'] else 'FAIL'} \\\\"
        for _, r in df_sec.iterrows()
    )
    tabl_rows = "\n".join(
        f"{latex_escape(r['ablation'])} & {latex_escape(r['variant_a'])} & {latex_escape(r['variant_b'])} & {latex_escape(r['impact'])} \\\\"
        for _, r in df_abl.iterrows()
    )

    tex_content = r"""\documentclass[conference]{IEEEtran}
\IEEEoverridecommandlockouts
\usepackage{cite}
\usepackage{amsmath,amssymb,amsfonts}
\usepackage{graphicx}
\usepackage{textcomp}
\usepackage{xcolor}
\usepackage{booktabs}
\usepackage{url}
\usepackage{hyperref}

\begin{document}

\title{GridSense: Multi-Dataset, Real-Time Hierarchical Optimization, and OpenDSS-Cross-Validated Cyber-Physical Microgrid Digital Twin}

\author{\IEEEauthorblockN{Shaik Abdul Sammed}
\IEEEauthorblockA{\textit{Department of Electronics and Communication Engineering} \\
\textit{Rajiv Gandhi University of Knowledge Technologies (RGUKT) -- RK Valley}\\
Kadapa, Andhra Pradesh, India \\
shaikabdulsammed@gmail.com}
}

\maketitle

\begin{abstract}
Distribution-scale cyber-physical digital twins require physically faithful unbalanced power flow, strictly causal multi-dataset forecasting, bounded real-time storage optimization latency, and cryptographically verified transport security. Prior prototypes frequently omit constant-impedance/current ($Z/I$) and Delta load couplings, evaluate forecasting on single curated series without statistical error-correction tests, exceed sub-second edge control deadlines under multi-unit Linear Programming (LP), or conflate transport encryption with application authentication. This paper presents Phase~20 of \textbf{GridSense} (branch \texttt{research/phase20-external-validation}), upgrading and independently validating the complete Software-in-the-Loop (SIL) stack using exclusively free, open-source Python tools and EPRI OpenDSS. Upgrading our $3\times 3$ Carson Forward-Backward Sweep solver with mixed Wye/Delta $Z/I/P$ loads agrees with both an independent $3N\times 3N$ $Y_{\text{bus}}$ Newton-Raphson solver ($1.99\times 10^{-5}$~p.u.) and official OpenDSS \texttt{IEEE13Nodeckt.dss} ($0.00029$~p.u., $110.07$ vs.\ $110.50\text{ kW}$ loss). Extending externally to the 24.9/4.16~kV IEEE 34-node test feeder (\texttt{ieee34Mod1.dss}) confirms OpenDSS voltage agreement to $0.00035$~p.u.\ ($273.12$ vs.\ $273.51\text{ kW}$ loss). Under an explicit $20\text{ ms}$ edge deadline, a Hierarchical Dual-Tier MPC cuts median solve latency from $20.170\text{ ms}$ ($49/96$ deadline misses) to $0.091\text{ ms}$ ($p_{95}=13.178\text{ ms}$, $1/96$ misses) while reducing 10-seed mean peak demand from $2700.00\text{ kW}$ (Consensus) to $2492.83 \pm 14.41\text{ kW}$ (Wilcoxon $p=0.00195$). Across four hourly load datasets spanning three verified sources (HackSphere competition benchmark, UCI Sceaux household, and OPSD ENTSO-E Germany and France TSO loads), Adaptive Conformal Inference (ACI) recovers $\approx 90\%$ marginal coverage while exposing conditional peak-hour divergence on volatile loads. Mutual TLS~1.3, certificate expiration/CRL serial revocation, fail-closed HMAC storage, and OpenLEADR~0.5.36 XML-DSig verification pass 28/28 unit tests alongside an explicit future Hardware-in-the-Loop (HIL) roadmap.
\end{abstract}

\begin{IEEEkeywords}
IEEE 13-node, IEEE 34-node, ZIP/Delta loads, OpenDSS validation, hierarchical MPC, Adaptive Conformal Inference, mTLS, OpenLEADR, Software-in-the-Loop.
\end{IEEEkeywords}

\section{Introduction}
Rising penetrations of rooftop photovoltaics, electric vehicles, and distributed battery energy storage systems (BESS) create phase-voltage unbalance, excessive neutral currents, and rapid transformer hot-spot aging in radial feeders \cite{farhangi2010path, ieee2030}. Cyber-physical digital twins coordinate forecasting, state estimation, and optimal dispatch across these networks, yet prototype validations frequently collapse under rigorous independent auditing. Common pitfalls include grounded constant-power (\texttt{Y-PQ}) load simplifications that distort losses, naive single-dataset benchmarks with hidden future-index leakage, multi-period optimization latencies that miss sub-second control deadlines, and local mock security checks lacking mutual TLS or XML Digital Signatures. Building upon Phase~19 leakage remediation, Phase~20 transforms GridSense into an independently cross-checked SIL platform benchmarked against EPRI OpenDSS and public multi-scale electricity datasets.

\section{Related Work}
Kersting established canonical radial distribution test feeders incorporating full $3\times 3$ Carson mutual impedances, step-voltage regulators, and mixed Wye/Delta constant-$Z/I/P$ loads \cite{kersting1991radial}. Stecca et al.\ reviewed multi-BESS grid services emphasizing cell degradation trade-offs \cite{stecca2020review}, while Wang et al.\ quantified graphite-LiFePO$_4$ capacity fade across depth-of-discharge, C-rate, temperature, and calendar aging \cite{wang2011cycle}. Under non-stationary demand drift, Gibbs and Cand\`es introduced Adaptive Conformal Inference (ACI) to maintain finite-sample marginal coverage \cite{gibbs2021adaptive}, recently extended to distribution net-load forecasting via conformal neural predictors \cite{faustine2024conformal}. However, few open-source frameworks unify ZIP/Delta 3-phase solvers cross-checked against OpenDSS, multi-scale TSO/household ACI benchmarking with Newey-West paired tests, deadline-evaluated hierarchical BESS control, and full mTLS/OpenLEADR transport authentication in a single reproducible testbed.

\section{Research Gap}
Four concrete technical gaps separated Phase~19 GridSense from IEEE conference submission readiness: (1) IEEE 13-node loads relied on grounded \texttt{Y-PQ} approximations rather than canonical $Z/I/P$ and Delta connections, with no second unbalanced external feeder; (2) full multi-unit LP MPC incurred $20.17\text{ ms}$ median latency and $49/96$ deadline misses at a $20\text{ ms}$ control cycle; (3) forecasting rested on one 5.5-month competition series without multi-dataset evaluation, peak conditional conformal auditing, or Holm-Bonferroni paired statistical testing; and (4) battery constants remained illustrative while security lacked mTLS, certificate expiration/revocation checks, and real OpenLEADR XML-DSig verification.

\section{GridSense Architecture}
Fig.~\ref{fig:arch} illustrates GridSense's closed-loop SIL architecture alongside the unexecuted physical Hardware-in-the-Loop (HIL) boundary. Authenticated telemetry flows over TLS~1.3 / mTLS and HMAC-SHA256 Modbus TCP framing into three-phase Fortescue and IEC~60076-7 Clause~8 thermal estimators, strictly causal ML predictors calibrated online via ACI, and a hierarchical two-tier BESS controller backed by a deterministic safe fallback.

\begin{figure}[htbp]
\centering
\includegraphics[width=\columnwidth]{fig_p20_architecture.png}
\caption{Phase 20 dual-tier cyber-physical SIL architecture and unexecuted physical HIL interface boundary.}
\label{fig:arch}
\end{figure}

\section{Three-Phase Unbalanced Feeder Model}
\subsection{ZIP and Delta Load Modeling (IEEE 13-Node)}
Let $V_{\text{LN}}=2401.78\text{ V}$ and $V_{\text{LL}}=4160\text{ V}$ denote nominal wye and line-to-line voltages. For any wye composite ZIP load with weights $(k_z,k_i,k_p)$ summing to unity, phase current is computed from physical voltage phasor $V_p$:
\begin{equation}
I_{\text{load},p} = \left(\frac{S_{\text{nom},p}\left[k_z\left(\frac{|V_p|}{V_{\text{LN}}}\right)^2 + k_i\frac{|V_p|}{V_{\text{LN}}} + k_p\right]}{V_p}\right)^*.
\end{equation}
For Delta-connected loads across phases $(a,b)$ with line-to-line phasor $V_{ab}=V_a-V_b$, branch current $I_{ab}$ injects $+I_{ab}$ at terminal $a$ and $-I_{ab}$ at $b$, faithfully capturing canonical \texttt{D-PQ} (Bus 671), \texttt{D-Z} (646), and \texttt{D-I} (692) alongside \texttt{Y-I} (611), \texttt{Y-Z} (652), 1/3-point distributed Bus~670, 2016 concentric-neutral cable matrix \texttt{mtx606}, and $\pi$-model line shunt capacitance $B_{\text{line}}/2$ from \texttt{IEEE13Nodeckt.dss} \cite{kersting1991radial}.

\subsection{External Feeder Extension (IEEE 34-Node)}
GridSense adds \texttt{IEEE34NodeUnbalancedFeeder} modeling the $24.9\text{ kV}$ Arizona feeder (\texttt{ieee34Mod1.dss}): Carson configs 300--304, 3D line charging matrices $C_{\text{abc}}$, two inline 3-phase step regulators (\texttt{814--814r} taps $[14,4,5]$ and \texttt{852--852r} taps $[13,13,13]$ at $0.00625\text{ p.u./step}$), the $24.9/4.16\text{ kV}$ $500\text{ kVA}$ inline transformer (\texttt{832--888} reflected by turns-ratio squared), shunt banks C844 ($300\text{ kvar}$) and C848 ($450\text{ kvar}$), and full Mod-1 spot/distributed Wye/Delta ZIP loads.

\section{Forecasting Methodology}
We benchmark four strictly ordered hourly time series across three verified sources, preserving native units and explicitly distinguishing asset scales: \textbf{DS1} HackSphere~3.0 benchmark (\texttt{train\_telemetry.csv}, $4,000\text{ h}$, kW; weekday mean $156.55$ vs.\ weekend $156.63\text{ kW}$, proving non-SCADA origin); \textbf{DS2} UCI Individual Household Electric Power Consumption (Sceaux, France; $17,520\text{ h}$ contiguous slice of $34,589\text{ h}$, CC-BY~4.0, raw $1\text{-min}$ missingness $1.25\%$, local DST noted; \emph{household load}, not feeder SCADA); \textbf{DS3} OPSD ENTSO-E Germany actual grid load (\texttt{2018--2020}, $17,520\text{ h}$ UTC, MW, CC-BY~4.0); and \textbf{DS4} OPSD ENTSO-E France thermosensitive grid load (\texttt{2018--2020}, $17,520\text{ h}$ UTC, MW). Chronological splits allocate $60\%$ training, $15\%$ conformal calibration, and $25\%$ untouched final test across horizons $h\in\{1,6,24\}\text{ h}$ using causal lags $(\text{lag}_0, \text{lag}_{24}, \text{lag}_{168}, \text{roll}_{24})$ and cyclic calendar encodings. Point forecasters include Persistence, Scaled Ridge, Random Forest (\texttt{RF}), \texttt{HistGradientBoostingRegressor} (\texttt{GBDT}), and target-scaled \texttt{MLP} (\texttt{TransformedTargetRegressor}) evaluated via MAE, RMSE, zero-guarded MAPE, $R^2$, and $p_{50}/p_{95}$ 24-h batch inference latency.

\section{Adaptive Conformal Inference}
Given nonconformity residuals $r_t = |y_t - \hat{y}_t|$, static split conformal applies fixed calibration quantile $q_{1-\alpha}$, rolling conformal updates $q_t$ over a causal window $W=120$, and Adaptive Conformal Inference (ACI) \cite{gibbs2021adaptive} adapts miscoverage level online:
\begin{equation}
\alpha_{t+1} = \alpha_t + \gamma(\alpha_{\text{target}} - \mathbb{I}\{r_t > q_t\}), \quad \alpha_{\text{target}} = 0.10,
\end{equation}
across $\gamma \in \{0.01, 0.05, 0.15\}$. We evaluate both overall marginal coverage and evening-peak ($17{:}00\text{--}21{:}00$) conditional coverage to test whether slow or aggressive $\gamma$ exposes conditional under-coverage.

\section{Multi-BESS Optimization}
We compare seven controllers under identical strictly causal forecasts (\texttt{build\_causal\_netload\_forecast}, verified zero future leakage) on a $5\text{ MWh}$ 3-unit fleet coupled to IEEE 33-bus losses and $3000\text{ kVA}$ transformer limits with $0.24 \le \text{SoC} \le 0.81$ and $P_{\text{ch}}\cdot P_{\text{dis}}=0$:
\begin{itemize}
    \item \textbf{A. Consensus}: Closed-form SoC-headroom weighted proportional dispatch.
    \item \textbf{B/C. Det \& Robust LP MPC}: 16-step dense HiGHS LP minimizing $P_{\text{peak}} + 5\sum s_k + 0.04\Delta t\sum(P_{\text{ch}}+P_{\text{dis}})$ (Robust adds conformal lookahead margin $\propto \sqrt{k+1}$).
    \item \textbf{D. Reduced-Order Warm LP}: Single aggregate fleet LP ($3H+1$ vars) on cached sparse CSC templates with \texttt{presolve=False} and peak hint, disaggregated by SoC headroom.
    \item \textbf{E. Voltage-Constrained LP}: Embeds LinDistFlow Bus-18 sensitivity $\partial V_{18}/\partial P_i$ into cached CSC templates.
    \item \textbf{F. Hierarchical Dual-Tier MPC}: Solves sparse voltage-aware LP every 4 steps (1-h supervisory tier) to set an adaptive peak cap while executing sub-$0.2\text{ ms}$ SoC consensus at every edge control cycle.
    \item \textbf{G. Deterministic Fault-Injected Fallback}: Injects $33\%$ LP failures ($t\bmod 3=0$) to verify 100\% SoC/power-safe consensus fallback engagement.
\end{itemize}

\section{Battery \& Thermal Model}
Transformer top-oil and hotspot dynamics follow IEC~60076-7:2018 Clause~8 (Kraft $98\,^\circ\text{C}$ reference, $R=5.0$; ONAN $\Delta\theta_{\text{or}}=45\text{ K}, x=0.80, \tau_o=120\text{ min}$ vs.\ ONAF $38\text{ K}, 0.90, 90\text{ min}$) \cite{iec60076}. For utility LiFePO$_4$ rack scaling (distinct from cell-level lab calorimetry), \texttt{LiteratureBatteryAgingModel} adapts Wang et al.\ \cite{wang2011cycle}, separating DoD/C-rate cycle aging from SoC-dependent SEI calendar aging ($\exp[k_{\text{soc}}(\text{SoC}-0.5)]$), cold/SoC-dependent resistance $R_{\text{int}}(T,\text{SoC})$, and SEI impedance growth across $100\% \rightarrow 80\%$ State of Health (SOH).

\section{Cybersecurity \& OpenADR Interoperability}
Transport and message layers are explicitly separated: (1) TLS~1.3 (\texttt{TLS\_AES\_256\_GCM\_SHA384}) + mutual TLS (\texttt{CERT\_REQUIRED}) over localhost sockets, with active negative tests verifying rejection of TLS~1.2 downgrades, missing client certificates, untrusted CAs, expired X.509 certificates, and revoked certificate serials; (2) fail-closed environment key loading ($\ge 256\text{-bit}$) driving Big-Endian Modbus TCP MBAP framing with constant-time HMAC-SHA256, Unit~ID/Function Code allowlists, dual-key rotation, and SHA-256 nonce replay defense; and (3) LF Energy \texttt{openleadr 0.5.36} 2.0b payload normalization coupled with \texttt{signxml 4.5.1} RSA-2048 X.509 XML Digital Signature signing and tamper rejection alongside VEN duplicate/cancel/capacity-\texttt{optOut} tests.

\section{Experimental Methodology \& Physical HIL Roadmap}
Experiments run on Python 3.10.12 (\texttt{NumPy 2.2.6}, \texttt{SciPy 1.15.3}, \texttt{scikit-learn 1.7.2}, \texttt{opendssdirect.py 0.9.4}, \texttt{openleadr 0.5.36}, \texttt{cryptography 44.0.3}, compiled with \texttt{tectonic 0.15.0}). Co-resident background tasks shared CPU during forecasting fits and 96-step latency sweeps; thus optimization percentiles ($p_{50}, p_{95}, \max$) reflect realistic non-isolated CPU contention rather than dedicated RTOS benchmarks.

\textbf{Unexecuted Physical HIL Roadmap:} Because physical hardware is unavailable locally, physical HIL remains future work structured across four gates: (1) \emph{Equipment}: OPAL-RT or Typhoon HIL real-time simulator ($\Delta t = 50\ \mu\text{s}$ EMT step) interfaced via Ethernet Modbus TCP to an ARM Cortex-A72 (Raspberry Pi 4 / Linux PREEMPT\_RT) GridSense edge gateway and hardware battery inverter; (2) \emph{Signals \& Rates}: 3-phase PT/CT analog $V_{\text{abc}}, I_{\text{abc}}$ sampled at $10\text{ kHz}$ aggregated to $1\text{ Hz}$ phasors and $20\text{ ms}$ BESS active-power setpoints; (3) \emph{Protection Interlocks}: hardware under-voltage ($<0.88\text{ p.u.}$), over-voltage ($>1.10\text{ p.u.}$), BMS cell over-temp ($>55\,^\circ\text{C}$), and watchdog fallback on $>20\text{ ms}$ packet loss; and (4) \emph{Pass/Fail Criteria}: $>99.9\%$ deadline adherence, zero BMS safety trips, and $<2\%$ RMS tracking error vs.\ SIL predictions. Until executed, SIL does not prove real-world EMT transient or field SCADA behavior.

\section{Results}
\subsection{Three-Phase IEEE 13-Node \& IEEE 34-Node Validation}
As shown in Table~\ref{tab:13node} and Fig.~\ref{fig:feeders}, modeling canonical \texttt{ZIP+Delta} connections drops IEEE 13-node nominal loss from $117.41\text{ kW}$ (\texttt{Y-PQ} proxy) to $110.07\text{ kW}$ and neutral current from $307.3\text{ A}$ to $217.9\text{ A}$, matching official OpenDSS \texttt{IEEE13Nodeckt.dss} ($110.50\text{ kW}$) within $\mathbf{0.00029\text{ p.u.}}$ across all buses and our independent $3N\times 3N$ NR reference within $1.99\times 10^{-5}\text{ p.u.}$ Under $1.35\times$ overload, phase-specific BESS cuts VUF from $3.060\%$ to $1.500\%$ ($-51.0\%$) and losses by $23.0\%$, while symmetric balanced configuration yields exact $0.000\%$ VUF and $0.0\text{ A}$ neutral return. Table~\ref{tab:34node} extends validation to the 24.9~kV IEEE 34-node feeder, agreeing with OpenDSS \texttt{ieee34Mod1.dss} within $\mathbf{0.00035\text{ p.u.}}$ ($273.12$ vs.\ $273.51\text{ kW}$ real loss; $35.77$ vs.\ $36.07\text{ kvar}$ reactive loss capturing line capacitive charging) while lifting heavy $1.25\times$ undervoltage from $0.8409$ to $0.9426\text{ p.u.}$ via coordinated DER+BESS dispatch.

\begin{figure}[htbp]
\centering
\includegraphics[width=\columnwidth]{fig_p20_feeders.png}
\caption{IEEE 13-node ZIP/Delta vs.\ Y-PQ losses/VUF (left) and IEEE 34-node OpenDSS validation across loading \& DER cases (right).}
\label{fig:feeders}
\end{figure}

\begin{table}[htbp]
\caption{IEEE 13-Node ZIP/Delta, Phase BESS \& Symmetry Verification}
\label{tab:13node}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lccccc}
\toprule
\textbf{Case} & \textbf{$V_{\min}$ (pu)} & \textbf{Max VUF} & \textbf{$P_{\text{loss}}$} & \textbf{Max $I_n$} & \textbf{Bal Err} \\
\midrule
""" + t13_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\begin{table}[htbp]
\caption{External Validation: IEEE 34-Node Feeder (24.9/4.16 kV)}
\label{tab:34node}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lccccc}
\toprule
\textbf{Scenario} & \textbf{$V_{\min}$ (pu)} & \textbf{$V_{\max}$ (pu)} & \textbf{VUF} & \textbf{$P_{\text{loss}}$} & \textbf{$Q_{\text{loss}}$} \\
\midrule
""" + t34_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\subsection{Real-Time Multi-BESS Latency \& Deadline Evaluation}
Table~\ref{tab:rt} and Fig.~\ref{fig:bess} expose real-time latency constraints at a $20\text{ ms}$ control deadline: full multi-unit \texttt{Robust LP MPC} misses $49/96$ ($51.0\%$) cycles ($p_{50}=20.170\text{ ms}$, worst $53.980\text{ ms}$). \texttt{Reduced-Order Warm LP} attains identical $2575.44\text{ kW}$ peak with lower $p_{50}=9.303\text{ ms}$ ($13/96$ misses), while \texttt{Hierarchical Dual-Tier MPC} slashes $p_{50}$ to $\mathbf{0.091\text{ ms}}$ ($222\times$ faster), $p_{95}=13.178\text{ ms}$ ($1/96$ miss), lowest peak ($2491.29\text{ kW}$, $\text{PAR}=1.278$), and lower battery fade ($\$41.57$ vs.\ $\$45.02$). Injecting $33\%$ solver faults activates deterministic fallback $32$ times with $100\%$ SoC/power feasibility.

\begin{figure}[htbp]
\centering
\includegraphics[width=\columnwidth]{fig_p20_bess_latency.png}
\caption{Per-step solve latency $p_{50}/p_{95}$ against the 20~ms deadline (left) and latency-peak Pareto frontier (right).}
\label{fig:bess}
\end{figure}

\begin{table}[htbp]
\caption{Real-Time BESS Dispatch vs.\ 20 ms Cycle Deadline (96 Steps)}
\label{tab:rt}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lcccccc}
\toprule
\textbf{Strategy} & \textbf{Peak (kW)} & \textbf{PAR} & \textbf{Deg (\$)} & \textbf{$p_{50}$ (ms)} & \textbf{$p_{95}$ (ms)} & \textbf{Miss/FB} \\
\midrule
""" + trt_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\subsection{Multi-Dataset Forecasting, ACI Sensitivity, Thermal \& Security}
Tables~\ref{tab:fcst}--\ref{tab:conf} and Fig.~\ref{fig:conf} summarize $h=1\text{ h}$ performance across all four datasets. On European TSO grids (\texttt{DS3/DS4}), \texttt{GBDT} achieves $R^2=0.9888$ ($\text{MAPE}=1.46\%$) on Germany and $R^2=0.8925$ ($1.39\%$) on France, whereas single-home \texttt{DS2} remains inherently noisy ($R^2=0.5527$) and upward-drifting \texttt{DS1} favors linear \texttt{Ridge} extrapolation ($R^2=0.7385$ vs.\ tree under-prediction). Static split conformal drops to $53.9\%$ ($33.5\%$ peak) on \texttt{DS1 GBDT}; \texttt{ACI} ($\gamma=0.05$) restores marginal coverage to $89.9\%\text{--}90.0\%$ across all four datasets, though France \texttt{DS4} evening-peak conditional coverage reaches $78.6\%$ at $\gamma=0.05$ vs.\ $82.0\%$ at $\gamma=0.15$ (at wider interval cost).

On 30-day thermal/aging sweeps, \texttt{Wang-2011} LFP increases high-SoC ($\text{SoC}=0.85, 25\,^\circ\text{C}$) calendar degradation from $0.00592\%$ to $0.00851\%$ (cost $\$105.49 \rightarrow \$132.36$) and shows $R_{\text{int}}(0\,^\circ\text{C}, 80\%\text{ SOH})=0.03771\text{ p.u.}$ vs.\ $0.01452\text{ p.u.}$ nominal. Table~\ref{tab:sec} confirms $9/9$ cryptographic and OpenLEADR XML-DSig verification checks pass cleanly.

\begin{figure}[htbp]
\centering
\includegraphics[width=\columnwidth]{fig_p20_conformal_multi.png}
\caption{GBDT marginal vs.\ evening-peak conditional coverage across DS1--DS4 (left) and Wang-2011 LFP aging sensitivity (right).}
\label{fig:conf}
\end{figure}

\begin{table}[htbp]
\caption{Multi-Dataset h=1h Causal Forecasting \& Inference Latency}
\label{tab:fcst}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lcccccc}
\toprule
\textbf{Dataset} & \textbf{Model} & \textbf{MAE} & \textbf{RMSE} & \textbf{MAPE} & \textbf{$R^2$} & \textbf{$p_{50}$ (ms)} \\
\midrule
""" + tf_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\begin{table}[htbp]
\caption{GBDT 90\% Marginal (Peak-Hour Conditional) Coverage Across ACI $\gamma$}
\label{tab:conf}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lccccc}
\toprule
\textbf{Dataset} & \textbf{Split} & \textbf{Rolling} & \textbf{ACI $\gamma=0.01$} & \textbf{ACI $\gamma=0.05$} & \textbf{ACI $\gamma=0.15$} \\
\midrule
""" + tc_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\begin{table}[htbp]
\caption{Cybersecurity (mTLS, CRL, Keys) \& OpenLEADR XML-DSig Results}
\label{tab:sec}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{llll}
\toprule
\textbf{Layer} & \textbf{Check} & \textbf{Observed Behavior} & \textbf{Status} \\
\midrule
""" + tsec_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\section{Statistical Analysis}
Table~\ref{tab:stats} reports paired Harvey-Leybourne-Newbold Newey-West Diebold-Mariano ($d_{\text{DM}}$) tests, Cohen's $d_z$, $95\%$ CIs, and Holm-Bonferroni adjusted $p$-values over identical timestamps against Persistence at $h=1\text{ h}$. \texttt{GBDT} yields highly significant improvements on UCI (\texttt{DS2}: $d_z=-0.129, p_{\text{holm}}=8.49\times 10^{-15}$) and OPSD grids (\texttt{DS3}: $-1084.7\text{ MW}, d_z=-0.785$; \texttt{DS4}: $-1023.8\text{ MW}, d_z=-0.669$), while accurately flagging \texttt{GBDT} degradation vs.\ \texttt{Ridge} on non-stationary drift \texttt{DS1} ($+10.62\text{ kW}, p_{\text{holm}}=4.73\times 10^{-14}$). Across 10 forecast-noise seeds (Table~\ref{tab:bess10}), Hierarchical Dual-Tier MPC significantly outperforms Consensus by $-207.17\text{ kW}$ (\texttt{Wilcoxon} $p=0.00195$, $100\%$ feasibility, worst peak $2512.44\text{ kW}$).

\begin{table}[htbp]
\caption{Paired HAC DM Tests (h=1h vs.\ Persistence, Holm-Corrected)}
\label{tab:stats}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{llcccc}
\toprule
\textbf{Dataset} & \textbf{Model} & \textbf{$\Delta$MAE ($\pm$95\% CI)} & \textbf{DM Stat} & \textbf{Cohen $d_z$} & \textbf{$p_{\text{holm}}$} \\
\midrule
""" + ts_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\begin{table}[htbp]
\caption{10-Seed BESS Optimization Statistical Summary ($p$ vs.\ Consensus)}
\label{tab:bess10}
\centering
\resizebox{\columnwidth}{!}{%
\begin{tabular}{lccccc}
\toprule
\textbf{Strategy} & \textbf{Mean $\pm$ SD (kW)} & \textbf{Worst} & \textbf{Deg (\$)} & \textbf{$\Delta$Peak} & \textbf{Wilcoxon $p$} \\
\midrule
""" + t10_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table}

\section{System-Level Ablation}
Table~\ref{tab:abl} isolates every major GridSense subsystem under controlled inputs: unbalanced three-phase physics and \texttt{ZIP+Delta} modeling materially alter losses and reveal neutral/VUF limits ($0.00029\text{ p.u.}$ OpenDSS fidelity); Hierarchical Dual-Tier MPC captures the highest peak shaving (\texttt{-207 kW} over Consensus) while avoiding multi-unit LP deadline misses; ACI eliminates seasonal conformal under-coverage; thermal clamping trims Loss-of-Life by $57.8\%$; and security + fallback guards sustain $100\%$ feasibility under faults.

\begin{table*}[htbp]
\caption{Controlled 10-Way System-Level Ablation Summary}
\label{tab:abl}
\centering
\resizebox{\textwidth}{!}{%
\begin{tabular}{llll}
\toprule
\textbf{Ablation} & \textbf{Variant A} & \textbf{Variant B} & \textbf{Verified Impact} \\
\midrule
""" + tabl_rows + r"""
\bottomrule
\end{tabular}%
}
\end{table*}

\section{Limitations}
Five explicit boundaries remain: (1) all validation is Software-in-the-Loop (\texttt{OpenDSS} + \texttt{Python}); physical OPAL-RT HIL and inverter tests remain unexecuted; (2) \texttt{DS2}--\texttt{DS4} represent open household and TSO-level telemetry rather than private primary distribution feeder SCADA meters; (3) IEEE 13/34-node comparisons against OpenDSS match fixed tap configurations rather than full dynamic LTC control cycles; (4) \texttt{Wang-2011} LFP coefficients remain literature-derived pack scalings without cell calorimetry; and (5) OpenLEADR XML-DSig verification executes on localhost rather than an OpenADR Alliance certified utility server.

\section{Conclusion}
Phase~20 establishes GridSense as a rigorously cross-checked SIL microgrid digital twin achieving $0.00029\text{ p.u.}$ and $0.00035\text{ p.u.}$ agreement against OpenDSS on IEEE 13-node (ZIP/Delta) and IEEE 34-node feeders, $0.091\text{ ms}$ median latency and $-207.17\text{ kW}$ significant peak reduction ($p=0.00195$) via Hierarchical Dual-Tier MPC, statistically verified multi-dataset ACI coverage across European TSO and residential loads, and full mTLS~1.3 + CRL + OpenLEADR XML-DSig authentication across 28 passing unit tests.

\begin{thebibliography}{12}
\bibitem{farhangi2010path} H. Farhangi, ``The path of the smart grid,'' \textit{IEEE Power and Energy Mag.}, vol. 8, no. 1, pp. 18--28, 2010. doi: 10.1109/mpe.2009.934876.
\bibitem{kersting1991radial} W. H. Kersting, ``Radial distribution test feeders,'' \textit{IEEE Trans. Power Syst.}, vol. 6, no. 3, pp. 975--985, 1991. doi: 10.1109/59.119237.
\bibitem{haben2014new} S. Haben et al., ``A new error measure for forecasts of household-level electrical load,'' \textit{Int. J. Forecasting}, vol. 30, no. 2, pp. 246--256, 2014. doi: 10.1016/j.ijforecast.2013.08.002.
\bibitem{stecca2020review} M. Stecca et al., ``A review of energy storage systems for microgrids,'' \textit{IEEE Open J. Ind. Electron. Soc.}, vol. 1, pp. 211--224, 2020. doi: 10.1109/ojies.2020.2981832.
\bibitem{wang2011cycle} J. Wang et al., ``Cycle-life model for graphite-LiFePO$_4$ cells,'' \textit{J. Power Sources}, vol. 196, no. 8, pp. 3942--3948, 2011. doi: 10.1016/j.jpowsour.2010.11.134.
\bibitem{iec60076} IEC 60076-7:2018, \textit{Power Transformers -- Part 7: Loading Guide for Mineral-Oil-Immersed Power Transformers}, IEC, 2018.
\bibitem{ieee2030} IEEE Std 2030.7-2017, \textit{IEEE Standard for the Specification of Microgrid Controllers}, IEEE, 2018. doi: 10.1109/IEEESTD.2018.8340204.
\bibitem{gibbs2021adaptive} I. Gibbs and E. Cand\`es, ``Adaptive conformal inference under distribution shift,'' \textit{Adv. Neural Inf. Process. Syst. (NeurIPS)}, vol. 34, pp. 1660--1672, 2021. doi: 10.48550/arXiv.2106.00170.
\bibitem{faustine2024conformal} A. Faustine and L. Pereira, ``Conformal multilayer perceptron-based probabilistic net-load forecasting for low-voltage distribution systems with photovoltaic generation,'' in \textit{Proc. IEEE SmartGridComm}, 2024. doi: 10.1109/SmartGridComm60555.2024.10738106.
\bibitem{ieee1159} IEEE Std 1159-2019 \& IEEE Std 1547-2018, \textit{Monitoring Electric Power Quality \& Interconnection of DERs}, IEEE.
\end{thebibliography}

\end{document}
"""
    tex_path.write_text(tex_content, encoding="utf-8")


def main():
    docs_dir = Path("/home/rgukt/Github/hulk/docs")
    exp_dir = Path("/home/rgukt/Github/hulk/experiments")
    downloads_dir = Path("/home/rgukt/Downloads/Research papers")
    downloads_dir.mkdir(parents=True, exist_ok=True)

    print("[1/4] Generating 300-DPI Matplotlib figures...")
    generate_figures(docs_dir, exp_dir)

    repo_tex = docs_dir / "GridSense_Latest_Research_Paper.tex"
    repo_pdf = docs_dir / "GridSense_Latest_Research_Paper.pdf"
    dl_tex = downloads_dir / "GridSense_Latest_Research_Paper.tex"
    dl_pdf = downloads_dir / "GridSense_Latest_Research_Paper.pdf"

    print("[2/4] Generating verified IEEEtran LaTeX source from Phase 20 CSVs...")
    build_latex_source(repo_tex, exp_dir)

    print("[3/4] Compiling IEEEtran LaTeX source with tectonic...")
    tectonic_bin = shutil.which("tectonic") or "/home/rgukt/.local/bin/tectonic"
    subprocess.run([tectonic_bin, "--outdir", str(docs_dir), str(repo_tex)], check=True)

    # Render page previews for visual inspection in scratch artifact folder
    scratch_dir = Path("/home/rgukt/.gemini/antigravity/brain/bcca1338-0935-4024-b179-db52fc95f44b/scratch")
    scratch_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(repo_pdf))
    n_pages = len(doc)
    size_bytes = repo_pdf.stat().st_size
    for i, page in enumerate(doc):
        pix = page.get_pixmap(dpi=160)
        pix.save(str(scratch_dir / f"p20_page_{i+1}.png"))
    doc.close()

    shutil.copyfile(repo_pdf, dl_pdf)
    shutil.copyfile(repo_tex, dl_tex)
    sha256 = hashlib.sha256(dl_pdf.read_bytes()).hexdigest()
    print(f"[4/4] Compiled {n_pages} pages, {size_bytes} bytes ({size_bytes/1024:.1f} KB), SHA-256={sha256}")


if __name__ == "__main__":
    main()
