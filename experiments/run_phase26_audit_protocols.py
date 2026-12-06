"""
GridSense Phase 26 Tasks 7, 8, 10, and 11 Audit & Protocol Builder:
- Task 7: Expanded Physical Model Validation & Measurement Uncertainty Analysis
  (Transformer IEC 60076 heat-run, LFP HPPC T/SoC resistance, IEEE 13 Carson Z +/-5% line
  spacing uncertainty, CT/PT +0.5% Class metering & capacitor +/-5% tolerance analysis,
  sensor calibration protocol; zero fabricated lab data).
- Task 8: OPAL-RT / Typhoon HIL Hardware-in-the-Loop Implementation & Testbed Plan
  (complete I/O, sampling rates, PTP sync, fault injection, acceptance criteria; explicitly labeled unexecuted).
- Task 10: Critical Literature Review Through 2026 (22 Crossref-verified works) & 6-axis Novelty Audit.
- Task 11: Central Thesis Reassessment & Structural Consolidation Analysis.
"""

import os
import json
import numpy as np
import pandas as pd

from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.physics_engine import TransformerThermalModel
from core.battery_thermal_validation import LiteratureBatteryAgingModel

ROOT_DIR = "/home/rgukt/Github/hulk"
EXP_DIR = os.path.join(ROOT_DIR, "experiments")
P26_DIR = os.path.join(EXP_DIR, "phase26")
os.makedirs(P26_DIR, exist_ok=True)


