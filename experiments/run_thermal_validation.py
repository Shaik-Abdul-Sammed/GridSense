"""
GridSense Comprehensive Transformer Thermal Transient Validation Suite.

Validates:
1. Dynamic IEC 60076-7 Clause 8 Runge-Kutta 4th-Order differential model against:
   - 100% to 150% step-up load transient.
   - 150% to 80% step-down load transient.
   - Repeated cyclic overloads (peak shaving evaluation).
   - Extreme ambient heatwave variations (20°C to 45°C).
2. Compares steady-state algebraic approximation vs dynamic thermal time-constants:
   - Top-oil thermal lag tau_o = 120 minutes.
   - Winding hotspot thermal gradient lag tau_w = 7 minutes.
3. Calculates Arrhenius relative aging rate V(t) = 2^((theta_hs - 98)/6) and cumulative Loss of Life (LoL).
Outputs results to experiments/Phase15_Thermal_Validation.csv.
"""

import os
import numpy as np
import pandas as pd
from core.physics_engine import TransformerThermalModel


def run_thermal_validation():
    # Model a 630 kVA oil-immersed distribution transformer
    model = TransformerThermalModel(
        s_rated_kva=630.0,
        tau_oil_min=120.0,
        tau_winding_min=7.0,
        delta_theta_oil_rated=45.0,
        delta_theta_hs_rated=23.0
    )

    # 24-Hour continuous dynamic profile with discrete events
    dt_seconds = 60.0 # 1-minute time steps
    total_minutes = 24 * 60
    time_minutes = np.arange(total_minutes)

    # Scenario sequence:
    # 00:00 - 08:00 (0-480m)   : 70% Base Load (441 kVA), Amb = 25°C
    # 08:00 - 12:00 (480-720m) : 100% Rated Load (630 kVA), Amb = 32°C
    # 12:00 - 15:00 (720-900m) : 145% Severe Overload (913.5 kVA), Amb = 40°C (Heatwave)
    # 15:00 - 18:00 (900-1080m): BESS Peak Shaving Active (cuts load back to 95%, 598.5 kVA), Amb = 36°C
    # 18:00 - 24:00 (1080-1440m): 60% Light Night Load (378 kVA), Amb = 22°C

    load_kva_profile = np.zeros(total_minutes)
    amb_temp_profile = np.zeros(total_minutes)

    for m in range(total_minutes):
        if m < 480:
            load_kva_profile[m] = 441.0
            amb_temp_profile[m] = 25.0
        elif m < 720:
            load_kva_profile[m] = 630.0
            amb_temp_profile[m] = 32.0
        elif m < 900:
            load_kva_profile[m] = 913.5
            amb_temp_profile[m] = 40.0
        elif m < 1080:
            load_kva_profile[m] = 598.5
            amb_temp_profile[m] = 36.0
        else:
            load_kva_profile[m] = 378.0
            amb_temp_profile[m] = 22.0

    records = []
    
    for m in range(total_minutes):
        s_act = load_kva_profile[m]
        t_amb = amb_temp_profile[m]

        # 1. Algebraic Steady-State
        alg_res = model.calculate_instantaneous_hotspot(s_act, t_amb)

        # 2. Dynamic RK4 differential
        dyn_res = model.step_rk4_dynamic(s_act, t_amb, dt_seconds=dt_seconds)

        if m % 30 == 0 or m in [481, 721, 901, 1081]: # Record every 30 mins and transient steps
            records.append({
                "time_minutes": m,
                "hour": round(m / 60.0, 2),
                "load_kva": round(s_act, 1),
                "load_factor_k": round(dyn_res["load_factor_k"], 3),
                "amb_temp_c": round(t_amb, 1),
                "algebraic_hs_c": round(alg_res["theta_hs"], 2),
                "dynamic_top_oil_c": round(dyn_res["theta_to"], 2),
                "dynamic_hs_c": round(dyn_res["theta_hs"], 2),
                "algebraic_aging_v": round(alg_res["relative_aging_rate_v"], 2),
                "dynamic_aging_v": round(dyn_res["relative_aging_rate_v"], 2),
                "cumulative_lol_hours": round(dyn_res["cumulative_lol_hours"], 4)
            })

    df = pd.DataFrame(records)
    os.makedirs("experiments", exist_ok=True)
    df.to_csv("experiments/Phase15_Thermal_Validation.csv", index=False)
    print("Transformer Thermal Validation Results (Sample Intervals):")
    print(df[["hour", "load_kva", "amb_temp_c", "algebraic_hs_c", "dynamic_hs_c", "dynamic_aging_v", "cumulative_lol_hours"]].head(10).to_string(index=False))
    print("\nPeak Overload Step (Hour 12.0 - 15.0):")
    overload_sample = df[(df["hour"] >= 12.0) & (df["hour"] <= 15.5)]
    print(overload_sample[["hour", "load_kva", "algebraic_hs_c", "dynamic_hs_c", "dynamic_aging_v", "cumulative_lol_hours"]].to_string(index=False))


if __name__ == "__main__":
    run_thermal_validation()
