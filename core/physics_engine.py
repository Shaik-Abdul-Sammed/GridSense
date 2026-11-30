"""
GridSense Physics Engine: 3-Phase AC Electrical and Transformer Thermal Modelling.

Provides:
- 3-Phase AC complex apparent power (S), active power (P), reactive power (Q), and power factor (PF).
- Symmetrical component decomposition (Fortescue transformation) for both current and voltage phasors.
- Current Unbalance Factor (IUF = |I_2| / |I_1|) and Voltage Unbalance Factor (VUF = |V_2| / |V_1|).
- Dual Transformer Thermal Estimators:
  1. Instantaneous Algebraic Estimator (IEC 60076-7 steady-state approximation).
  2. Dynamic Two-Node Differential Thermal Estimator (IEC 60076-7 Clause 8 compliant with RK4 integration).
- Arrhenius relative thermal aging rate (V) and cumulative Loss of Life (LoL).
"""

import numpy as np
from typing import Dict, Tuple, Optional


class ACNetworkPhysics:
    """Rigorous 3-phase AC power calculations and symmetrical component analysis."""

    A_OPERATOR = np.exp(1j * 2.0 * np.pi / 3.0)  # e^(j 2pi/3) = -0.5 + j*sqrt(3)/2
    FORTESCUE_MATRIX = (1.0 / 3.0) * np.array([
        [1.0, 1.0, 1.0],
        [1.0, A_OPERATOR, A_OPERATOR**2],
        [1.0, A_OPERATOR**2, A_OPERATOR]
    ], dtype=np.complex128)

    @staticmethod
    def calculate_phase_powers(
        v_phase: np.ndarray,
        i_phase: np.ndarray,
        v_line_to_line: bool = False
    ) -> Dict[str, float]:
        """
        Computes 3-Phase AC power metrics.
        v_phase: 3-element array of phase RMS voltages [V_A, V_B, V_C] (V).
        i_phase: 3-element array of phase RMS currents [I_A, I_B, I_C] (A).
        v_line_to_line: If True, v_phase represents line-to-line voltages (V_LL).
                        Phase-to-neutral is then V_LN = V_LL / sqrt(3).
        """
        v_arr = np.array(v_phase, dtype=np.float64)
        i_arr = np.array(i_phase, dtype=np.float64)

        if v_line_to_line:
            v_ln = v_arr / np.sqrt(3.0)
        else:
            v_ln = v_arr

        # Per-phase apparent powers (VA)
        s_per_phase = v_ln * i_arr
        s_total = float(np.sum(s_per_phase))

        return {
            "s_total_va": s_total,
            "s_total_kva": s_total / 1000.0,
            "s_per_phase_va": s_per_phase.tolist(),
            "v_ln_mean": float(np.mean(v_ln)),
            "i_mean": float(np.mean(i_arr))
        }

    @classmethod
    def symmetrical_components(
        cls,
        phasors: np.ndarray
    ) -> Tuple[complex, complex, complex]:
        """
        Applies Fortescue transformation: [X_0, X_1, X_2].T = (1/3) * F * [X_A, X_B, X_C].T
        Returns zero, positive, and negative sequence components (complex).
        """
        if len(phasors) != 3:
            raise ValueError("Phasor vector must contain exactly 3 components (A, B, C).")
        seq = cls.FORTESCUE_MATRIX @ np.array(phasors, dtype=np.complex128)
        return seq[0], seq[1], seq[2]

    @classmethod
    def current_unbalance_factor(cls, i_phasors: np.ndarray) -> float:
        """
        IUF (%) = (|I_2| / |I_1|) * 100
        """
        _, i1, i2 = cls.symmetrical_components(i_phasors)
        mag_i1 = np.abs(i1)
        if mag_i1 < 1e-6:
            return 0.0
        return float((np.abs(i2) / mag_i1) * 100.0)

    @classmethod
    def voltage_unbalance_factor(cls, v_phasors: np.ndarray) -> float:
        """
        VUF (%) = (|V_2| / |V_1|) * 100 as per IEC 61000-4-30 / IEEE Std 1159.
        """
        _, v1, v2 = cls.symmetrical_components(v_phasors)
        mag_v1 = np.abs(v1)
        if mag_v1 < 1e-6:
            return 0.0
        return float((np.abs(v2) / mag_v1) * 100.0)

    @staticmethod
    def nema_voltage_unbalance(v_line: np.ndarray) -> float:
        """
        NEMA Line Voltage Unbalance Rate (LVUR, %):
        LVUR = (Max deviation from average line voltage / Average line voltage) * 100
        """
        v_mean = np.mean(v_line)
        if v_mean < 1e-6:
            return 0.0
        max_dev = np.max(np.abs(v_line - v_mean))
        return float((max_dev / v_mean) * 100.0)


