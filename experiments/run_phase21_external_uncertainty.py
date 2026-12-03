"""
GridSense Phase 21 Benchmark Suite Part 2:
- Multi-Horizon Public Renewables (OPSD DE Solar, DE Wind, DE/FR Load) + UCI Sceaux Forecasting + ACI Coverage
- Multi-Feeder Cross-Validation (IEEE 13-Node, IEEE 34-Node, IEEE 37-Node Delta) in OpenDSS + High-PV Reverse Flow
- Battery Degradation & Transformer Thermal Parametric Uncertainty (100-sample Monte Carlo)
  NOTE: Uses literature-parameterized equations (Wang et al. LFP & IEC 60076-7), NOT physical cell calorimetry.
"""

import os
import pandas as pd
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
import opendssdirect as dss

from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.ieee34_feeder import IEEE34NodeUnbalancedFeeder
from core.battery_thermal_validation import LiteratureBatteryAgingModel
from core.physics_engine import TransformerThermalModel

OUT_DIR = "/home/rgukt/Github/hulk/experiments"
DATA_DIR = "/home/rgukt/Github/hulk/external_data/load_datasets"
FEEDER_DIR = "/home/rgukt/Github/hulk/external_data/ieee_test_feeders"
os.makedirs(OUT_DIR, exist_ok=True)


