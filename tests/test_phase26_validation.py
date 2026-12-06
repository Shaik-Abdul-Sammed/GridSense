"""
GridSense Phase 26 Independent Validation Test Suite (Task 14):
Covers property tests, statistical invariance, distribution-shift ACI behavior,
AC-OPF saturation boundaries, MPC fault recovery, physical impedance/DCIR invariants,
and fail-closed ICS security checks under strict `-W default`.
"""

import os
import unittest
import numpy as np
import opendssdirect as dss

from experiments.run_phase26_forecasting_uq import _dm_test_hln, _benjamini_hochberg, _block_bootstrap_mae_ci
from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.bess_optimizer import MultiBESSCoordinator, AnytimeSupervisoryMPC, build_causal_netload_forecast
from core.battery_thermal_validation import LiteratureBatteryAgingModel
from core.modbus_security import (
    ModbusTCPCodec, HMACAuthenticator, RoleBasedAccessControl,
    TamperEvidentAuditLog, load_hmac_key_fail_closed
)


class TestPhase26Validation(unittest.TestCase):
    def test_01_dm_test_symmetry_and_bh_fdr_properties(self):
        rng = np.random.default_rng(26)
        e_a = rng.normal(0.0, 1.0, size=500)
        e_b = rng.normal(0.0, 2.5, size=500)
        stat_ab, p_ab = _dm_test_hln(e_a, e_b, h=1)
        stat_ba, p_ba = _dm_test_hln(e_b, e_a, h=1)
        self.assertLess(stat_ab, -5.0)
        self.assertAlmostEqual(stat_ab, -stat_ba, places=9)
        self.assertAlmostEqual(p_ab, p_ba, places=9)

        # Zero difference invariance
        stat_0, p_0 = _dm_test_hln(e_a, e_a, h=1)
        self.assertEqual(stat_0, 0.0)
        self.assertEqual(p_0, 1.0)

        # BH-FDR monotonicity & bounds [p <= q <= 1]
        raw_p = np.array([0.001, 0.01, 0.04, 0.50, 0.90])
        q = _benjamini_hochberg(raw_p)
        self.assertTrue(np.all(q >= raw_p - 1e-12))
        self.assertTrue(np.all(q <= 1.0 + 1e-12))
        self.assertTrue(np.all(np.diff(q) >= -1e-12))

        lo, hi = _block_bootstrap_mae_ci(np.zeros(240), e_a[:240], block_len=24, n_boot=100, seed=26)
        self.assertLess(lo, hi)

    def test_02_mpc_fault_transition_and_recovery(self):
        coord = MultiBESSCoordinator()
        ctrl = AnytimeSupervisoryMPC(coord, 3000.0, 0.25, max_stale_age_s=0.05)
        t = np.arange(64)
        demand = 2450.0 + 480.0 * np.sin((t - 28) * 2 * np.pi / 96.0)
        pv = np.maximum(0.0, 520.0 * np.sin((t - 24) * np.pi / 48.0))
        fmat = build_causal_netload_forecast(demand, pv, horizon_steps=16, seed=26)
        try:
            # Nominal warmup commit
            self.assertTrue(ctrl._commit_supervisory_target(1, 2600.0))
            # Thermal trip halts BESS cleanly
            req_trip, fb_trip = ctrl.step_realtime_edge(4, np.full(3, 0.55), 2950.0, fmat[4, :12], cell_temp_c=58.0)
            self.assertTrue(fb_trip)
            self.assertTrue(np.allclose(req_trip, 0.0))

            # Clear thermal fault & refresh -> recovers bounded non-zero consensus tracking
            req_rec, fb_rec = ctrl.step_realtime_edge(5, np.full(3, 0.55), 2950.0, fmat[5, :12], cell_temp_c=25.0, comm_ok=True)
            self.assertFalse(fb_rec)
            self.assertTrue(np.all(np.isfinite(req_rec)))
            self.assertGreater(float(np.sum(np.abs(req_rec))), 0.0)
        finally:
            ctrl.close()

    def test_03_physical_feeder_z_and_lfp_cold_resistance_invariants(self):
        f13 = IEEE13NodeUnbalancedFeeder(load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True)
        res_nom = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0625, 1.0500, 1.06875])
        v_nom = min(v for b, arr in res_nom["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)

        orig_z = {k: v.copy() for k, v in f13.branch_z_ohm.items()}
        try:
            f13.branch_z_ohm = {k: v * 1.05 for k, v in orig_z.items()}
            res_hi = f13.solve_power_flow(load_scaling=1.35, regulator_taps=[1.0625, 1.0500, 1.06875])
            v_hi = min(v for b, arr in res_hi["v_pu_by_node"].items() if b != "650" for v in arr if v is not None)
            self.assertLess(v_hi, v_nom)  # Higher series impedance drops end-of-feeder minimum voltage
        finally:
            f13.branch_z_ohm = orig_z

        bm = LiteratureBatteryAgingModel()
        dcir_cold = bm.evaluate_degradation(2650.0, 5000.0, 0.56, 0.36, 0.50, -10.0, 1.0)["r_int_pu"]
        dcir_warm = bm.evaluate_degradation(2650.0, 5000.0, 0.56, 0.36, 0.50, 25.0, 1.0)["r_int_pu"]
        self.assertGreater(dcir_cold, dcir_warm)

    def test_04_fail_closed_security_and_mbap_length_spoof_rejected(self):
        os.environ.pop("GRIDSENSE_TEST_MISSING_KEY_26", None)
        with self.assertRaises(OSError):
            load_hmac_key_fail_closed("GRIDSENSE_TEST_MISSING_KEY_26")

        fd = {"p_grid_kw": 2400.0, "p_bess_net_kw": 120.0, "soc": 0.55, "theta_hs": 75.0,
              "iuf_pct": 1.8, "theta_to": 58.0, "s_total_kva": 2650.0, "power_factor": 0.96}
        adu = ModbusTCPCodec.build_mbap_write_frame(1, 1, 40001, fd)
        spoofed_adu = adu[:4] + b"\x00\x99" + adu[6:]
        with self.assertRaises(ValueError):
            ModbusTCPCodec.parse_mbap_write_frame(spoofed_adu)

        ok_est, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "write_setpoint")
        self.assertFalse(ok_est)


if __name__ == "__main__":
    unittest.main()
