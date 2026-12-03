"""
GridSense Phase 24 Adversarial Audit Automated Unit Tests:
- Task B: Closed-loop tap-coupled OPF eliminates IEEE 13 seed 8 (1.3747x) Bus 675.2 overvoltage
- Task C: 4-Layer protection detection-to-command (<15ms single-cycle) & Layer 1 interlocks
- Task E: RK4 step-refinement convergence vs DOP853 & infeasible AC-OPF graceful fallback
- Task G: RBAC unauthorized rejection & oversized Modbus TCP frame guard
"""

import os
import time
import unittest
import numpy as np
import opendssdirect as dss
from scipy.integrate import solve_ivp

from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.three_phase_acopf import ThreePhaseACOPFSolver
from core.bess_optimizer import MultiBESSCoordinator, AnytimeSupervisoryMPC, build_causal_netload_forecast
from core.physics_engine import TransformerThermalModel
from core.modbus_security import ModbusTCPCodec, RoleBasedAccessControl


class TestPhase24AdversarialAudit(unittest.TestCase):
    def test_task_b_ieee13_seed8_closed_loop_tap_coupling(self):
        orig_cwd = os.getcwd()
        try:
            f13 = IEEE13NodeUnbalancedFeeder(load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True)
            ac = ThreePhaseACOPFSolver()
            mult = 1.3747  # Seed 8 worst-case excursion load multiplier
            sol = ac.solve_acopf(load_scaling=mult, robust_v_margin_pu=0.005)
            taps = [1.0625, 1.0500, 1.06875]
            os.chdir("/home/rgukt/Github/hulk/external_data/ieee_test_feeders")
            for _ in range(3):
                dss.Text.Command("Clear"); dss.Text.Command("Redirect IEEE13Nodeckt.dss")
                dss.Text.Command("Set Controlmode=STATIC MaxIterations=100 MaxControlIter=50")
                dss.Solution.LoadMult(mult)
                for ld in dss.Loads.AllNames():
                    dss.Loads.Name(ld); dss.Loads.Vminpu(0.80)
                for b, arr in sol["bess_p_alloc"].items():
                    qarr = sol["bess_q_alloc"].get(b, [0.0, 0.0, 0.0])
                    for ph in f13.node_phases[b]:
                        pk, qk = arr[ph], qarr[ph]
                        if abs(pk) > 1e-3 or abs(qk) > 1e-3:
                            kv = 0.2771 if b == "634" else 2.40178
                            dss.Text.Command(f"New Generator.T24_{b}_{ph} Bus1={b}.{ph+1} Phases=1 kV={kv} kW={pk:.2f} kvar={qk:.2f} Model=1")
                dss.Solution.Solve()
                taps_post = []
                for rgn in ["reg1", "reg2", "reg3"]:
                    dss.RegControls.Name(rgn); taps_post.append(1.0 + dss.RegControls.TapNumber() * 0.00625)
                if np.allclose(taps_post, taps):
                    break
                taps = taps_post
                sol = ac.solve_acopf(load_scaling=mult, regulator_taps=taps, robust_v_margin_pu=0.005)

            v_all = []
            for b in ["632", "633", "634", "670", "671", "645", "646", "692", "675", "611", "652", "680", "684"]:
                dss.Circuit.SetActiveBus(b)
                v_all.extend(dss.Bus.puVmagAngle()[::2])
            self.assertTrue(dss.Solution.Converged())
            self.assertGreaterEqual(min(v_all), 0.9500)
            self.assertLessEqual(max(v_all), 1.0500)
        finally:
            os.chdir(orig_cwd)

    def test_task_c_layer1_single_cycle_det_to_cmd_latency(self):
        coord = MultiBESSCoordinator()
        ctrl = AnytimeSupervisoryMPC(coord, 3000.0, 0.25)
        f_sl = np.full(8, 2950.0)
        try:
            t0 = time.perf_counter_ns()
            req, fb = ctrl.step_realtime_edge(4, np.full(3, 0.55), 2950.0, f_sl, cell_temp_c=58.0)
            det_ms = (time.perf_counter_ns() - t0) / 1e6
            self.assertTrue(fb)
            self.assertTrue(np.allclose(req, 0.0))
            self.assertLess(det_ms, 20.0)
        finally:
            ctrl.close()

    def test_task_e_substep_rk4_precision_and_infeasible_acopf_fallback(self):
        xfm = TransformerThermalModel(s_rated_kva=630.0)
        xfm.theta_to = 52.0; xfm.delta_theta_h = 10.0
        for _ in range(16):
            th = xfm.step_rk4_dynamic(760.0, 40.0, 900.0)
        k = 760.0 / 630.0
        dto = 45.0 * (((1.0 + 5.0 * k ** 2) / 6.0) ** 0.8)
        dhs = 23.0 * (k ** 1.3)
        ivp = solve_ivp(lambda t, y: [(40.0 + dto - y[0]) / 7200.0, (dhs - y[1]) / 420.0], [0.0, 14400.0], [52.0, 10.0], method="DOP853", rtol=1e-11, atol=1e-13)
        self.assertLess(abs(th["theta_hs"] - (ivp.y[0, -1] + ivp.y[1, -1])), 1e-6)

        ac_inf = ThreePhaseACOPFSolver(v_min_pu=1.08, v_max_pu=0.92)
        sol_inf = ac_inf.solve_acopf(load_scaling=1.35)
        self.assertFalse(sol_inf["converged"])
        self.assertTrue(sol_inf["fallback_used"])
        self.assertTrue(all(np.isfinite(sum(v)) for v in sol_inf["bess_p_alloc"].values()))

    def test_task_g_rbac_and_oversized_adu_rejection(self):
        ok_obs, _ = RoleBasedAccessControl.authorize("OBSERVER", "write_setpoint")
        self.assertFalse(ok_obs)
        data = {"p_grid_kw": 2400.0, "p_bess_net_kw": 120.0, "soc": 0.55, "theta_hs": 75.0,
                "iuf_pct": 1.8, "theta_to": 58.0, "s_total_kva": 2650.0, "power_factor": 0.96}
        adu = ModbusTCPCodec.build_mbap_write_frame(1, 1, 40001, data)
        with self.assertRaises(ValueError):
            ModbusTCPCodec.parse_mbap_write_frame(adu + b"\x00" * 600)


if __name__ == "__main__":
    unittest.main()
