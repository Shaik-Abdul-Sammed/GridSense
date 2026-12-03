"""
Unit tests for IEEE 13-Node Unbalanced Three-Phase Feeder and OpenADR 2.0b SIL Client.
"""

import unittest
import numpy as np
from scipy.optimize import root
from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder
from core.openadr_sil import OpenADRVENClient, OpenADRMockVTN


class TestIEEE13NodeUnbalanced(unittest.TestCase):

    def setUp(self):
        self.feeder = IEEE13NodeUnbalancedFeeder(use_regulator_taps=True)

    def test_convergence_and_power_balance(self):
        res = self.feeder.solve_power_flow()
        self.assertTrue(res["converged"])
        self.assertLess(res["iterations"], 20)
        self.assertLess(res["power_balance_error_kw"], 1e-2)
        self.assertGreater(res["max_vuf_pct"], 1.0)
        self.assertGreater(res["max_neutral_a"], 100.0)

    def test_independent_3phase_ybus_newton_raphson(self):
        res = self.feeder.solve_power_flow(tolerance_pu=1e-9)
        unknowns = []
        for n in self.feeder.forward_order:
            if n == "650":
                continue
            for ph in self.feeder.node_phases[n]:
                unknowns.append((n, ph))

        all_np = [("650", 0), ("650", 1), ("650", 2)] + unknowns
        idx_map = {k: i for i, k in enumerate(all_np)}
        M = len(all_np)
        Y = np.zeros((M, M), dtype=np.complex128)
        for (u, v), z_mat in self.feeder.branch_z_ohm.items():
            phs = list(self.feeder.branch_phases[(u, v)])
            y_sub = np.linalg.inv(z_mat[np.ix_(phs, phs)])
            for ai, pa in enumerate(phs):
                for bj, pb in enumerate(phs):
                    iu, iv = idx_map[(u, pa)], idx_map[(v, pa)]
                    ju, jv = idx_map[(u, pb)], idx_map[(v, pb)]
                    yv = y_sub[ai, bj]
                    Y[iu, ju] += yv
                    Y[iv, jv] += yv
                    Y[iu, jv] -= yv
                    Y[iv, ju] -= yv

        ang = np.array([0.0, -2.0 * np.pi / 3.0, 2.0 * np.pi / 3.0])
        v_src = self.feeder.v_base_ln_v * np.exp(1j * ang) * np.array([1.0625, 1.0500, 1.06875])
        K = len(unknowns)

        def nr_eq(x):
            V = np.zeros(M, dtype=np.complex128)
            V[:3] = v_src
            V[3:] = (x[:K] + 1j * x[K:]) * self.feeder.v_base_ln_v
            Ic = Y @ V
            diffs = []
            for m, (n, ph) in enumerate(unknowns):
                vp = V[3 + m]
                pk, qk = self.feeder.SPOT_LOADS_KW_KVAR[n]
                sp = complex(pk[ph], qk[ph]) * 1e3
                if n in self.feeder.CAPACITORS_KVAR and self.feeder.CAPACITORS_KVAR[n][ph] > 0:
                    qc = self.feeder.CAPACITORS_KVAR[n][ph] * 1e3 * ((np.abs(vp) / self.feeder.v_base_ln_v) ** 2)
                    sp -= 1j * qc
                diffs.append(Ic[3 + m] + np.conj(sp / vp))
            d = np.array(diffs)
            return np.concatenate([d.real, d.imag])

        x0 = np.array([v_src[ph].real / self.feeder.v_base_ln_v for _, ph in unknowns] +
                      [v_src[ph].imag / self.feeder.v_base_ln_v for _, ph in unknowns])
        sol = root(nr_eq, x0, method="hybr", tol=1e-12)
        self.assertTrue(sol.success)
        V_nr = sol.x[:K] + 1j * sol.x[K:]
        max_diff = max(abs(res["v_pu_by_node"][n][ph] - float(np.abs(V_nr[i]))) for i, (n, ph) in enumerate(unknowns))
        self.assertLess(max_diff, 1e-4)

    def test_phase_specific_bess_reduces_vuf(self):
        base = self.feeder.solve_power_flow()
        # Inject asymmetric storage biased toward heavily loaded Phase C at Bus 675 and 611
        res_bess = self.feeder.solve_power_flow(
            bess_injections_kw={"675": [150.0, 0.0, 350.0], "611": [0.0, 0.0, 150.0]}
        )
        self.assertLess(res_bess["max_vuf_pct"], base["max_vuf_pct"])
        self.assertLess(res_bess["p_loss_kw"], base["p_loss_kw"])

    def test_openadr_sil_lifecycle_and_recovery(self):
        ven = OpenADRVENClient(max_retries=3)
        ok, attempts, resp = ven.poll_with_recovery(target_kw=250.0, fail_first_n=1)
        self.assertTrue(ok)
        self.assertEqual(attempts, 2)
        self.assertEqual(resp["oadrCreatedEvent"]["optType"], "optIn")

        bad_ok, _ = ven.validate_event_payload({"wrongKey": {}})
        self.assertFalse(bad_ok)

        # Test duplicate event idempotency & opt-out capacity protection
        ev = OpenADRMockVTN.create_distribute_event(200.0)
        r1 = ven.process_event(ev)
        r2 = ven.process_event(ev)
        self.assertEqual(r1["oadrCreatedEvent"]["optType"], "optIn")
        self.assertTrue(r2["oadrCreatedEvent"].get("duplicate"))
        ev_huge = OpenADRMockVTN.create_distribute_event(5000.0)
        r_huge = ven.process_event(ev_huge)
        self.assertEqual(r_huge["oadrCreatedEvent"]["optType"], "optOut")

    def test_initial_voltage_convergence_invariance(self):
        r1 = self.feeder.solve_power_flow(v_init_scale=0.85, tolerance_pu=1e-8)
        r2 = self.feeder.solve_power_flow(v_init_scale=1.15, tolerance_pu=1e-8)
        self.assertTrue(r1["converged"] and r2["converged"])
        self.assertAlmostEqual(r1["p_loss_kw"], r2["p_loss_kw"], places=2)
        self.assertAlmostEqual(r1["v_min_pu"], r2["v_min_pu"], places=3)

    def test_canonical_zip_delta_13node_and_ieee34_validation(self):
        from core.ieee34_feeder import IEEE34NodeUnbalancedFeeder
        f_zip = IEEE13NodeUnbalancedFeeder(
            load_model="canonical_zip_delta", use_bus_670=True, mtx606_edition="2016", include_line_shunts=True
        )
        r13 = f_zip.solve_power_flow(tolerance_pu=1e-8)
        self.assertTrue(r13["converged"])
        self.assertLess(r13["power_balance_error_kw"], 1e-2)
        self.assertLess(abs(r13["p_loss_kw"] - 110.50), 1.0)  # Matches OpenDSS IEEE13Nodeckt 110.50 kW

        f34 = IEEE34NodeUnbalancedFeeder()
        r34 = f34.solve_power_flow(tolerance_pu=1e-8)
        self.assertTrue(r34["converged"])
        self.assertLess(r34["power_balance_error_kw"], 1e-2)
        self.assertLess(abs(r34["p_loss_kw"] - 273.51), 1.0)  # Matches OpenDSS ieee34Mod1 273.51 kW


if __name__ == "__main__":
    unittest.main()