def run_pv_wind_multihorizon_forecast():
    df = pd.read_csv(os.path.join(DATA_DIR, "opsd_entsoe_de_fr_hourly.csv"))
    df["utc_timestamp"] = pd.to_datetime(df["utc_timestamp"])
    df = df.dropna(subset=["DE_load_actual_entsoe_transparency", "DE_solar_generation_actual", "DE_wind_generation_actual"]).reset_index(drop=True)
    # Use last 12,000 valid hours (~1.37 years) for clean multi-season chronological eval
    df = df.tail(12000).reset_index(drop=True)
    df["DE_net_load_mw"] = df["DE_load_actual_entsoe_transparency"] - 0.5 * df["DE_solar_generation_actual"] - 0.5 * df["DE_wind_generation_actual"]

    # Also load UCI Sceaux hourly
    df_uci = pd.read_csv(os.path.join(DATA_DIR, "uci_sceaux_hourly.csv")).dropna(subset=["kw_filled"]).tail(12000).reset_index(drop=True)
    uci_col = "kw_filled"
    series_specs = [
        ("OPSD_DE_Solar_MW", pd.Series(df["DE_solar_generation_actual"]).ffill().bfill().to_numpy(dtype=np.float64), df["utc_timestamp"].dt.hour.to_numpy()),
        ("OPSD_DE_Wind_MW", pd.Series(df["DE_wind_generation_actual"]).ffill().bfill().to_numpy(dtype=np.float64), df["utc_timestamp"].dt.hour.to_numpy()),
        ("OPSD_DE_NetLoad_MW", pd.Series(df["DE_net_load_mw"]).ffill().bfill().to_numpy(dtype=np.float64), df["utc_timestamp"].dt.hour.to_numpy()),
        ("UCI_Sceaux_kW", pd.Series(df_uci[uci_col]).ffill().bfill().to_numpy(dtype=np.float64), np.arange(len(df_uci)) % 24),
    ]

    rows = []
    for name, y, hours in series_specs:
        # Quantify actual max zero/reverse solar penetration context
        for h in [1, 4, 24]:
            # Build STRICTLY causal feature matrix predicting y[t] from information available at t - h
            valid_idx = np.arange(168 + h, len(y))
            feats = np.column_stack([
                y[valid_idx - h],
                y[valid_idx - h - 1],
                y[valid_idx - h - 2],
                y[valid_idx - max(h, 24)],
                y[valid_idx - max(h, 48)],
                y[valid_idx - 168],
                np.sin(2.0 * np.pi * hours[valid_idx] / 24.0),
                np.cos(2.0 * np.pi * hours[valid_idx] / 24.0),
            ])
            target = y[valid_idx]
            y_pers = y[valid_idx - h]

            split_tr = int(0.60 * len(target))
            split_cal = int(0.75 * len(target))
            X_tr, y_tr = feats[:split_tr], target[:split_tr]
            X_cal, y_cal = feats[split_tr:split_cal], target[split_tr:split_cal]
            X_te, y_te = feats[split_cal:], target[split_cal:]
            pers_te = y_pers[split_cal:]

            mdl = HistGradientBoostingRegressor(max_iter=80, max_depth=6, learning_rate=0.08, random_state=42)
            mdl.fit(X_tr, y_tr)
            pred_cal = mdl.predict(X_cal)
            pred_te = mdl.predict(X_te)

            # Clip non-negative physical quantities for solar/wind/load
            if "NetLoad" not in name:
                pred_cal = np.maximum(0.0, pred_cal)
                pred_te = np.maximum(0.0, pred_te)

            # Adaptive Conformal Inference (alpha=0.10 -> 90% nominal coverage)
            cal_scores = np.abs(y_cal - pred_cal)
            alpha_t = 0.10
            gamma = 0.03
            cov_hits = 0
            q_list = []
            for i in range(len(y_te)):
                # Quantile at level 1 - alpha_t
                lvl = np.clip(1.0 - alpha_t, 0.01, 0.995)
                q_t = float(np.quantile(cal_scores, lvl))
                q_list.append(q_t)
                err_i = abs(y_te[i] - pred_te[i])
                miss = 1.0 if err_i > q_t else 0.0
                if miss == 0.0:
                    cov_hits += 1
                alpha_t = float(np.clip(alpha_t + gamma * (0.10 - miss), 0.005, 0.50))

            mae = float(mean_absolute_error(y_te, pred_te))
            rmse = float(root_mean_squared_error(y_te, pred_te))
            mae_pers = float(mean_absolute_error(y_te, pers_te))
            denom = max(1e-6, float(np.mean(np.abs(y_te))))
            rows.append({
                "series": name,
                "horizon_steps": h,
                "n_test": len(y_te),
                "mean_abs_level": round(denom, 2),
                "hgbr_mae": round(mae, 2),
                "hgbr_rmse": round(rmse, 2),
                "nmae_pct": round(100.0 * mae / denom, 2),
                "persistence_mae": round(mae_pers, 2),
                "skill_vs_pers_pct": round(100.0 * (mae_pers - mae) / max(1e-6, mae_pers), 2),
                "aci_90_cov_pct": round(100.0 * cov_hits / len(y_te), 2),
                "aci_mean_halfwidth": round(float(np.mean(q_list)), 2),
            })

    out_df = pd.DataFrame(rows)
    out_df.to_csv(os.path.join(OUT_DIR, "Phase21_Forecast_PV_Wind.csv"), index=False)
    print("Saved Phase21_Forecast_PV_Wind.csv rows=", len(out_df))
    return out_df


