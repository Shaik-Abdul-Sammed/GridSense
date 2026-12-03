"""
GridSense Phase 21 Unit & Integration Tests:
- Full Nonlinear 3-Phase AC-OPF (CasADi + IPOPT) & OpenDSS Cross-Check
- Dynamic LTC Step-Voltage Regulator Control
- Deterministic HIL Software Test Harness (Localhost Modbus TCP + HMAC)
- Security RBAC, Rate Limiting, Secret Redaction & Stressed Matrix
- OpenLEADR 2.0b Real HTTP Loopback Lifecycle & Local Safety Override
"""

import unittest
import numpy as np

from core.three_phase_acopf import ThreePhaseACOPFSolver
from core.dynamic_regulator import DynamicRegulatorController
from core.hil_harness import DeterministicHILHarness
from core.modbus_security import (
    RoleBasedAccessControl,
    TokenBucketRateLimiter,
    SanitizedAuditLogger,
    run_stressed_attack_matrix,
)
from core.openadr_interop import run_openleadr_async_loopback_lifecycle


class TestPhase21Validation(unittest.TestCase):
    def test_acopf_feasibility_and_opendss_parity(self):
        solver = ThreePhaseACOPFSolver()
        res = solver.solve_acopf(load_scaling=1.35)
        self.assertTrue(res["converged"])
        self.assertFalse(res["fallback_used"])
        self.assertGreaterEqual(res["v_min_pu"], 0.95)
        self.assertLessEqual(res["v_max_pu"], 1.0501)
        self.assertLess(res["power_balance_error_kw"], 0.1)
        self.assertLess(res["opendss_max_dv_pu"], 0.001)

    def test_dynamic_regulator_wear_reduction(self):
        reg = DynamicRegulatorController()
        ls = np.array([0.85, 1.0, 1.25, 1.35, 1.40, 1.20, 0.70, 0.65, 1.15, 1.35, 1.40, 0.95])
        pv = np.array([0.0, 150.0, 600.0, 1100.0, 1300.0, 1400.0, 1600.0, 1500.0, 600.0, 50.0, 0.0, 0.0])
        r_loc = reg.simulate_scenario_sequence("independent_local", ls, pv, fault_steps={9})
        r_mpc = reg.simulate_scenario_sequence("predictive_mpc", ls, pv, fault_steps={9})
        self.assertLessEqual(r_mpc["total_tap_ops"], r_loc["total_tap_ops"])
        dss_ref = reg.cross_check_opendss_auto_reg(1.35)
        self.assertEqual(len(dss_ref["opendss_auto_taps"]), 3)

    def test_hil_harness_fault_injection(self):
        rows = DeterministicHILHarness().run_fault_injection_suite(seed=42)
        self.assertEqual(len(rows), 55)
        nom = [r for r in rows if r["scenario"] == "nominal_closed_loop"]
        self.assertEqual(sum(r["packet_dropped"] for r in nom), 0)
        self.assertTrue(all(r["hmac_verified"] for r in nom))

        wd = [r for r in rows if r["scenario"] == "watchdog_timeout_30ms"]
        self.assertGreaterEqual(sum(r["watchdog_tripped"] for r in wd), 1)
        for r in wd:
            if r["watchdog_tripped"]:
                self.assertEqual(r["actual_kw"], 0.0)

        es = [r for r in rows if r["scenario"] == "emergency_stop_trip"]
        self.assertEqual(sum(r["estop_active"] for r in es), 6)
        for r in es:
            if r["estop_active"]:
                self.assertEqual(r["actual_kw"], 0.0)

    def test_security_rbac_ratelimit_and_redaction(self):
        ok_op, _ = RoleBasedAccessControl.authorize("OPERATOR", "write_setpoint")
        ok_ro, _ = RoleBasedAccessControl.authorize("READONLY_OBSERVER", "write_setpoint")
        ok_em_write, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "write_setpoint")
        ok_em_stop, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "estop")
        self.assertTrue(ok_op)
        self.assertFalse(ok_ro)
        self.assertFalse(ok_em_write)
        self.assertTrue(ok_em_stop)

        lim = TokenBucketRateLimiter(rate_per_sec=10.0, capacity=2.0)
        self.assertFalse(lim.allow(500, now=1.0)[0])
        self.assertTrue(lim.allow(64, now=1.0)[0])
        self.assertTrue(lim.allow(64, now=1.0)[0])
        self.assertFalse(lim.allow(64, now=1.0)[0])

        logger = SanitizedAuditLogger()
        logger.record("OPERATOR", "write_setpoint", "nominal", "PASS", secret_hint="SUPER_SECRET_RAW_KEY")
        self.assertNotIn("SUPER_SECRET_RAW_KEY", str(logger.entries[0]))

        mat = run_stressed_attack_matrix()
        self.assertTrue(mat["all_defenses_verified"])

    def test_openleadr_http_loopback_lifecycle(self):
        res = run_openleadr_async_loopback_lifecycle()
        self.assertTrue(res["http_loopback_ok"])
        self.assertEqual(res["nominal_opt"], "optIn")
        self.assertEqual(res["duplicate_replay_opt"], "optOut")
        self.assertEqual(res["low_soc_override_opt"], "optOut")


if __name__ == "__main__":
    unittest.main()
