"""
GridSense Phase 22 Comprehensive Verification Tests:
- Priority A: Banded O(H) Markov LP & Anytime Async MPC 20 ms deadline & SoC safety invariants
- Priority B: Hybrid AC-OPF 0.004 pu Robust Margin + Sensitivity Correction ANSI Compliance
- Priority C: 6-Mode Dynamic LTC+BESS Coordination & Post-Fault Recovery
- Priority F & H: Security Fail-Safe / Audit Chain / Malformed OpenADR / HIL Signed Traces & Serial Stub
"""

import unittest
import numpy as np

from core.bess_optimizer import MultiBESSCoordinator, AnytimeSupervisoryMPC, build_causal_netload_forecast
from core.three_phase_acopf import ThreePhaseACOPFSolver
from core.dynamic_regulator import DynamicRegulatorController
from core.hil_harness import SerialTransportInterface, DeterministicClock, run_phase22_signed_trace_suite
from core.modbus_security import run_phase22_comm_failure_and_malformed_suite
from core.openadr_interop import verify_openadr_malformed_and_invalid_events


class TestPhase22Robustness(unittest.TestCase):
    def test_priority_a_banded_and_anytime_mpc_invariants(self):
        coord = MultiBESSCoordinator()
        for H in range(1, 9):
            coord._get_banded_markov_template(H, 0.25)
        t = np.arange(96)
        demand = 2450.0 + 480.0 * np.sin((t - 28) * 2 * np.pi / 96.0)
        pv = np.maximum(0.0, 520.0 * np.sin((t - 24) * np.pi / 48.0))
        nl = demand - pv
        fmat = build_causal_netload_forecast(demand, pv, horizon_steps=12, seed=22)

        soc = np.full(3, 0.50)
        # Verify Banded Adaptive LP respects power bounds & handles injected delay safely
        req_ok, fb_ok, tag_ok = coord._solve_banded_adaptive_lp_step(soc, fmat[20, :8], 3000.0, 0.25, remaining_budget_ms=18.0)
        self.assertTrue(np.all(np.abs(req_ok) <= coord.p_max + 1e-6))
        self.assertIn(tag_ok, ("banded_markov_lp", "budget_guard_fallback", "solver_timeout_fallback"))

        req_del, fb_del, tag_del = coord._solve_banded_adaptive_lp_step(
            soc, fmat[20, :8], 3000.0, 0.25, remaining_budget_ms=18.0, inject_delay_ms=16.0
        )
        self.assertTrue(fb_del)
        self.assertEqual(tag_del, "budget_guard_fallback")

        any_mpc = AnytimeSupervisoryMPC(coord)
        try:
            for k in range(16):
                req_a, _ = any_mpc.step_realtime_edge(k, soc, float(nl[k]), fmat[k, :8])
                self.assertTrue(np.all(np.abs(req_a) <= coord.p_max + 1e-6))
        finally:
            any_mpc.close()

    def test_priority_b_hybrid_acopf_145x_ansi_compliance(self):
        solver = ThreePhaseACOPFSolver()
        sup = solver.solve_acopf(load_scaling=1.45, robust_v_margin_pu=0.004)
        self.assertTrue(sup["converged"])
        self.assertGreaterEqual(sup["v_min_pu"], 0.9535)
        hyb = solver.solve_hybrid_rt_step(1.45, None, None, sup["bess_p_alloc"], sup["bess_q_alloc"], stale_comm=True)
        self.assertTrue(hyb["ansi_compliant"])
        self.assertGreaterEqual(hyb["v_min_pu"], 0.9500)
        self.assertLessEqual(hyb["v_max_pu"], 1.0500)
        self.assertLess(hyb["opendss_max_dv_pu"], 0.001)

    def test_priority_c_6mode_ltc_bess(self):
        reg = DynamicRegulatorController()
        ls = np.array([0.85, 0.85, 0.90, 1.00, 1.15, 1.25, 1.35, 1.40, 1.35, 1.10, 0.70, 0.60,
                       0.65, 0.80, 1.10, 1.35, 1.40, 1.38, 1.25, 1.10, 0.95, 0.85, 0.80, 0.80])
        pv = np.array([0, 0, 50, 200, 500, 900, 1300, 1500, 1400, 1200, 1600, 1800,
                       1500, 900, 400, 100, 0, 0, 0, 0, 0, 0, 0, 0], dtype=float)
        rows = reg.simulate_p22_6mode_profile("test_profile", ls, pv, fault_steps={15})
        by_mode = {r["mode"]: r for r in rows}
        self.assertLess(by_mode["coordinated_ltc_bess"]["viol_steps"], by_mode["fixed_regulator"]["viol_steps"])
        self.assertLess(by_mode["coordinated_ltc_bess"]["total_tap_ops"], by_mode["independent_local_ltc"]["total_tap_ops"])
        self.assertLessEqual(by_mode["hybrid_acopf_ltc_supervisory"]["recovery_steps"], by_mode["fixed_regulator"]["recovery_steps"])

    def test_priority_f_and_h_security_and_hil_adapters(self):
        sec = run_phase22_comm_failure_and_malformed_suite()
        self.assertTrue(sec["all_p22_security_ok"])
        self.assertTrue(sec["audit_chain_valid"])
        self.assertTrue(sec["audit_tamper_detected"])

        adr = verify_openadr_malformed_and_invalid_events()
        self.assertTrue(adr["malformed_xml_syntax_rejected"])
        self.assertTrue(adr["negative_duration_rejected"])
        self.assertFalse(adr["external_vtn_certified"])

        caps = SerialTransportInterface().detect_capabilities()
        self.assertIn("hardware_available", caps)
        clk = DeterministicClock(sample_period_ms=20.0, simulated=True)
        self.assertAlmostEqual(clk.advance_step(0.0), 20.0)

        tr = run_phase22_signed_trace_suite(sample_period_ms=20.0, seed=2026)
        self.assertEqual(tr["signed_trace_count"], 55)
        self.assertEqual(len(tr["stage_matrix"]), 4)


if __name__ == "__main__":
    unittest.main()
