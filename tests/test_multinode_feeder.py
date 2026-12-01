"""
Unit tests for the IEEE 33-Bus Multi-Node Distribution Feeder Engine.
"""

import unittest
import numpy as np
from scipy.optimize import root
from core.multinode_feeder import IEEE33BusFeeder


class TestIEEE33BusFeeder(unittest.TestCase):

    def setUp(self):
        self.feeder = IEEE33BusFeeder()

    def test_baseline_convergence(self):
        res = self.feeder.solve_power_flow(load_scaling=1.0)
        self.assertTrue(res["converged"])
        self.assertLess(res["iterations"], 15)

    def test_baseline_voltage_profile(self):
        res = self.feeder.solve_power_flow(load_scaling=1.0)
        # In IEEE 33-bus standard system, Bus 1 is substation (1.0 p.u.)
        self.assertAlmostEqual(res["v_bus_pu"][0], 1.0, places=4)
        # Minimum voltage occurs at Bus 18, typically around 0.9131 p.u.
        self.assertEqual(res["v_min_bus"], 18)
        self.assertAlmostEqual(res["v_min_pu"], 0.9131, places=2)

    def test_baseline_losses(self):
        res = self.feeder.solve_power_flow(load_scaling=1.0)
        # Total standard active losses around 202-203 kW
        self.assertGreater(res["total_p_loss_kw"], 190.0)
        self.assertLess(res["total_p_loss_kw"], 215.0)

    def test_pv_voltage_support(self):
        # Adding PV at Bus 18 should raise the voltage at Bus 18
        res_no_pv = self.feeder.solve_power_flow(load_scaling=1.0)
        res_with_pv = self.feeder.solve_power_flow(load_scaling=1.0, pv_injections_kw={18: 500.0})
        v18_no_pv = res_no_pv["v_bus_pu"][17]
        v18_with_pv = res_with_pv["v_bus_pu"][17]
        self.assertGreater(v18_with_pv, v18_no_pv)
        # Power losses should decrease with local generation
        self.assertLess(res_with_pv["total_p_loss_kw"], res_no_pv["total_p_loss_kw"])

    def test_bess_discharge_and_charge(self):
        # BESS discharge mitigates peak load
        res_peak = self.feeder.solve_power_flow(load_scaling=1.3)
        res_bess_dis = self.feeder.solve_power_flow(load_scaling=1.3, bess_injections_kw={18: 300.0, 30: 300.0})
        self.assertGreater(res_bess_dis["v_min_pu"], res_peak["v_min_pu"])
        self.assertLess(res_bess_dis["p_substation_kw"], res_peak["p_substation_kw"])

    def test_independent_newton_raphson_agreement(self):
        # Cross-validate FBS against an independent Y_bus polar Newton-Raphson solver
        fbs_res = self.feeder.solve_power_flow(load_scaling=1.0, tolerance=1e-9)
        N = 33
        Y = np.zeros((N, N), dtype=np.complex128)
        for u, v, r, x in self.feeder.BRANCH_DATA:
            z_pu = complex(r, x) / self.feeder.z_base_ohm
            y_pu = 1.0 / z_pu
            i, j = u - 1, v - 1
            Y[i, i] += y_pu
            Y[j, j] += y_pu
            Y[i, j] -= y_pu
            Y[j, i] -= y_pu

        P_spec = -self.feeder.p_load_kw[1:] * 1e3 / (self.feeder.s_base_mva * 1e6)
        Q_spec = -self.feeder.q_load_kvar[1:] * 1e3 / (self.feeder.s_base_mva * 1e6)

        def mismatch(x_vec):
            theta = np.zeros(N)
            V = np.ones(N)
            theta[1:] = x_vec[:N - 1]
            V[1:] = x_vec[N - 1:]
            V_c = V * np.exp(1j * theta)
            S_calc = V_c * np.conj(Y @ V_c)
            return np.concatenate([S_calc.real[1:] - P_spec[1:], S_calc.imag[1:] - Q_spec[1:]])

        sol = root(mismatch, np.concatenate([np.zeros(N - 1), np.ones(N - 1)]), method='hybr', tol=1e-12)
        self.assertTrue(sol.success)
        V_nr = np.ones(N)
        V_nr[1:] = sol.x[N - 1:]
        theta_nr = np.zeros(N)
        theta_nr[1:] = sol.x[:N - 1]
        V_c_nr = V_nr * np.exp(1j * theta_nr)
        S_sub_nr = (V_c_nr[0] * np.conj((Y @ V_c_nr)[0])) * self.feeder.s_base_mva * 1e3
        p_loss_nr = S_sub_nr.real - np.sum(self.feeder.p_load_kw)
        q_loss_nr = S_sub_nr.imag - np.sum(self.feeder.q_load_kvar)

        self.assertLess(np.max(np.abs(np.array(fbs_res["v_bus_pu"]) - V_nr)), 1e-6)
        self.assertAlmostEqual(fbs_res["total_p_loss_kw"], p_loss_nr, places=3)
        self.assertAlmostEqual(fbs_res["total_q_loss_kvar"], q_loss_nr, places=3)


if __name__ == "__main__":
    unittest.main()
