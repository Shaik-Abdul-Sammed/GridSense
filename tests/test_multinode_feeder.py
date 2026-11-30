"""
Unit tests for the IEEE 33-Bus Multi-Node Distribution Feeder Engine.
"""

import unittest
import numpy as np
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


if __name__ == "__main__":
    unittest.main()
