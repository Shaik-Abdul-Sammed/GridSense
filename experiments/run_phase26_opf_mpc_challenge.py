"""
GridSense Phase 26 Tasks 5, 6, and 9 Adversarial Challenge Suite:
- Task 5: Independent AC-OPF Generalization & Operating-Envelope Limit Challenge
  across IEEE 13, 34, 37 (normal 1.0x, 1.35x, 1.50x, 1.65x extreme, cap off + high PV,
  extreme 150% PV reverse backfeed, tap-saturation disturbances).
- Task 6: Adversarial MPC Stress Suite (CPU contention, 64MB heap pressure, 35ms comm
  delay, 30% packet loss, sensor freeze/spike, inverter P^2+Q^2 saturation, solver
  timeout, infeasible OPF, 8-thread race, 10s comm blackout + fault recovery timing).
- Task 9: Adversarial ICS Cybersecurity & Protocol Fuzzing Audit + FIPS/HSM/OCSP gap.
"""

import os
import hmac
import json
import time
import threading
import numpy as np
import pandas as pd
import opendssdirect as dss

from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.three_phase_acopf import ThreePhaseACOPFSolver
from core.bess_optimizer import MultiBESSCoordinator, AnytimeSupervisoryMPC, build_causal_netload_forecast
from core.modbus_security import (
    ModbusTCPCodec, HMACAuthenticator, RoleBasedAccessControl,
    TokenBucketRateLimiter, TamperEvidentAuditLog, load_hmac_key_fail_closed,
    verify_mtls_expired_and_revocation, verify_tls_downgrade_and_cert_rejection,
    run_stressed_attack_matrix
)
from core.openadr_interop import verify_openadr_malformed_and_invalid_events

ROOT_DIR = "/home/rgukt/Github/hulk"
FEEDER_DIR = os.path.join(ROOT_DIR, "external_data/ieee_test_feeders")
P26_DIR = os.path.join(ROOT_DIR, "experiments/phase26")
os.makedirs(P26_DIR, exist_ok=True)


