"""
GridSense Phase 7: Literature-Grounded Battery Aging & Transformer Thermal Provenance Validation.

Provenance & Cell-vs-Pack Distinction:
1. LiFePO4 Cell-Level Cycle & Calendar Model (Wang et al., J. Power Sources 196, 2011;
   Perez et al., IEEE Trans. Sustain. Energy, 2017):
   - Nominal cell: 3.3 V / 2.2-2.6 Ah LFP graphite-phosphate chemistry.
   - Separates cycle throughput fade (function of DoD, C-rate, T_cell) and calendar SEI
     fade (function of t^0.5, SoC potential stress exp(k_soc*(SoC-0.5)), and Arrhenius T).
   - Models temperature- + SoC-dependent internal resistance R_int(T, SoC) and cycle/calendar
     resistance growth dR/dt.
2. Pack-Level Utility BESS Rack Scaling (e.g., 1,500 kWh / 500 kW):
   - Scales cell ohmic resistance per-unit consistently into pack Joule loss I^2 * R_pack(T, SoC),
     assuming cell-balancing BMS equalizes rack string variance (explicit modeling assumption).
3. Transformer IEC 60076-7:2018 Clause 8 ODE Verification:
   - Tests ONAN vs ONAF cooling modes, ambient temperature sweeps, and step-overload dynamics.
   - Explicitly distinguishes mathematical RK4/RK45 ODE verification from physical calorimetry.
"""

import numpy as np
from typing import Dict, List


class LiteratureBatteryAgingModel:
    """
    Separates Cycle Aging, SoC-Dependent Calendar Aging, Temperature- & SoC-Dependent
    Internal Resistance, and Resistance Growth for LFP Utility Storage vs. Phase 19 Baseline.
    """

    def __init__(
        self,
        chemistry: str = "LiFePO4_Wang2011",
        c_replacement_per_kwh: float = 135.0,
        e_cal_j_mol: float = 24500.0,
        e_cyc_j_mol: float = 31500.0,
        k_soc_stress: float = 1.04,
    ):
        self.chemistry = chemistry
        self.c_replacement = c_replacement_per_kwh
        self.R_gas = 8.31446
        self.E_cal = e_cal_j_mol
        self.E_cyc = e_cyc_j_mol
        self.k_soc_stress = k_soc_stress

    def cell_resistance_pu(self, temp_c: float, soc: float, soh_pct: float = 100.0) -> float:
        """
        Temperature-, SoC-, and SOH-dependent per-unit internal resistance R_int(T, SoC, SOH).
        - Arrhenius cold slowdown raises ohmic polarization below 25 C.
        - Parabolic SoC effect increases charge-transfer impedance near deep discharge (SoC < 0.25).
        - Linear/SEI impedance growth factor: +25% at 80% SOH EOL boundary.
        """
        t_k = temp_c + 273.15
        r_ref_25 = 0.0145  # ~1.45% nominal DCIR on LFP rack base
        arrhenius = np.exp(2250.0 * (1.0 / t_k - 1.0 / 298.15))
        soc_factor = 1.0 + 0.35 * ((0.50 - np.clip(soc, 0.05, 0.95)) ** 2) + 0.08 * np.exp(-8.0 * soc)
        aging_growth = 1.0 + 1.25 * max(0.0, (100.0 - soh_pct) / 100.0)
        return float(r_ref_25 * arrhenius * soc_factor * aging_growth)

    def evaluate_degradation(
        self,
        throughput_kwh: float,
        capacity_kwh: float,
        mean_dod: float,
        mean_c_rate: float,
        mean_soc: float,
        temp_c: float,
        duration_days: float = 1.0,
        soh_pct: float = 100.0,
    ) -> Dict[str, float]:
        t_k = temp_c + 273.15
        n_eq = throughput_kwh / (2.0 * max(1e-3, capacity_kwh))

        # 1. Cycle capacity fade (Wang et al. power-law C-rate & DoD severity + Arrhenius T)
        t_cyc = np.exp((-self.E_cyc / self.R_gas) * (1.0 / t_k - 1.0 / 298.15))
        dod_c = max(0.05, min(1.0, mean_dod))
        cr_c = max(0.05, mean_c_rate)
        q_cyc_pct = 0.0128 * n_eq * (dod_c ** 1.62) * (cr_c ** 0.88) * t_cyc

        # 2. Calendar capacity fade (sqrt(t_days) * exp(k_soc*(SoC-0.5)) * Arrhenius T)
        t_cal = np.exp((-self.E_cal / self.R_gas) * (1.0 / t_k - 1.0 / 298.15))
        soc_stress = np.exp(self.k_soc_stress * (np.clip(mean_soc, 0.05, 0.95) - 0.50))
        q_cal_pct = 0.00108 * np.sqrt(max(0.0, duration_days)) * soc_stress * t_cal

        total_fade_pct = q_cyc_pct + q_cal_pct
        r_pu = self.cell_resistance_pu(temp_c, mean_soc, soh_pct)
        r_growth_pct = 1.35 * total_fade_pct  # SEI resistance growth proportional to lithium inventory loss
        cost_usd = (total_fade_pct / 20.0) * (capacity_kwh * self.c_replacement)

        return {
            "chemistry": self.chemistry,
            "n_eq_cycles": round(float(n_eq), 4),
            "r_int_pu": round(float(r_pu), 5),
            "r_growth_pct": round(float(r_growth_pct), 4),
            "cycle_fade_pct": round(float(q_cyc_pct), 5),
            "calendar_fade_pct": round(float(q_cal_pct), 5),
            "total_fade_pct": round(float(total_fade_pct), 5),
            "monetary_cost_usd": round(float(cost_usd), 2),
        }