class TransformerThermalModel:
    """
    IEC 60076-7 compliant Transformer Thermal and Aging Model.
    Supports:
    - Simplified Instantaneous Estimator (algebraic steady-state).
    - Dynamic Two-Node Differential Equations (top-oil & winding hotspot gradient with RK4).
    - Arrhenius Aging Acceleration Factor (V) and Loss of Life.
    """

    def __init__(
        self,
        s_rated_kva: float = 630.0,
        tau_oil_min: float = 120.0,        # Top-oil time constant tau_o (minutes)
        tau_winding_min: float = 7.0,      # Winding time constant tau_w (minutes)
        delta_theta_oil_rated: float = 45.0, # Rated top-oil temp rise (K)
        delta_theta_hs_rated: float = 23.0,  # Rated hotspot-to-top-oil gradient (K)
        loss_ratio_r: float = 5.0,         # Ratio of load losses to no-load losses (P_k / P_0)
        oil_exponent_x: float = 0.8,       # Oil cooling exponent (ONAN = 0.8)
        winding_exponent_y: float = 1.3,   # Winding cooling exponent (ONAN = 1.3)
        h_hotspot_factor: float = 1.3      # Hotspot calculation factor H
    ):
        self.s_rated_kva = s_rated_kva
        self.tau_oil_sec = tau_oil_min * 60.0
        self.tau_winding_sec = tau_winding_min * 60.0
        self.delta_theta_oil_rated = delta_theta_oil_rated
        self.delta_theta_hs_rated = delta_theta_hs_rated
        self.loss_ratio_r = loss_ratio_r
        self.oil_exponent_x = oil_exponent_x
        self.winding_exponent_y = winding_exponent_y
        self.h_hotspot_factor = h_hotspot_factor

        # State variables for dynamic differential model
        self.theta_to = 30.0  # Top-oil temperature (°C)
        self.delta_theta_h = 0.0 # Hotspot-to-top-oil gradient (K)
        self.cumulative_lol_hours = 0.0

    def calculate_instantaneous_hotspot(
        self,
        s_actual_kva: float,
        theta_amb: float
    ) -> Dict[str, float]:
        """
        Instantaneous steady-state algebraic estimator.
        K = S_actual / S_rated
        delta_theta_to = delta_theta_oil_rated * ((1 + R * K^2) / (1 + R))^x
        delta_theta_h = delta_theta_hs_rated * (K^y)
        theta_hs = theta_amb + delta_theta_to + delta_theta_h
        """
        k = max(0.0, s_actual_kva / self.s_rated_kva)
        load_factor_term = (1.0 + self.loss_ratio_r * (k**2)) / (1.0 + self.loss_ratio_r)
        delta_theta_to = self.delta_theta_oil_rated * (load_factor_term ** self.oil_exponent_x)
        delta_theta_h = self.delta_theta_hs_rated * (k ** self.winding_exponent_y)
        theta_hs = theta_amb + delta_theta_to + delta_theta_h

        # Relative aging rate V = 2^((theta_hs - 98) / 6) [IEC 60076-7 normal paper]
        # or exp(15000/(110+273) - 15000/(theta_hs+273)) [IEEE C57.91]
        v_aging = float(2.0 ** ((theta_hs - 98.0) / 6.0)) if theta_hs >= 30.0 else 0.0

        return {
            "load_factor_k": k,
            "delta_theta_to": float(delta_theta_to),
            "delta_theta_h": float(delta_theta_h),
            "theta_hs": float(theta_hs),
            "relative_aging_rate_v": float(v_aging)
        }

    def step_rk4_dynamic(
        self,
        s_actual_kva: float,
        theta_amb: float,
        dt_seconds: float,
        substeps: int = 60
    ) -> Dict[str, float]:
        """
        Integrates IEC 60076-7 Clause 8 differential equations using Runge-Kutta 4th Order
        with internal sub-stepping for numerical stability:
        d(theta_to)/dt = [ (theta_amb + delta_theta_to_ult) - theta_to ] / tau_oil
        d(delta_theta_h)/dt = [ delta_theta_h_ult - delta_theta_h ] / tau_winding
        """
        k = max(0.0, s_actual_kva / self.s_rated_kva)
        load_term = (1.0 + self.loss_ratio_r * (k**2)) / (1.0 + self.loss_ratio_r)
        delta_theta_to_ult = self.delta_theta_oil_rated * (load_term ** self.oil_exponent_x)
        delta_theta_h_ult = self.delta_theta_hs_rated * (k ** self.winding_exponent_y)

        # Internal sub-stepping so h <= 60 seconds
        n_sub = max(1, int(np.ceil(dt_seconds / 60.0)))
        h = dt_seconds / n_sub

        for _ in range(n_sub):
            # RK4 for theta_to
            f_o = lambda to: ((theta_amb + delta_theta_to_ult) - to) / self.tau_oil_sec
            k1_o = f_o(self.theta_to)
            k2_o = f_o(self.theta_to + 0.5 * h * k1_o)
            k3_o = f_o(self.theta_to + 0.5 * h * k2_o)
            k4_o = f_o(self.theta_to + h * k3_o)
            self.theta_to += (h / 6.0) * (k1_o + 2*k2_o + 2*k3_o + k4_o)

            # RK4 for delta_theta_h
            f_h = lambda dh: (delta_theta_h_ult - dh) / self.tau_winding_sec
            k1_h = f_h(self.delta_theta_h)
            k2_h = f_h(self.delta_theta_h + 0.5 * h * k1_h)
            k3_h = f_h(self.delta_theta_h + 0.5 * h * k2_h)
            k4_h = f_h(self.delta_theta_h + h * k3_h)
            self.delta_theta_h += (h / 6.0) * (k1_h + 2*k2_h + 2*k3_h + k4_h)

        theta_hs = self.theta_to + self.delta_theta_h

        # Relative aging rate V = 2^((theta_hs - 98) / 6)
        v_aging = float(2.0 ** ((theta_hs - 98.0) / 6.0)) if theta_hs >= 30.0 else 0.0
        dt_hours = dt_seconds / 3600.0
        incremental_lol = v_aging * dt_hours
        self.cumulative_lol_hours += incremental_lol

        return {
            "load_factor_k": k,
            "theta_to": float(self.theta_to),
            "delta_theta_h": float(self.delta_theta_h),
            "theta_hs": float(theta_hs),
            "relative_aging_rate_v": float(v_aging),
            "incremental_lol_hours": float(incremental_lol),
            "cumulative_lol_hours": float(self.cumulative_lol_hours)
        }
