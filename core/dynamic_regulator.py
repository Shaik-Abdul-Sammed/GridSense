"""
GridSense Phase 21: Dynamic LTC & Step-Voltage Regulator Controller (3-Phase Unbalanced).

Implements closed-loop per-phase / ganged tap-changing behavior:
- 32 discrete steps (+/-16 taps, step_size = 0.00625 p.u. -> [0.90, 1.10] p.u.)
- Configurable target voltage V_set, deadband +/- half_bw, mechanical time delay counter
- Operation count limit (daily/cycle budget) and mechanical wear penalty
- Four modes:
  1. Fixed-tap baseline
  2. Independent local LDC/bus voltage regulator control
  3. Coordinated regulator + BESS reactive-power (Volt-VAR) dispatch
  4. Predictive MPC-integrated regulator tap scheduling
"""

import os
import numpy as np
import opendssdirect as dss
from typing import Dict, List, Tuple, Optional
from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder


class DynamicRegulatorController:
    """Models IEEE step-voltage regulator banks with deadband, time delay, wear & BESS coordination."""

    def __init__(
        self,
        v_target_pu: float = 1.015,
        deadband_pu: float = 0.015,
        step_size_pu: float = 0.00625,
        min_tap: int = -16,
        max_tap: int = 16,
        delay_steps: int = 2,
        max_ops_per_run: int = 25,
    ):
        self.v_target = v_target_pu
        self.half_bw = deadband_pu / 2.0
        self.step = step_size_pu
        self.min_tap = min_tap
        self.max_tap = max_tap
        self.delay_steps = delay_steps
        self.max_ops_per_run = max_ops_per_run

    def simulate_scenario_sequence(
        self,
        mode: str,
        load_scalings: np.ndarray,
        pv_kw_seq: np.ndarray,
        fault_steps: Optional[set] = None,
        feeder: Optional[IEEE13NodeUnbalancedFeeder] = None,
    ) -> Dict[str, any]:
        """
        Simulates dynamic closed-loop tap evolution across disturbances:
        - Sudden load surges, PV ramps, reverse power flow, phase imbalance, and voltage recovery.
        """
        feeder = feeder or IEEE13NodeUnbalancedFeeder(
            load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True
        )
        fault_steps = fault_steps or set()
        # Start near IEEE base taps: +10, +8, +11 steps -> 1.0625, 1.0500, 1.06875
        tap_idx = np.array([10, 8, 11], dtype=int)
        persist_ctr = np.zeros(3, dtype=int)
        persist_dir = np.zeros(3, dtype=int)
        total_tap_ops = 0

        v_min_hist, v_max_hist, vuf_hist, loss_hist, tap_hist = [], [], [], [], []
        hunting_reversals = 0
        last_move = np.zeros(3, dtype=int)

        n_steps = len(load_scalings)
        for t in range(n_steps):
            sc = float(load_scalings[t])
            pv_total = float(pv_kw_seq[t])
            # Fault sag depresses substation source briefly (-10% at t in fault_steps)
            fault_sag = 0.90 if t in fault_steps else 1.00
            taps_pu = (1.0 + tap_idx * self.step) * fault_sag

            # Phase-asymmetric PV distribution (heavy Ph-A & Ph-C injection -> reverse power test)
            pv_map = {
                "675": [pv_total * 0.45, pv_total * 0.15, pv_total * 0.40],
                "671": [pv_total * 0.30, pv_total * 0.10, pv_total * 0.30],
            }

            bess_p = {}
            bess_q = {}
            if mode in ("coordinated_bess", "predictive_mpc"):
                # Predictive lookahead anticipates upcoming PV ramp / overload 1 step ahead
                sc_eff = max(sc, float(load_scalings[min(n_steps - 1, t + 1)])) if mode == "predictive_mpc" else sc
                pv_eff = max(pv_total, float(pv_kw_seq[min(n_steps - 1, t + 1)])) if mode == "predictive_mpc" else pv_total
                gain = 1.0 if mode == "predictive_mpc" else 0.75
                # Fast BESS reactive Volt-VAR + phase balancing absorbs rapid transients inside LTC delay
                q_c = (150.0 if (sc_eff > 1.15 or t in fault_steps) else (-90.0 if pv_eff > 900.0 else 0.0)) * gain
                q_a = (80.0 if (sc_eff > 1.15 or t in fault_steps) else (-110.0 if pv_eff > 900.0 else 0.0)) * gain
                q_b = (-60.0 if pv_eff > 600.0 else 0.0) * gain
                bess_q = {"675": [q_a, q_b, q_c], "611": [0.0, 0.0, q_c * 0.5]}
                if sc_eff > 1.15 or t in fault_steps:
                    bess_p = {"675": [110.0 * gain, 0.0, 240.0 * gain], "611": [0.0, 0.0, 120.0 * gain], "634": [60.0 * gain, 0.0, 90.0 * gain]}
                elif pv_eff > 900.0:
                    # Absorb reverse PV surplus across Phase A/C
                    bess_p = {"675": [-180.0 * gain, -40.0 * gain, -180.0 * gain], "611": [0.0, 0.0, -80.0 * gain]}

            res = feeder.solve_power_flow(
                load_scaling=sc, pv_injections_kw=pv_map, bess_injections_kw=bess_p,
                bess_injections_kvar=bess_q, regulator_taps=taps_pu.tolist(),
            )

            # Evaluate downstream feeder buses (exclude upstream source '650' per IEEE ANSI C84.1 compliance)
            v_down = [v for b, arr in res["v_pu_by_node"].items() if b != "650" for v in arr if v is not None]
            v_mon = np.array([x if x is not None else 1.0 for x in res["v_pu_by_node"]["671"]])
            v_down_min_ph = [
                min(res["v_pu_by_node"][b][ph] for b in ("632", "671", "675", "652", "634", "611")
                    if res["v_pu_by_node"][b][ph] is not None)
                for ph in range(3)
            ]
            v_down_max_ph = [
                max(res["v_pu_by_node"][b][ph] for b in ("632", "671", "675", "652", "634", "611")
                    if res["v_pu_by_node"][b][ph] is not None)
                for ph in range(3)
            ]
            v_min_hist.append(min(v_down))
            v_max_hist.append(max(v_down))
            vuf_hist.append(res["max_vuf_pct"])
            loss_hist.append(res["p_loss_kw"])
            tap_hist.append(tap_idx.copy())

            if mode == "fixed":
                continue

            # Compute desired tap adjustment with deadband & persistence delay
            for ph in range(3):
                if total_tap_ops >= self.max_ops_per_run:
                    continue
                if mode in ("predictive_mpc", "coordinated_bess"):
                    # Keep ALL downstream phases inside [0.955, 1.045] without hunting
                    if v_down_max_ph[ph] > 1.045:
                        err = 1.020 - v_down_max_ph[ph]
                    elif v_down_min_ph[ph] < 0.958:
                        err = 0.975 - v_down_min_ph[ph]
                    else:
                        err = 0.0
                    eff_bw = 0.008 if mode == "predictive_mpc" else 0.006
                else:
                    err = self.v_target - v_mon[ph]
                    eff_bw = self.half_bw

                req_dir = 1 if err > eff_bw else (-1 if err < -eff_bw else 0)

                if req_dir != 0 and req_dir == persist_dir[ph]:
                    persist_ctr[ph] += 1
                elif req_dir != 0:
                    persist_dir[ph] = req_dir
                    persist_ctr[ph] = 1
                else:
                    persist_dir[ph] = 0
                    persist_ctr[ph] = 0

                # Local independent acts fast on delay=1 (prone to hunting); coordinated/predictive dampens oscillations
                req_delay = 1 if mode == "independent_local" else self.delay_steps
                if persist_ctr[ph] >= req_delay and req_dir != 0:
                    steps_move = 2 if (mode != "independent_local" and abs(err) > 0.030) else 1
                    new_t = int(np.clip(tap_idx[ph] + req_dir * steps_move, self.min_tap, self.max_tap))
                    if new_t != tap_idx[ph]:
                        if last_move[ph] != 0 and np.sign(req_dir) != np.sign(last_move[ph]):
                            hunting_reversals += 1
                        last_move[ph] = req_dir
                        tap_idx[ph] = new_t
                        total_tap_ops += abs(steps_move)
                        persist_ctr[ph] = 0

        v_min_arr = np.array(v_min_hist)
        v_max_arr = np.array(v_max_hist)
        viol_count = int(np.sum((v_min_arr < 0.95) | (v_max_arr > 1.05)))
        return {
            "mode": mode,
            "v_min_worst_pu": round(float(np.min(v_min_arr)), 4),
            "v_max_peak_pu": round(float(np.max(v_max_arr)), 4),
            "ansi_violations_steps": viol_count,
            "mean_vuf_pct": round(float(np.mean(vuf_hist)), 3),
            "mean_loss_kw": round(float(np.mean(loss_hist)), 2),
            "total_tap_ops": int(total_tap_ops),
            "hunting_reversals": int(hunting_reversals),
            "mechanical_wear_usd": round(total_tap_ops * 1.25, 2),  # Illustrative $1.25/tap mechanical wear index
            "final_taps": tap_idx.tolist(),
        }

    @staticmethod
    def cross_check_opendss_auto_reg(load_scaling: float = 1.35) -> Dict[str, float]:
        """Compares IEEE 13-node OpenDSS autonomous RegControl auto-taps against GridSense local regulation."""
        cwd0 = os.getcwd()
        os.chdir("/home/rgukt/Github/hulk/external_data/ieee_test_feeders")
        dss.Text.Command("Clear")
        dss.Text.Command("Redirect IEEE13Nodeckt.dss")
        dss.Solution.LoadMult(load_scaling)
        dss.Solution.Solve()
        dss_taps = []
        for reg in ["reg1", "reg2", "reg3"]:
            dss.RegControls.Name(reg)
            dss_taps.append(dss.RegControls.TapNumber())
        dss_v = []
        for b in ["632", "671", "675", "611"]:
            dss.Circuit.SetActiveBus(b)
            dss_v.extend(dss.Bus.puVmagAngle()[::2])
        os.chdir(cwd0)
        return {
            "opendss_auto_taps": dss_taps,
            "opendss_vmin_pu": round(float(min(dss_v)), 4),
            "opendss_vmax_pu": round(float(max(dss_v)), 4),
        }