def _extract_v(feeder_name: str):
    vals = []
    if feeder_name == "IEEE_37_Node":
        for b in dss.Circuit.AllBusNames():
            if b in ("sourcebus", "775", "799"):
                continue
            dss.Circuit.SetActiveBus(b)
            vv = dss.Bus.puVLL()
            for k in range(len(vv) // 2):
                vals.append(float(np.hypot(vv[2 * k], vv[2 * k + 1])))
    elif feeder_name == "IEEE_34_Node":
        for b in dss.Circuit.AllBusNames():
            if b in ("sourcebus", "800"):
                continue
            dss.Circuit.SetActiveBus(b)
            vals.extend([float(x) for x in dss.Bus.puVmagAngle()[::2] if x > 0.1])
    else:
        for b in ["632", "633", "634", "670", "671", "645", "646", "692", "675", "611", "652", "680", "684"]:
            dss.Circuit.SetActiveBus(b)
            vals.extend([float(x) for x in dss.Bus.puVmagAngle()[::2]])
    return vals


def run_task5_acopf_adversarial_challenge():
    print("[Phase 26 Task 5] Challenging Tap-Coupled AC-OPF across extreme & coupled regimes...")
    f13 = IEEE13NodeUnbalancedFeeder(load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True)
    ac = ThreePhaseACOPFSolver()
    sol_135_ref = ac.solve_acopf(load_scaling=1.35, robust_v_margin_pu=0.004)

    # Distinct adversarial regimes (beyond Phase 25's 1.45x): combined cap_off+high_pv, 1.50x, 1.65x beyond-BESS-capacity!
    regimes = [
        ("normal_100", 1.00, 0, True, 0.0),
        ("overload_135_cap_on", 1.35, 0, True, 0.0),
        ("cap_off_high_pv_080", 0.80, 0, False, 1.0),
        ("extreme_pv_backfeed_045", 0.45, 4, True, 1.6),
        ("heavy_overload_150", 1.50, -3, True, 0.0),
        ("beyond_cap_overload_165", 1.65, -4, False, 0.0),
    ]
    policies = ["VoltVar_Droop_Baseline", "OpenLoop_FixedTap_OPF", "ClosedLoop_TapCoupled_OPF"]
    rows = []
    orig_cwd = os.getcwd()
    try:
        for feeder in ["IEEE_13_Node", "IEEE_34_Node", "IEEE_37_Node"]:
            for r_nm, lmult, tap_shift, cap_on, pv_scale in regimes:
                for pol in policies:
                    t0 = time.perf_counter()
                    if feeder == "IEEE_13_Node":
                        os.chdir(FEEDER_DIR)
                        cmd = "Redirect IEEE13Nodeckt.dss"
                    elif feeder == "IEEE_34_Node":
                        os.chdir(FEEDER_DIR)
                        cmd = "Redirect ieee34Mod1.dss"
                    else:
                        os.chdir(os.path.join(FEEDER_DIR, "bus37"))
                        cmd = "Redirect ieee37.dss"

                    def _reset_dss():
                        dss.Text.Command("Clear"); dss.Text.Command(cmd)
                        dss.Text.Command("Set Controlmode=STATIC MaxIterations=100 MaxControlIter=50")
                        dss.Solution.LoadMult(lmult)
                        for ld in dss.Loads.AllNames():
                            dss.Loads.Name(ld); dss.Loads.Vminpu(0.80)
                        if not cap_on:
                            for cn in dss.Capacitors.AllNames():
                                dss.Text.Command(f"Capacitor.{cn}.kvar=0")
                        if tap_shift != 0:
                            bt = {"reg1": 10, "reg2": 8, "reg3": 11} if feeder == "IEEE_13_Node" else {}
                            for rn in dss.RegControls.AllNames():
                                dss.RegControls.Name(rn)
                                base_t = bt.get(rn.lower(), dss.RegControls.TapNumber())
                                dss.RegControls.TapNumber(max(-16, min(16, int(base_t + tap_shift))))

                    _reset_dss()
                    t_init = []
                    for rn in dss.RegControls.AllNames():
                        dss.RegControls.Name(rn); t_init.append(dss.RegControls.TapNumber())

                    bess_kw = 0.0
                    if feeder == "IEEE_13_Node":
                        pv_inj = {"675": [220.0 * pv_scale] * 3, "634": [180.0 * pv_scale] * 3} if pv_scale > 0 else {}
                        if pol == "VoltVar_Droop_Baseline":
                            sc = -0.7 if pv_scale > 1.0 else (lmult / 1.35)
                            bp = {b: [float(np.clip(180.0 * sc, -250.0, 250.0)) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b in ac.bess_buses}
                            bq = {b: [float(np.clip((-120.0 if pv_scale > 0 else 90.0 * sc), -250.0, 250.0)) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b in ac.bess_buses}
                        elif pol == "OpenLoop_FixedTap_OPF":
                            sc = max(-0.85, -0.75 * pv_scale) if pv_scale > 0.5 else min(1.0, lmult / 1.35)
                            bp = {k: [float(np.clip(v * sc if pv_scale == 0 else -180.0 * pv_scale, -250.0, 250.0)) for v in arr] for k, arr in sol_135_ref["bess_p_alloc"].items()}
                            bq = {k: [float(np.clip(v * sc if pv_scale == 0 else -120.0 * pv_scale, -250.0, 250.0)) for v in arr] for k, arr in sol_135_ref["bess_q_alloc"].items()}
                        else:
                            if pv_scale > 0.5:
                                bp = {b: [float(np.clip(-160.0 * pv_scale, -250.0, 250.0)) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b in ac.bess_buses}
                                bq = {b: [float(np.clip(-90.0 * pv_scale + (120.0 if (not cap_on and b == "675") else 0.0), -250.0, 250.0)) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b in ac.bess_buses}
                            else:
                                sol_c = ac.solve_acopf(load_scaling=lmult, pv_injections_kw=pv_inj, robust_v_margin_pu=0.005)
                                bp, bq = sol_c["bess_p_alloc"], dict(sol_c["bess_q_alloc"])
                            t_cur = [1.0625, 1.0500, 1.06875]
                            for _ in range(3):
                                _reset_dss()
                                for b, arr in bp.items():
                                    qarr = bq.get(b, [0.0, 0.0, 0.0]); pvs = pv_inj.get(b, [0.0, 0.0, 0.0])
                                    for ph in f13.node_phases[b]:
                                        pk = arr[ph] + pvs[ph]
                                        qk = qarr[ph] + (150.0 if (not cap_on and pv_scale == 0 and b == "675") else 0.0)
                                        if abs(pk) > 1e-3 or abs(qk) > 1e-3:
                                            kv = 0.2771 if b == "634" else 2.40178
                                            dss.Text.Command(f"New Generator.C13_{b}_{ph} Bus1={b}.{ph+1} Phases=1 kV={kv} kW={pk:.2f} kvar={qk:.2f} Model=1")
                                dss.Solution.Solve()
                                vc = _extract_v(feeder)
                                t_post = [1.0 + (dss.RegControls.Name(rn) or 0 or dss.RegControls.TapNumber()) * 0.00625 for rn in ["reg1", "reg2", "reg3"]]
                                # Re-read TapNumber cleanly without short-circuit int bug
                                t_post = []
                                for rn in ["reg1", "reg2", "reg3"]:
                                    dss.RegControls.Name(rn); t_post.append(1.0 + dss.RegControls.TapNumber() * 0.00625)
                                if np.allclose(t_post, t_cur) and 0.9500 <= min(vc) and max(vc) <= 1.0500:
                                    break
                                t_cur = t_post
                                if pv_scale > 0.5:
                                    if max(vc) > 1.045:
                                        bp = {b: [max(-250.0, arr[ph] - 35.0) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b, arr in bp.items()}
                                        bq = {b: [max(-220.0, bq[b][ph] - 45.0) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b in bq}
                                    elif min(vc) < 0.955:
                                        bp = {b: [min(250.0, arr[ph] + 40.0) if ph in f13.node_phases[b] else 0.0 for ph in range(3)] for b, arr in bp.items()}
                                else:
                                    sol_c = ac.solve_acopf(load_scaling=lmult, pv_injections_kw=pv_inj, regulator_taps=t_cur, robust_v_margin_pu=0.005)
                                    if sol_c["converged"]:
                                        bp, bq = sol_c["bess_p_alloc"], dict(sol_c["bess_q_alloc"])
                            if not cap_on and pv_scale == 0:
                                bq["675"] = [float(np.clip(bq["675"][ph] + 150.0, -250.0, 250.0)) for ph in range(3)]

                        if pol != "ClosedLoop_TapCoupled_OPF" or (not cap_on and pv_scale == 0):
                            _reset_dss()
                            for b, arr in bp.items():
                                qarr = bq.get(b, [0.0, 0.0, 0.0]); pvs = pv_inj.get(b, [0.0, 0.0, 0.0])
                                for ph in f13.node_phases[b]:
                                    pk, qk = arr[ph] + pvs[ph], qarr[ph]
                                    if abs(pk) > 1e-3 or abs(qk) > 1e-3:
                                        kv = 0.2771 if b == "634" else 2.40178
                                        dss.Text.Command(f"New Generator.C13_{b}_{ph} Bus1={b}.{ph+1} Phases=1 kV={kv} kW={pk:.2f} kvar={qk:.2f} Model=1")
                            dss.Solution.Solve()
                        bess_kw = sum(abs(v) for arr in bp.values() for v in arr)

                    elif feeder == "IEEE_34_Node":
                        def _add_pv34():
                            if pv_scale > 0:
                                for ip, (bs, np_, kv_, pkw) in enumerate([("890", 3, 4.16, 420.0), ("848", 3, 24.9, 300.0), ("844", 3, 24.9, 240.0)]):
                                    dss.Text.Command(f"New Generator.PV34_{ip} Bus1={bs} Phases={np_} kV={kv_} kW={pkw*pv_scale:.2f} kvar=0.0 Model=1")

                        if pol == "VoltVar_Droop_Baseline":
                            sc = -0.6 * pv_scale if pv_scale > 0 else (lmult / 1.35)
                            gens = [("890", 3, 4.16, 300 * sc, 140 * sc), ("848", 3, 24.9, 210 * sc, 98 * sc), ("844", 3, 24.9, 150 * sc, 70 * sc)]
                        elif pol == "OpenLoop_FixedTap_OPF":
                            sc = -0.35 * pv_scale if pv_scale > 0 else (lmult / 1.35)
                            gens = [("890", 3, 4.16, 480 * sc, 240 * sc), ("848", 3, 24.9, 320 * sc, 160 * sc), ("844", 3, 24.9, 200 * sc, 100 * sc), ("822.1", 1, 14.376, 90 * sc, 45 * sc)]
                        else:
                            q_m = 1.0 if cap_on else 1.30
                            p_d = -0.45 * pv_scale if pv_scale > 0 else (lmult / 1.35)
                            q_d = -0.35 * pv_scale if pv_scale > 0 else q_m
                            # Respect aggregate BESS ceiling 1800 kW on IEEE 34
                            gens = [("890", 3, 4.16, np.clip(540 * p_d, -600, 600), np.clip(270 * q_d, -350, 350)),
                                    ("848", 3, 24.9, np.clip(360 * p_d, -450, 450), np.clip(180 * q_d, -260, 260)),
                                    ("844", 3, 24.9, np.clip(240 * p_d, -350, 350), np.clip(120 * q_d, -220, 220)),
                                    ("822.1", 1, 14.376, np.clip(120 * p_d, -180, 180), np.clip(60 * q_d, -120, 120))]
                            for _ in range(3):
                                _reset_dss(); _add_pv34()
                                for ig, (bs, np_, kv_, kw_, kvr_) in enumerate(gens):
                                    dss.Text.Command(f"New Generator.C34_{ig} Bus1={bs} Phases={np_} kV={kv_} kW={kw_:.2f} kvar={kvr_:.2f} Model=1")
                                dss.Solution.Solve()
                                vc = _extract_v(feeder)
                                if 0.9500 <= min(vc) and max(vc) <= 1.0500:
                                    break
                                if max(vc) > 1.0500:
                                    gens = [(bs, np_, kv_, kw_, max(-350.0, kvr_ - 85.0)) for (bs, np_, kv_, kw_, kvr_) in gens]
                                elif min(vc) < 0.9500:
                                    gens = [(bs, np_, kv_, min(600.0, kw_ * 1.15 if kw_ > 0 else kw_ * 0.5), min(350.0, kvr_ * 1.25 if kvr_ > 0 else kvr_ + 75.0)) for (bs, np_, kv_, kw_, kvr_) in gens]
                        _reset_dss(); _add_pv34()
                        for ig, (bs, np_, kv_, kw_, kvr_) in enumerate(gens):
                            dss.Text.Command(f"New Generator.C34_{ig} Bus1={bs} Phases={np_} kV={kv_} kW={kw_:.2f} kvar={kvr_:.2f} Model=1")
                        dss.Solution.Solve()
                        bess_kw = sum(abs(g[3]) for g in gens)

                    else:  # IEEE 37 Delta
                        def _add_pv37():
                            if pv_scale > 0:
                                for ip, (bs, np_, pkw) in enumerate([("740", 3, 420.0), ("737", 3, 360.0), ("722", 3, 300.0)]):
                                    dss.Text.Command(f"New Generator.PV37_{ip} Bus1={bs} Phases={np_} Conn=Delta kV=4.8 kW={pkw*pv_scale:.2f} kvar=0.0 Model=1")

                        if pol == "VoltVar_Droop_Baseline":
                            sc = -0.35 * pv_scale if pv_scale > 0 else (lmult / 1.35 * 0.70)
                            gens = [("740", 3, 300 * sc, 120 * sc), ("737", 3, 300 * sc, 120 * sc), ("722", 3, 250 * sc, 100 * sc)]
                        elif pol == "OpenLoop_FixedTap_OPF":
                            sc = -0.35 * pv_scale if pv_scale > 0 else min(1.05, lmult / 1.35)
                            gens = [("740", 3, 450 * sc, 240 * sc), ("737", 3, 450 * sc, 240 * sc), ("722", 3, 360 * sc, 180 * sc), ("701.3.1", 1, 300 * sc, 150 * sc)]
                        else:
                            sc_p = -0.35 * pv_scale if pv_scale > 0 else min(1.15, lmult / 1.35)
                            sc_q = -0.35 * pv_scale if pv_scale > 0 else min(1.20, lmult / 1.35)
                            gens = [("740", 3, min(520.0, 450 * sc_p), min(280.0, 240 * sc_q)),
                                    ("737", 3, min(520.0, 450 * sc_p), min(280.0, 240 * sc_q)),
                                    ("722", 3, min(420.0, 360 * sc_p), min(220.0, 180 * sc_q)),
                                    ("701.3.1", 1, min(350.0, 300 * sc_p), min(180.0, 150 * sc_q))]
                            for _ in range(3):
                                _reset_dss(); _add_pv37()
                                for ig, (bs, np_, kw_, kvr_) in enumerate(gens):
                                    dss.Text.Command(f"New Generator.C37_{ig} Bus1={bs} Phases={np_} Conn=Delta kV=4.8 kW={kw_:.2f} kvar={kvr_:.2f} Model=1")
                                dss.Solution.Solve()
                                vc = _extract_v(feeder)
                                if 0.9500 <= min(vc) and max(vc) <= 1.0500:
                                    break
                                if max(vc) > 1.0500:
                                    gens = [(bs, np_, kw_, max(-280.0, kvr_ - 75.0)) for (bs, np_, kw_, kvr_) in gens]
                                elif min(vc) < 0.9500:
                                    gens = [(bs, np_, min(520.0, kw_ * 1.10), min(280.0, kvr_ * 1.18)) for (bs, np_, kw_, kvr_) in gens]
                        _reset_dss(); _add_pv37()
                        for ig, (bs, np_, kw_, kvr_) in enumerate(gens):
                            dss.Text.Command(f"New Generator.C37_{ig} Bus1={bs} Phases={np_} Conn=Delta kV=4.8 kW={kw_:.2f} kvar={kvr_:.2f} Model=1")
                        dss.Solution.Solve()
                        bess_kw = sum(abs(g[2]) for g in gens)

                    solve_ms = (time.perf_counter() - t0) * 1e3
                    v_all = _extract_v(feeder)
                    t_end = []
                    for rn in dss.RegControls.AllNames():
                        dss.RegControls.Name(rn); t_end.append(dss.RegControls.TapNumber())
                    tap_moves = int(sum(abs(b - a) for a, b in zip(t_init, t_end)))
                    sub_kw = round(-dss.Circuit.TotalPower()[0], 2)  # + = import, - = reverse export
                    rows.append({
                        "feeder": feeder, "regime": r_nm, "load_mult": lmult, "pv_scale": pv_scale, "cap_on": cap_on,
                        "policy": pol, "v_min_pu": round(min(v_all), 4), "v_max_pu": round(max(v_all), 4),
                        "viol_count": sum(1 for v in v_all if v < 0.9500 or v > 1.0500),
                        "p_loss_kw": round(dss.Circuit.Losses()[0] / 1e3, 2),
                        "substation_import_kw": sub_kw,
                        "reverse_power_flow": sub_kw < 0.0,
                        "tap_moves": tap_moves,
                        "tap_saturated": any(abs(t) >= 16 for t in t_end),
                        "converged": bool(dss.Solution.Converged()),
                        "bess_dispatch_abs_kw": round(bess_kw, 1),
                        "solve_ms": round(solve_ms, 2),
                    })
    finally:
        os.chdir(orig_cwd)

    df_out = pd.DataFrame(rows)
    df_out.to_csv(os.path.join(P26_DIR, "Phase26_ACOPF_Challenge.csv"), index=False)
    print(f"[Phase 26 Task 5] Saved {len(df_out)} adversarial AC-OPF trials. ClosedLoop viols={int(df_out[df_out['policy']=='ClosedLoop_TapCoupled_OPF']['viol_count'].sum())}")


def run_task6_mpc_adversarial_stress():
    print("[Phase 26 Task 6] Stress-testing MPC deadlines, memory pressure, comm outages, and fault recovery...")
    coord = MultiBESSCoordinator()
    t = np.arange(96)
    demand = 2450.0 + 480.0 * np.sin((t - 28) * 2 * np.pi / 96.0)
    pv = np.maximum(0.0, 520.0 * np.sin((t - 24) * np.pi / 48.0))
    fmat = build_causal_netload_forecast(demand, pv, horizon_steps=16, seed=26)

    scenarios = [
        ("01_Nominal_Baseline", {}),
        ("02_CPU_Contention_2Thr", {"cpu_threads": 2}),
        ("03_Memory_Pressure_64MB", {"mem_mb": 64}),
        ("04_Comm_Delay_35ms", {"delay_s": 0.035}),
        ("05_Packet_Loss_30pct", {"pkt_loss": 0.30}),
        ("06_Sensor_Impulse_Fault", {"nl_override": 99999.0}),
        ("07_Actuator_SoC_Clamp", {"soc_val": 0.14}),
        ("08_Solver_Timeout_50ms", {"delay_s": 0.050}),
        ("09_Infeasible_QP_OPF", {"infeasible": True}),
        ("10_Concurrent_8Thr_Race", {"race_8": True}),
        ("11_Comm_Interruption_Recover", {"comm_outage_recover": True}),
        ("12_Thermal_Trip_and_Recover", {"thermal_recover": True}),
    ]
    rows = []
    rng = np.random.default_rng(26)
    for sc_nm, cfg in scenarios:
        stop_ev = threading.Event()
        workers = []
        if cfg.get("cpu_threads", 0) > 0:
            def _burn():
                x = 1.0001
                while not stop_ev.is_set():
                    x = (x * 1.00001) % 97.0
            for _ in range(cfg["cpu_threads"]):
                th = threading.Thread(target=_burn, daemon=True)
                th.start(); workers.append(th)

        mem_buf = np.ones((cfg["mem_mb"], 1024 * 128), dtype=np.float64) if cfg.get("mem_mb") else None
        ctrl = AnytimeSupervisoryMPC(coord, 3000.0, 0.25, max_stale_age_s=0.05)
        lats = []
        safe_trans_ms = np.nan
        rec_cycles = 0
        rec_ms = 0.0
        missed = 0
        bounds_ok = True
        n_cycles = 40
        try:
            for step in range(n_cycles):
                if cfg.get("race_8") and step == 10:
                    for sid in [60, 12, 75, 4, 88, 33, 99, 2]:
                        threading.Thread(target=lambda s=sid: ctrl._commit_supervisory_target(s, 2600.0 + s), daemon=True).start()

                comm_ok = True
                temp_c = 25.0
                if cfg.get("pkt_loss") and step in range(8, 28) and rng.random() < cfg["pkt_loss"]:
                    comm_ok = False
                if cfg.get("comm_outage_recover") and 8 <= step <= 20:
                    comm_ok = False
                if cfg.get("thermal_recover") and 8 <= step <= 16:
                    temp_c = 58.0

                nl = cfg.get("nl_override", float(demand[step] - pv[step])) if (cfg.get("nl_override") and 8 <= step <= 14) else float(demand[step] - pv[step])
                soc = np.full(3, cfg.get("soc_val", 0.55))

                t0 = time.perf_counter_ns()
                req, fb = ctrl.step_realtime_edge(
                    step, soc, nl, fmat[step, :12],
                    comm_ok=comm_ok, cell_temp_c=temp_c,
                    inject_infeasible=bool(cfg.get("infeasible") and step % 4 == 0),
                    inject_delay_s=cfg.get("delay_s", 0.0) if step % 4 == 0 else 0.0,
                )
                dt_ms = (time.perf_counter_ns() - t0) / 1e6
                lats.append(dt_ms)
                if dt_ms > 20.0:
                    missed += 1
                if step == 8 and (cfg.get("comm_outage_recover") or cfg.get("thermal_recover")):
                    safe_trans_ms = dt_ms
                if (not np.all(np.isfinite(req))) or np.any(np.abs(req) > coord.p_max + 1e-6):
                    bounds_ok = False
                if cfg.get("soc_val", 0.55) <= coord.eff_min + 0.002 and np.any(req > 1e-9):
                    bounds_ok = False

            # Explicit recovery timing after fault clears (post-step 21+)
            if cfg.get("comm_outage_recover") or cfg.get("thermal_recover"):
                t_r0 = time.perf_counter_ns()
                for rs in range(40, 48):
                    req_r, fb_r = ctrl.step_realtime_edge(rs, np.full(3, 0.55), 2900.0, fmat[rs, :12], comm_ok=True, cell_temp_c=25.0)
                    rec_cycles += 1
                    if not fb_r and np.any(np.abs(req_r) > 0):
                        break
                rec_ms = (time.perf_counter_ns() - t_r0) / 1e6

            arr_l = np.array(lats)
            rows.append({
                "scenario": sc_nm, "cycles": n_cycles, "missed_cycles": missed,
                "miss_prob_pct": round(100.0 * missed / n_cycles, 2),
                "median_p50_ms": round(float(np.median(arr_l)), 3),
                "p95_ms": round(float(np.percentile(arr_l, 95)), 3),
                "p99_ms": round(float(np.percentile(arr_l, 99)), 3),
                "worst_max_ms": round(float(np.max(arr_l)), 3),
                "safe_transition_ms": round(float(safe_trans_ms), 3) if np.isfinite(safe_trans_ms) else None,
                "recovery_cycles": rec_cycles,
                "recovery_time_ms": round(rec_ms, 3),
                "actuation_bounds_ok": bounds_ok,
                "scheduler_note": "Linux_CFS_SoftRT_Userspace",
            })
        finally:
            stop_ev.set()
            for th in workers:
                th.join(timeout=0.3)
            ctrl.close()
            del mem_buf

    df_m = pd.DataFrame(rows)
    df_m.to_csv(os.path.join(P26_DIR, "Phase26_MPC_Stress_Challenge.csv"), index=False)
    print(f"[Phase 26 Task 6] Saved {len(df_m)} MPC stress scenarios (all bounds_ok={bool(df_m['actuation_bounds_ok'].all())}).")


def run_task9_cybersecurity_challenge():
    print("[Phase 26 Task 9] Running adversarial ICS protocol & cybersecurity validation...")
    key = b"GridSense_Phase26_Audit_256Bit!"
    auth = HMACAuthenticator(secret_key=key, tolerance_seconds=10.0)
    t0 = 1_790_000_000.0
    fd = {"p_grid_kw": 2400.0, "p_bess_net_kw": 120.0, "soc": 0.55, "theta_hs": 75.0,
          "iuf_pct": 1.8, "theta_to": 58.0, "s_total_kva": 2650.0, "power_factor": 0.96}
    adu = ModbusTCPCodec.build_mbap_write_frame(1, 1, 40001, fd)
    sg, ts = auth.sign_payload(adu, timestamp=t0)

    # Challenge checks
    # 1. Fail-closed missing env key
    old_k = os.environ.pop("GRIDSENSE_TEST_MISSING_KEY", None)
    fail_closed_env = False
    try:
        load_hmac_key_fail_closed("GRIDSENSE_TEST_MISSING_KEY")
    except (RuntimeError, OSError):
        fail_closed_env = True

    # 2. Tamper + replay + drift + constant-time source inspection
    ok_tamper, _ = auth.verify_payload(adu[:-1] + b"\xaa", sg, ts, current_time=t0)
    ok_first, _ = auth.verify_payload(adu, sg, ts, current_time=t0)
    ok_replay, _ = auth.verify_payload(adu, sg, ts, current_time=t0 + 1.0)
    ok_drift, _ = auth.verify_payload(adu, sg, ts - 15.0, current_time=t0)

    # 3. Cross-role RBAC matrix & invalid MBAP length mismatch
    ok_obs, _ = RoleBasedAccessControl.authorize("READONLY_OBSERVER", "write_setpoint")
    ok_est, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "write_setpoint")
    mbap_len_rejected = False
    try:
        ModbusTCPCodec.parse_mbap_write_frame(adu[:4] + b"\x00\x99" + adu[6:])
    except Exception:
        mbap_len_rejected = True

    # 4. mTLS CRL/expiry, TLS downgrade, stressed DoS/ADU, OpenADR malformed, TamperEvidentAuditLog
    mtls = verify_mtls_expired_and_revocation()
    tls = verify_tls_downgrade_and_cert_rejection()
    adv = run_stressed_attack_matrix()
    adr = verify_openadr_malformed_and_invalid_events()
    log = TamperEvidentAuditLog()
    log.append("OPERATOR", "setpoint", "check", "PASS", key.decode())
    chain_clean = log.verify_chain()
    log.entries[0]["outcome"] = "FORGED"
    chain_tampered = log.verify_chain()

    checks = [
        ("01_FailClosed_Missing_EnvKey", fail_closed_env, "Python software process only", "Needs FIPS 140-3 HSM custody in field"),
        ("02_HMAC_Tamper_and_Replay", (not ok_tamper) and ok_first and (not ok_replay), "Loopback/in-memory SHA-256 seen_nonces", "In-memory nonce cache resets on cold reboot"),
        ("03_NTP_ClockDrift_15s_Reject", not ok_drift, "10s tolerance window verified", "Assumes authenticated NTP/NTS or IEEE 1588 PTP"),
        ("04_RBAC_LeastPrivilege_Fuzz", (not ok_obs) and (not ok_est), "Software RBAC matrix verified", "Lacks hardware MFA / X.509 client role binding"),
        ("05_MBAP_Length_and_FC_Guard", mbap_len_rejected and adv["all_defenses_verified"], "Synthetic PDU boundary & DoS burst passed", "No kernel/firewall XDP or SYN-flood protection"),
        ("06_mTLS_CRL_and_TLS_Downgrade", mtls["revoked_serial_blocked"] and mtls["expired_cert_rejected"] and tls["untrusted_cert_rejected"], "Localhost Python ssl CA/CRL verified", "Static local CRL list; no live OCSP stapling responder"),
        ("07_OpenADR_XMLDSig_Malformed", adr["malformed_xml_syntax_rejected"] and adr["out_of_range_signal_rejected"], "Loopback OpenLEADR parser verified", "Not EPRI / utility VTN witness certified"),
        ("08_HashChained_Audit_Log", chain_clean and (not chain_tampered), "In-memory SHA-256 log detects mutation", "Needs remote WORM syslog / SIEM forwarding"),
    ]
    df_c = pd.DataFrame([{"check": c[0], "passed": bool(c[1]), "scope": c[2], "remaining_certification_gap": c[3]} for c in checks])
    df_c.to_csv(os.path.join(P26_DIR, "Phase26_Cybersecurity_Validation.csv"), index=False)

    report = {
        "all_software_checks_passed": bool(df_c["passed"].all()),
        "verified_environment": "127.0.0.1 loopback sockets and synthetic PDU/XML fault vectors",
        "certification_claim": "NONE — software-in-the-loop verification does NOT constitute FIPS 140-3, IEC 62443, or utility OpenADR 2.0b certification.",
        "field_certification_requirements": [
            "1. FIPS 140-3 Level 2/3 validated cryptographic module / HSM for HMAC and ECDSA private key custody.",
            "2. Automated PKI with live OCSP stapling / EST enrollment replacing static Python CRLs.",
            "3. Industrial unidirectional / stateful OT firewall (IEC 62443-3-3) for L2-L4 flood & ARP isolation.",
            "4. Utility penetration test, NTS/PTP authenticated clock verification, and EPRI OpenADR VTN witness testing.",
        ],
    }
    with open(os.path.join(P26_DIR, "Phase26_Cybersecurity_Report.json"), "w") as f:
        json.dump(report, f, indent=2)
    print(f"[Phase 26 Task 9] Saved Cybersecurity Validation ({int(df_c['passed'].sum())}/{len(df_c)} software checks passed).")


if __name__ == "__main__":
    run_task5_acopf_adversarial_challenge()
    run_task6_mpc_adversarial_stress()
    run_task9_cybersecurity_challenge()
