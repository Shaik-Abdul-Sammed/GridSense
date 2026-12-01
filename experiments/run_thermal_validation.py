"""
GridSense Comprehensive Transformer Thermal Transient & RK45 Reference Validation.

Validates:
1. Dynamic IEC 60076-7 Clause 8 RK4 solver (dt=60s) against high-precision
   SciPy adaptive solve_ivp (RK45, rtol=1e-10, atol=1e-12) to verify numerical convergence.
2. Ambient temperature sensitivity (20°C, 30°C, 40°C) and overload factor sensitivity (K=1.0, 1.2, 1.4).
3. Arrhenius Kraft-paper (98°C reference) aging rate V(t) and cumulative Loss of Life.
"""

import os
import numpy as np
import pandas as pd
from scipy.integrate import solve_ivp
from core.physics_engine import TransformerThermalModel


def run_thermal_validation():
    model = TransformerThermalModel(
        s_rated_kva=630.0,
        tau_oil_min=120.0,
        tau_winding_min=7.0,
        delta_theta_oil_rated=45.0,
        delta_theta_hs_rated=23.0,
    )

    dt_seconds = 60.0
    total_minutes = 24 * 60
    load_kva = np.zeros(total_minutes)
    amb_c = np.zeros(total_minutes)

    for m in range(total_minutes):
        if m < 480:
            load_kva[m], amb_c[m] = 441.0, 25.0
        elif m < 720:
            load_kva[m], amb_c[m] = 630.0, 32.0
        elif m < 900:
            load_kva[m], amb_c[m] = 913.5, 40.0
        elif m < 1080:
            load_kva[m], amb_c[m] = 598.5, 36.0
        else:
            load_kva[m], amb_c[m] = 378.0, 22.0

    # Independent SciPy RK45 reference solver over the exact same piecewise-constant load profile
    def ode_rhs(t_sec, y):
        m_idx = min(total_minutes - 1, int(t_sec // 60.0))
        k = load_kva[m_idx] / 630.0
        t_a = amb_c[m_idx]
        d_to_ult = 45.0 * (((1.0 + 5.0 * k**2) / 6.0) ** 0.8)
        d_hs_ult = 23.0 * (k ** 1.3)
        return [((t_a + d_to_ult) - y[0]) / (120.0 * 60.0), (d_hs_ult - y[1]) / (7.0 * 60.0)]

    # Integrate segment by segment across breakpoints so RK45 hits exact switches
    y_ref = [30.0, 0.0]
    ref_hs = []
    breakpoints = [0, 480, 720, 900, 1080, 1440]
    t_eval_all = []
    for b_idx in range(len(breakpoints) - 1):
        m0, m1 = breakpoints[b_idx], breakpoints[b_idx + 1]
        t_eval_seg = np.arange(m0 + 1, m1 + 1) * 60.0
        sol = solve_ivp(ode_rhs, (m0 * 60.0, m1 * 60.0), y_ref, t_eval=t_eval_seg, method="RK45", rtol=1e-10, atol=1e-12)
        y_ref = [sol.y[0, -1], sol.y[1, -1]]
        ref_hs.extend((sol.y[0] + sol.y[1]).tolist())

    records = []
    max_rk4_err = 0.0
    for m in range(total_minutes):
        alg_res = model.calculate_instantaneous_hotspot(load_kva[m], amb_c[m])
        dyn_res = model.step_rk4_dynamic(load_kva[m], amb_c[m], dt_seconds=dt_seconds)
        err = abs(dyn_res["theta_hs"] - ref_hs[m])
        max_rk4_err = max(max_rk4_err, err)

        if m % 30 == 0 or m in [481, 721, 901, 1081]:
            records.append({
                "time_minutes": m,
                "hour": round(m / 60.0, 2),
                "load_kva": round(load_kva[m], 1),
                "amb_temp_c": round(amb_c[m], 1),
                "algebraic_hs_c": round(alg_res["theta_hs"], 2),
                "dynamic_hs_c": round(dyn_res["theta_hs"], 2),
                "rk45_ref_hs_c": round(ref_hs[m], 2),
                "dynamic_aging_v": round(dyn_res["relative_aging_rate_v"], 2),
                "cumulative_lol_hours": round(dyn_res["cumulative_lol_hours"], 4),
            })

    # Sensitivity matrix across T_amb and K (3-hour step duration)
    sens_rows = []
    for t_a in [20.0, 30.0, 40.0]:
        for k_fac in [1.0, 1.2, 1.4]:
            tm = TransformerThermalModel(s_rated_kva=630.0)
            tm.theta_to, tm.delta_theta_h = t_a + 15.0, 8.0
            for _ in range(180):
                out = tm.step_rk4_dynamic(630.0 * k_fac, t_a, 60.0)
            sens_rows.append({
                "ambient_c": t_a, "load_factor_k": k_fac,
                "final_hs_3h_c": round(out["theta_hs"], 2),
                "aging_rate_3h": round(out["relative_aging_rate_v"], 2),
                "lol_3h_hours": round(out["cumulative_lol_hours"], 2),
            })

    os.makedirs("experiments", exist_ok=True)
    pd.DataFrame(records).to_csv("experiments/Phase15_Thermal_Validation.csv", index=False)
    pd.DataFrame(sens_rows).to_csv("experiments/Phase17_Thermal_Sensitivity.csv", index=False)

    print(f"Max RK4 vs SciPy RK45 (rtol=1e-10) Discrepancy across 1,440 steps: {max_rk4_err:.4e} degC")
    print("\nTransformer Sensitivity Analysis (3-hour sustained load):")
    print(pd.DataFrame(sens_rows).to_string(index=False))


if __name__ == "__main__":
    run_thermal_validation()