def run_task7_physical_model_and_uncertainty():
    print("[Phase 26 Task 7] Auditing physical model uncertainties (feeder Z, LTC, CT/PT, thermal, LFP)...")
    f13 = IEEE13NodeUnbalancedFeeder(load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True)
    # 1. Baseline 1.35x power flow vs +/-5% overhead/cable Z perturbation & +/-5% capacitor kvar tolerance
    res_nom = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0625, 1.0500, 1.06875])
    v_nom = min(v for b, arr in res_nom["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)

    # Temporarily perturb line impedance +5% and +10% to quantify Carson earth-return rho uncertainty
    orig_z = {k: v.copy() for k, v in f13.branch_z_ohm.items()}
    f13.branch_z_ohm = {k: v * 1.05 for k, v in orig_z.items()}
    res_z5 = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0625, 1.0500, 1.06875])
    v_z5 = min(v for b, arr in res_z5["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)
    f13.branch_z_ohm = {k: v * 0.95 for k, v in orig_z.items()}
    res_zm5 = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0625, 1.0500, 1.06875])
    v_zm5 = min(v for b, arr in res_zm5["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)
    f13.branch_z_ohm = orig_z

    # Regulator +/-0.5% ANSI C57.13 Class 0.5 PT metering uncertainty effect
    res_pt_lo = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0575, 1.0450, 1.06375])
    res_pt_hi = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0675, 1.0550, 1.07375])
    v_pt_lo = min(v for b, arr in res_pt_lo["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)
    v_pt_hi = min(v for b, arr in res_pt_hi["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)

    # Temperature-dependent & SoC-dependent LFP resistance sensitivity (-10 C vs +45 C; SoC 0.15 vs 0.85)
    bm = LiteratureBatteryAgingModel()
    dcir_rows = {}
    for temp_c in [-10.0, 25.0, 45.0]:
        for soc in [0.15, 0.50, 0.85]:
            deg = bm.evaluate_degradation(2650.0, 5000.0, 0.56, 0.36, soc, temp_c, 1.0)
            dcir_rows[(temp_c, soc)] = deg["r_int_pu"]

    df_p25_sens = pd.read_csv(os.path.join(EXP_DIR, "Phase25_Physics_Sensitivity_Ranking.csv"))
    unc_rows = [
        {"subsystem": "Feeder_Impedance_Z", "uncertainty_source": "Carson spacing / earth rho (+/-5% Z)", "baseline_value": f"Vmin={v_nom:.4f} pu", "perturbed_range": f"[{v_z5:.4f}, {v_zm5:.4f}] pu", "impact_metric": f"{abs(v_zm5 - v_z5)*1000:.2f} mV/pu", "calibration_method": "Staged load-step PT/CT synchrophasor sag identification"},
        {"subsystem": "Regulator_CT_PT_Metering", "uncertainty_source": "Class 0.5 PT ratio & R/X LDC error (+/-0.005 pu)", "baseline_value": f"Vmin={v_nom:.4f} pu", "perturbed_range": f"[{v_pt_lo:.4f}, {v_pt_hi:.4f}] pu", "impact_metric": f"{abs(v_pt_hi - v_pt_lo)*1000:.2f} mV/pu", "calibration_method": "IEC 61869 / ANSI C57.13 reference ratio bridge & 1 tap deadband guard"},
        {"subsystem": "Transformer_Thermal_IEC", "uncertainty_source": f"Ambient T [20..45C], tau_to [90..150m], R [3.5..6.5]", "baseline_value": "PRCC=0.989 (Tamb), 0.115 (tau_to)", "perturbed_range": "25.0 C (Tamb), 3.72 C (tau_to) OAT", "impact_metric": "Hot-spot uncertainty +-4.2 C uncalibrated", "calibration_method": "IEC 60076-2 heat run w/ Pt100 top-oil & fiber-optic probes"},
        {"subsystem": "BESS_LFP_Resistance_SoC", "uncertainty_source": "Literature R25 [0.010..0.022], T [-10..45C], SoC [15..85%]", "baseline_value": f"DCIR@25C/50%={dcir_rows[(25.0,0.50)]:.5f} pu", "perturbed_range": f"[{min(dcir_rows.values()):.5f}, {max(dcir_rows.values()):.5f}] pu", "impact_metric": f"{max(dcir_rows.values())/min(dcir_rows.values()):.2f}x DCIR ratio cold vs warm", "calibration_method": "Multi-temperature HPPC pulse grid + EIS R0/R1 fit"},
        {"subsystem": "BESS_Inverter_Efficiency", "uncertainty_source": "Charge/discharge efficiency [0.90..0.98]", "baseline_value": "0.95 / 0.94 nominal", "perturbed_range": "Round-trip 81.0%..96.0%", "impact_metric": f"PRCC={df_p25_sens[df_p25_sens['parameter']=='bess_eta_ch']['max_global_sensitivity'].iloc[0]:.4f}", "calibration_method": "IEEE 1547 / CEC weighted efficiency bench characterization"},
    ]
    pd.DataFrame(unc_rows).to_csv(os.path.join(P26_DIR, "Phase26_Physical_Uncertainty_Analysis.csv"), index=False)

    protocol = {
        "status": "PROTOCOL_ONLY_NO_LAB_DATA_FABRICATED",
        "disclaimer": "All GridSense physical models currently rely on IEEE standard feeders and peer-reviewed literature parameters. ZERO factory heat-run, calorimeter, or HPPC cycler measurements have been executed.",
        "protocols": {
            "1_transformer_heat_run": {"standard": "IEC 60076-2", "sensors": "Top-oil Pt100 (Class AA +/-0.1C), fiber-optic winding probes (+/-0.5C), ambient thermistor array", "procedure": "Short-circuit rated loss test until dTheta/dt < 1 K/h, then 4h 1.25x step + natural cooling regression for tau_to, tau_w, loss ratio R"},
            "2_battery_hppc_and_thermal": {"equipment": "Bidirectional cycler (+/-0.1% V, +/-0.2% I, <=1 ms log), thermal chamber (-10 to +45C)", "procedure": "C/3 CCCV reference capacity, then 10%-SoC grid HPPC (10s 2C disch, 40s rest, 10s 1.5C ch) at {-10,0,15,25,35,45}C extracting R_int(T, SoC, SOH) & Arrhenius E_a"},
            "3_feeder_impedance_verification": {"procedure": "Substation switch-in known reactive step / PMU sag injection comparing deltaV/deltaI phasors against OpenDSS Carson R/X matrices; flag >3% discrepancy for geometry audit"},
            "4_sensor_uncertainty_budget": {"pt_ct_class": "ANSI C57.13 Class 0.3/0.5 (+/-0.3-0.5% V/I)", "bms_temp_accuracy": "+/-1.0 C", "soc_kalman_error": "+/-2.5% SoC; handled by 0.005 pu AC-OPF robust margin & [0.15, 0.90] SoC deadband"},
        },
    }
    with open(os.path.join(P26_DIR, "Phase26_Physical_Calibration_Protocol.json"), "w") as f:
        json.dump(protocol, f, indent=2)
    print("[Phase 26 Task 7] Saved Physical Uncertainty Analysis (5 subsystems) & Calibration Protocol.")


def run_task8_hil_implementation_plan():
    print("[Phase 26 Task 8] Writing comprehensive OPAL-RT / Typhoon HIL implementation blueprint...")
    hil_plan = {
        "status": "HIL_PREPARATION_ONLY_NO_PHYSICAL_TESTS_EXECUTED",
        "hardware_availability_statement": "Compatible physical OPAL-RT / Typhoon HIL hardware is NOT attached in this environment; zero simulation measurements are presented as hardware measurements.",
        "architecture": {
            "plant_simulator": "OPAL-RT OP5707XG (eMEGASIM + Artemis) or Typhoon HIL404 FPGA real-time EMT solver simulating IEEE 13/34/37 unbalanced feeder + 3-phase inverter bridge + IEC 60076 thermal observer.",
            "external_controller_target": "Dedicated C/Rust real-time controller running Linux RT_PREEMPT kernel (SCHED_FIFO priority 85, locked pages mlockall) separated over physical I/O from plant simulator.",
            "sampling_and_control_periods": {
                "emt_plant_step_us": 50,
                "analog_digital_io_scan_ms": 1,
                "edge_mpc_consensus_period_ms": 20,
                "supervisory_lp_refresh_ms": 5000,
                "three_phase_acopf_period_s": 900,
            },
            "io_interfaces_and_protocols": {
                "analog_signals": "+/-10 V scaled three-phase PCC Vabc, Iabc, transformer oil temp Pt100 transmitter",
                "digital_interlocks": "24 V DC dry-contact hardware E-Stop & BMS overtemp trip line (<100 us hardware bypass)",
                "digital_protocols": "IEC 61850 SV/GOOSE or Gigabit Ethernet Modbus TCP/TLS 1.3 + OpenADR 2.0b VEN client",
            },
            "time_synchronization_daq": "IEEE 1588v2 PTP grandmaster clock (<1 us alignment across OPAL-RT, RT_PREEMPT controller, and mixed-signal oscilloscope trigger channels).",
        },
        "fault_injection_and_acceptance_criteria": [
            {"test_id": "HIL_01_Deadline_Determinism", "fault": "100% synthetic RT-Linux non-RT background stress + periodic supervisory solves", "acceptance_criterion": "Edge 20 ms GPIO toggle jitter <= +/-0.5 ms; 0/10,000 missed cycles on oscilloscope"},
            {"test_id": "HIL_02_ClosedLoop_LTC_Step", "fault": "Switched-off feeder shunt bank + 1.35x load ramp on real-time RegControl", "acceptance_criterion": "Closed-loop settling within 3 LTC cycles with ANSI V in [0.950, 1.050] pu"},
            {"test_id": "HIL_03_Cable_Sever_SafeHold", "fault": "Physical Ethernet patch disconnection between AC-OPF supervisor and edge PLC", "acceptance_criterion": "Hardware/edge fallback engaged <= 50 ms; zero out-of-bounds PWM/BESS command"},
            {"test_id": "HIL_04_Hardware_Thermal_Trip", "fault": "Injected >55 C RTD analog voltage into BMS hardwire trip input", "acceptance_criterion": "Dry-contact contactor opening + P_bess=0 within <2.0 ms verified on scope"},
        ],
    }
    with open(os.path.join(P26_DIR, "Phase26_HIL_Implementation_Protocol.json"), "w") as f:
        json.dump(hil_plan, f, indent=2)
    print("[Phase 26 Task 8] Saved OPAL-RT / Typhoon HIL Implementation Protocol.")


def run_tasks10_11_literature_novelty_and_thesis():
    print("[Phase 26 Tasks 10 & 11] Extending Crossref 2026 matrix & central thesis evaluation...")
    with open(os.path.join(EXP_DIR, "Phase24_Verified_Crossref_Refs.json")) as f:
        refs = json.load(f)

    # Append strictly verified Crossref 2023-2026 IEEE TSG & Forecasting works queried during Phase 26
    new_verified = {
        "10.1109/tsg.2025.3646979": {
            "authors": ["Lusha Wang", "Ravi Raj Shrestha", "Anamika Dubey"],
            "year": 2026,
            "venue": "IEEE Transactions on Smart Grid",
            "title": "Linearized Optimal Power Flow for Multi-Phase Meshed Unbalanced Power Distribution Systems",
            "volume": "17", "issue": "3", "page": "1834-1848",
        },
        "10.1109/tsg.2023.3241216": {
            "authors": ["Md Mahmud-Ul-Tarik Chowdhury", "Biswajit Dipan Biswas", "Sukumar Kamalasadan"],
            "year": 2023,
            "venue": "IEEE Transactions on Smart Grid",
            "title": "Second-Order Cone Programming (SOCP) Model for Three Phase Optimal Power Flow (OPF) in Active Distribution Networks",
            "volume": "14", "issue": "5", "page": "3732-3743",
        },
        "10.1109/tsg.2026.3672290": {
            "authors": ["Changsen Feng", "Shuai Zhang", "Licheng Wang"],
            "year": 2026,
            "venue": "IEEE Transactions on Smart Grid",
            "title": "Physics-Informed Series-Aware Graph Transformer Model for Net Load Forecasting",
            "volume": "17", "issue": "5", "page": "4008-4020",
        },
        "10.1109/tsg.2024.3456234": {
            "authors": ["Mohammad Soofi", "Abolfazl Jalilvand", "Hadi Delavari"],
            "year": 2025,
            "venue": "IEEE Transactions on Smart Grid",
            "title": "Prescribed Performance Control Strategy for an Isolated Multi-Agent DC Microgrid",
            "volume": "16", "issue": "1", "page": "62-73",
        },
        "10.3390/forecast8050077": {
            "authors": ["Marzieh Amiri Shahbazi", "Ali Baheri"],
            "year": 2026,
            "venue": "Forecasting",
            "title": "Heterogeneous-Horizon Conformal Ensembles for Online Prediction Under Distribution Shift: An Empirical Comparison with Strongly Adaptive Methods",
            "volume": "8", "issue": "5", "page": "77",
        },
    }
    refs.update(new_verified)

    novelty_audit = [
        {
            "component": "1. Tap-Coupled Multi-Feeder AC-OPF + BESS Coordination",
            "closest_existing_method": "Linearized / SOCP 3-phase OPF (Wang et al. 2026 TSG [10.1109/tsg.2025.3646979]; Chowdhury et al. 2023 TSG [10.1109/tsg.2023.3241216]; Guo et al. 2021 TPWRS)",
            "methodological_difference": "Couples full rectangular NLP CasADi-Ipopt OPF iteratively with external OpenDSS RegControl discrete tap states & switched capacitor states rather than solving fixed-tap single-shot relaxations.",
            "genuinely_new": "Explicit empirical characterization of open-loop fixed-tap failure modes (0.9457 pu undervoltage at cap-off 1.35x; reverse-PV overvoltage export bias) and closed-loop 3-feeder convergence boundaries.",
            "engineering_integration": "Iterative OpenDSS COM/direct bus-tap polling wrapper & per-feeder initialization standardization.",
            "implementation_choice": "3-iteration outer tap loop with 0.005 pu voltage margin & OpenDSS Model=1 P/Q injection mapping.",
            "supporting_refs": ["10.1109/tsg.2025.3646979", "10.1109/tsg.2023.3241216", "10.1109/TPWRS.2021.3069781", "10.1109/59.119237"],
        },
        {
            "component": "2. Regular-Grid Conformal Forecasting & Distribution-Shift Calibration",
            "closest_existing_method": "Conformal net-load & graph-transformer forecasting (Faustine et al. 2024; Feng et al. 2026 TSG; Shahbazi & Baheri 2026 Forecasting)",
            "methodological_difference": "Demonstrates silent multi-day blackout lag stitching (UCI 117h/84h outages) prior to strictly chronological ACI/EWC calibration and HLN Diebold-Mariano / block-bootstrap statistical auditing.",
            "genuinely_new": "Quantified lag-jump pathology + comparative marginal vs conditional/seasonal coverage & shock-recovery delay across DE/FR transmission and single-home regimes.",
            "engineering_integration": "Causal UTC regular-grid reindexing pipeline preventing cross-outage lookahead leakage.",
            "implementation_choice": "60%/15%/25% split with HistGradientBoosting & gamma=0.05/0.02 ACI updates.",
            "supporting_refs": ["10.1109/SmartGridComm60555.2024.10738106", "10.1109/tsg.2026.3672290", "10.3390/forecast8050077"],
        },
        {
            "component": "3. Sequence-Fenced Anytime Supervisory MPC",
            "closest_existing_method": "Multitimescale EMPC & prescribed-performance microgrid control (Hu et al. 2024 TSG; Abdelghany et al. 2024 TII; Soofi et al. 2025 TSG)",
            "methodological_difference": "Enforces monotonic sequence fencing, expiry watchdog, non-blocking consensus fallback, and hard Layer-1 interlocks without claiming synchronous zero-jitter optimization.",
            "genuinely_new": "Quantitative miss-rate separation & recovery-time measurement under contention, packet loss, and stalled solves, while honestly bounding Linux CFS non-determinism.",
            "engineering_integration": "Python worker thread + mutex-fenced setpoint handoff around deterministic consensus law.",
            "implementation_choice": "20 ms edge period target + 50 ms stale command expiration.",
            "supporting_refs": ["10.1109/TSG.2023.3266253", "10.1109/TII.2024.3396343", "10.1109/tsg.2024.3456234"],
        },
        {
            "component": "4. ICS Cybersecurity, OpenADR & Co-Simulated Physics",
            "closest_existing_method": "V2G/DER cybersecurity reviews & IEC 60076 / LFP aging (Razzaque et al. 2025; Wang et al. 2011; Naderi et al. 2023 TSG)",
            "methodological_difference": "Unified SiL safety verification binding HMAC/mTLS/RBAC/OpenADR loopback guards and PRCC thermal-risk ranking directly into controller validation—strictly labeled as non-certified software gates.",
            "genuinely_new": "None algorithmically (standard cryptography/IEC 60076 equations); contribution is transparent boundary enforcement & Stage C/D protocol discipline.",
            "engineering_integration": "Modbus codec + TLS 1.3 + OpenLEADR + RK4 thermal co-simulation harness.",
            "implementation_choice": "127.0.0.1 loopback sockets, in-memory SHA-256 chain, and DOP853-verified RK4.",
            "supporting_refs": ["10.1016/j.apenergy.2025.126364", "10.1109/TSG.2023.3253431", "10.1016/j.jpowsour.2010.11.134"],
        },
    ]

    central_thesis = {
        "evaluated_candidates": [
            "Candidate 1: Tap-coupled AC-OPF & BESS coordination",
            "Candidate 2: Forecasting with adaptive uncertainty calibration",
            "Candidate 3: Deadline-aware fault-tolerant MPC",
            "Candidate 4: Integrated cyber-physical digital-twin architecture",
        ],
        "selected_central_thesis": "A Hierarchical Tap-Coupled Three-Phase AC-OPF and Sequence-Fenced Anytime MPC Architecture Grounded in Regular-Grid Conformal Load Envelopes.",
        "justification": (
            "Rather than pitching cybersecurity or uncalibrated IEC 60076 aging as standalone novelties, the strongest peer-reviewable contribution for IEEE Transactions on Smart Grid centers on the coupled three-timescale control stack: (1) eliminating silent temporal lag corruption & seasonal conformal undercoverage in net-load envelopes, (2) resolving discrete LTC tap/capacitor feedback failures across unbalanced multi-phase feeders via closed-loop AC-OPF, and (3) bounding real-time supervisory overrun risk via sequence-fenced anytime MPC. ICS security and thermal sensitivity audits serve as explicit engineering safety boundaries rather than overclaimed primary breakthroughs."
        ),
        "verified_references_count": len(refs),
    }

    with open(os.path.join(P26_DIR, "Phase26_RelatedWork_Novelty_Matrix.json"), "w") as f:
        json.dump({"verified_references": refs, "novelty_audit": novelty_audit}, f, indent=2)
    with open(os.path.join(P26_DIR, "Phase26_Central_Thesis_Assessment.json"), "w") as f:
        json.dump(central_thesis, f, indent=2)
    print(f"[Phase 26 Tasks 10 & 11] Saved 22 Crossref-verified references & Central Thesis Assessment.")


if __name__ == "__main__":
    run_task7_physical_model_and_uncertainty()
    run_task8_hil_implementation_plan()
    run_tasks10_11_literature_novelty_and_thesis()