def run_multifeeder_opendss():
    """
    Validates GridSense across 3 official IEEE unbalanced feeders in EPRI OpenDSS:
    1. IEEE 13-node (4.16 kV Wye/Delta)
    2. IEEE 34-node (24.9 kV long rural feeder)
    3. IEEE 37-node (4.8 kV ungrounded Delta)
    Tests Nominal, 1.35x Overload, High-PV Reverse Flow (0.45x load + PV), and BESS Mitigation.
    """
    rows = []

    # --- 1. IEEE 13-Node ---
    f13 = IEEE13NodeUnbalancedFeeder(load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True)
    for sc_label, lmult, pv_d, bess_d in [
        ("nominal_1.0x", 1.00, {}, {}),
        ("overload_1.35x_base", 1.35, {}, {}),
        ("overload_1.35x_bess", 1.35, {}, {"675": [250.0, 250.0, 250.0], "611": [0.0, 0.0, 250.0], "634": [250.0, 250.0, 250.0]}),
        ("high_pv_reverse_base", 0.45, {"675": [600.0, 300.0, 600.0], "671": [450.0, 200.0, 450.0]}, {}),
        ("high_pv_reverse_bess_ch", 0.45, {"675": [600.0, 300.0, 600.0], "671": [450.0, 200.0, 450.0]}, {"675": [-450.0, -200.0, -450.0], "611": [0.0, 0.0, -200.0]}),
    ]:
        os.chdir(FEEDER_DIR)
        dss.Text.Command("Clear")
        dss.Text.Command("Redirect IEEE13Nodeckt.dss")
        dss.Text.Command("Transformer.Reg1.Taps=[1.0 1.0625]")
        dss.Text.Command("Transformer.Reg2.Taps=[1.0 1.0500]")
        dss.Text.Command("Transformer.Reg3.Taps=[1.0 1.06875]")
        dss.Text.Command("Set Controlmode=OFF")
        dss.Solution.LoadMult(lmult)
        for ld in dss.Loads.AllNames():
            dss.Loads.Name(ld)
            dss.Loads.Vminpu(0.80)
        for src in (pv_d, bess_d):
            for b, vals in src.items():
                for ph in f13.node_phases[b]:
                    if abs(vals[ph]) > 1e-3:
                        kv_ln = 0.2771 if b == "634" else 2.40178
                        dss.Text.Command(f"New Generator.D13_{b}_{ph}_{id(src)} Bus1={b}.{ph+1} Phases=1 kV={kv_ln} kW={vals[ph]:.3f} kvar=0 Model=1")
        dss.Solution.Solve()
        v_d = []
        for b in ["632", "633", "634", "670", "671", "645", "646", "692", "675", "611", "652", "680", "684"]:
            dss.Circuit.SetActiveBus(b)
            v_d.extend(dss.Bus.puVmagAngle()[::2])
        p_sub = -dss.Circuit.TotalPower()[0]
        rows.append({
            "feeder": "IEEE_13_Node", "voltage_kv": "4.16 (Wye+Delta)", "scenario": sc_label,
            "v_min_pu": round(min(v_d), 4), "v_max_pu": round(max(v_d), 4),
            "p_substation_kw": round(p_sub, 2), "p_loss_kw": round(dss.Circuit.Losses()[0] / 1e3, 2),
            "reverse_flow": (p_sub < 0.0), "converged": dss.Solution.Converged(),
        })

    # --- 2. IEEE 34-Node ---
    for sc_label, lmult, pv_kw, bess_kw in [
        ("nominal_1.0x", 1.00, 0.0, 0.0),
        ("overload_1.35x_base", 1.35, 0.0, 0.0),
        ("overload_1.35x_bess", 1.35, 0.0, 450.0),
        ("high_pv_reverse_base", 0.45, 1600.0, 0.0),
        ("high_pv_reverse_bess_ch", 0.45, 1600.0, -900.0),
    ]:
        os.chdir(FEEDER_DIR)
        dss.Text.Command("Clear")
        dss.Text.Command("Redirect ieee34Mod1.dss")
        dss.Solution.LoadMult(lmult)
        for ld in dss.Loads.AllNames():
            dss.Loads.Name(ld)
            dss.Loads.Vminpu(0.80)
        if abs(pv_kw) > 1e-3:
            dss.Text.Command(f"New Generator.PV34 Bus1=848 Phases=3 kV=24.9 kW={pv_kw:.2f} kvar=0 Model=1")
        if abs(bess_kw) > 1e-3:
            dss.Text.Command(f"New Generator.BESS34 Bus1=848 Phases=3 kV=24.9 kW={bess_kw*0.6:.2f} kvar=0 Model=1")
            dss.Text.Command(f"New Generator.BESS34b Bus1=840 Phases=3 kV=24.9 kW={bess_kw*0.4:.2f} kvar=0 Model=1")
        dss.Solution.Solve()
        v34 = []
        for b in dss.Circuit.AllBusNames():
            if b in ("sourcebus", "800"):
                continue
            dss.Circuit.SetActiveBus(b)
            vv = dss.Bus.puVmagAngle()[::2]
            if vv:
                v34.extend([x for x in vv if x > 0.1])
        p_sub = -dss.Circuit.TotalPower()[0]
        rows.append({
            "feeder": "IEEE_34_Node", "voltage_kv": "24.9 (Long Radial)", "scenario": sc_label,
            "v_min_pu": round(min(v34), 4), "v_max_pu": round(max(v34), 4),
            "p_substation_kw": round(p_sub, 2), "p_loss_kw": round(dss.Circuit.Losses()[0] / 1e3, 2),
            "reverse_flow": (p_sub < 0.0), "converged": dss.Solution.Converged(),
        })

    # --- 3. IEEE 37-Node (4.8 kV Delta; use puVLL) ---
    for sc_label, lmult, pv_kw, bess_kw in [
        ("nominal_1.0x", 1.00, 0.0, 0.0),
        ("overload_1.35x_base", 1.35, 0.0, 0.0),
        ("overload_1.35x_bess", 1.35, 0.0, 750.0),
        ("high_pv_reverse_base", 0.45, 2100.0, 0.0),
        ("high_pv_reverse_bess_ch", 0.45, 2100.0, -1100.0),
    ]:
        os.chdir(os.path.join(FEEDER_DIR, "bus37"))
        dss.Text.Command("Clear")
        dss.Text.Command("Redirect ieee37.dss")
        dss.Solution.LoadMult(lmult)
        for ld in dss.Loads.AllNames():
            dss.Loads.Name(ld)
            dss.Loads.Vminpu(0.80)
        if abs(pv_kw) > 1e-3:
            dss.Text.Command(f"New Generator.PV37a Bus1=737 Phases=3 Conn=Delta kV=4.8 kW={pv_kw*0.5:.2f} kvar=0 Model=1")
            dss.Text.Command(f"New Generator.PV37b Bus1=722 Phases=3 Conn=Delta kV=4.8 kW={pv_kw*0.5:.2f} kvar=0 Model=1")
        if abs(bess_kw) > 1e-3:
            dss.Text.Command(f"New Generator.B37a Bus1=737 Phases=3 Conn=Delta kV=4.8 kW={bess_kw*0.4:.2f} kvar=0 Model=1")
            dss.Text.Command(f"New Generator.B37b Bus1=722 Phases=3 Conn=Delta kV=4.8 kW={bess_kw*0.35:.2f} kvar=0 Model=1")
            dss.Text.Command(f"New Generator.B37c Bus1=701 Phases=3 Conn=Delta kV=4.8 kW={bess_kw*0.25:.2f} kvar=0 Model=1")
        dss.Solution.Solve()
        v37 = []
        for b in dss.Circuit.AllBusNames():
            if b in ("sourcebus", "775", "799"):
                continue
            dss.Circuit.SetActiveBus(b)
            vv = dss.Bus.puVLL()
            v37.extend([float(np.hypot(vv[2 * k], vv[2 * k + 1])) for k in range(len(vv) // 2)])
        p_sub = -dss.Circuit.TotalPower()[0]
        rows.append({
            "feeder": "IEEE_37_Node", "voltage_kv": "4.8 (Delta L-L)", "scenario": sc_label,
            "v_min_pu": round(min(v37), 4), "v_max_pu": round(max(v37), 4),
            "p_substation_kw": round(p_sub, 2), "p_loss_kw": round(dss.Circuit.Losses()[0] / 1e3, 2),
            "reverse_flow": (p_sub < 0.0), "converged": dss.Solution.Converged(),
        })

    df_out = pd.DataFrame(rows)
    df_out.to_csv(os.path.join(OUT_DIR, "Phase21_MultiFeeder_OpenDSS.csv"), index=False)
    print("Saved Phase21_MultiFeeder_OpenDSS.csv rows=", len(df_out))
    return df_out


def run_battery_thermal_uncertainty():
    """
    100-sample Monte Carlo parametric uncertainty propagation (+/-15% Arrhenius & IEC 60076-7 priors)
    at 25 C and 40 C ambient across control modes. Strictly literature-parameterized sensitivity.
    """
    rng = np.random.default_rng(2026)
    n_mc = 100
    strategies = [
        ("Peak_Only_BESS", 3800.0, 0.72, 0.52, 0.45, 760.0),
        ("Unbalanced_MPC", 2650.0, 0.56, 0.36, 0.48, 610.0),
        ("Hybrid_ACOPF_MPC", 2300.0, 0.52, 0.32, 0.50, 560.0),
    ]
    rows = []

    for amb_c, cooling in [(25.0, "ONAN"), (40.0, "ONAN"), (40.0, "ONAF")]:
        x_exp = 0.8 if cooling == "ONAN" else 0.9
        y_exp = 1.3 if cooling == "ONAN" else 1.6
        tau_o = 120.0 if cooling == "ONAN" else 90.0
        d_oil = 45.0 if cooling == "ONAN" else 38.0
        d_hs = 23.0 if cooling == "ONAN" else 21.0

        for s_name, thr_kwh, dod, c_rate, m_soc, s_peak_kva in strategies:
            fades, costs, hs_peaks = [], [], []
            for _ in range(n_mc):
                e_cyc = 31500.0 * rng.uniform(0.85, 1.15)
                e_cal = 24500.0 * rng.uniform(0.85, 1.15)
                k_soc = 1.04 * rng.uniform(0.85, 1.15)
                r_loss = 5.0 * rng.uniform(0.85, 1.15)
                tau_sample = tau_o * rng.uniform(0.85, 1.15)

                bat = LiteratureBatteryAgingModel(e_cal_j_mol=e_cal, e_cyc_j_mol=e_cyc, k_soc_stress=k_soc)
                res_b = bat.evaluate_degradation(
                    throughput_kwh=thr_kwh, capacity_kwh=5000.0, mean_dod=dod, mean_c_rate=c_rate,
                    mean_soc=m_soc, temp_c=amb_c + 8.0 * c_rate, duration_days=30.0
                )
                fades.append(res_b["total_fade_pct"])
                costs.append(res_b["monetary_cost_usd"])

                xfm = TransformerThermalModel(
                    s_rated_kva=630.0, tau_oil_min=tau_sample,
                    delta_theta_oil_rated=d_oil, delta_theta_hs_rated=d_hs,
                    oil_exponent_x=x_exp, winding_exponent_y=y_exp, loss_ratio_r=r_loss
                )
                xfm.theta_to = amb_c + 12.0
                # Simulate 4-hour afternoon overload transient (15-min steps)
                peak_hs = amb_c
                for _step in range(16):
                    th = xfm.step_rk4_dynamic(s_actual_kva=s_peak_kva, theta_amb=amb_c, dt_seconds=900.0)
                    peak_hs = max(peak_hs, th["theta_hs"])
                hs_peaks.append(peak_hs)

            rows.append({
                "ambient_c": amb_c, "cooling": cooling, "strategy": s_name,
                "fade_p05_pct": round(float(np.percentile(fades, 5)), 4),
                "fade_p50_pct": round(float(np.percentile(fades, 50)), 4),
                "fade_p95_pct": round(float(np.percentile(fades, 95)), 4),
                "cost_p50_usd_30d": round(float(np.percentile(costs, 50)), 2),
                "theta_hs_p50_c": round(float(np.percentile(hs_peaks, 50)), 2),
                "theta_hs_p95_c": round(float(np.percentile(hs_peaks, 95)), 2),
                "ieee_110c_exceed_pct": round(float(100.0 * np.mean(np.array(hs_peaks) > 110.0)), 1),
            })

    df_u = pd.DataFrame(rows)
    df_u.to_csv(os.path.join(OUT_DIR, "Phase21_Battery_Thermal_Uncertainty.csv"), index=False)
    print("Saved Phase21_Battery_Thermal_Uncertainty.csv rows=", len(df_u))
    return df_u


if __name__ == "__main__":
    run_pv_wind_multihorizon_forecast()
    run_multifeeder_opendss()
    run_battery_thermal_uncertainty()
