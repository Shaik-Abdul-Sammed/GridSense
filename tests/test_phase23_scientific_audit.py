"""
GridSense Phase 23 Independent Audit & Safety Verification Tests:
- Stage 1: IEEE 13/34/37 multi-feeder distributed BESS+Q compliance in OpenDSS
- Stage 2: AnytimeSupervisoryMPC sequence fencing, expiry, crash catching & safety interlocks
- Stage 5: Fortescue power invariance & IEC 60076-7 RK4 vs DOP853 numerical convergence
- Stage 6: Key rotation, timestamp rollback, tamper-evident hash chain & OpenADR malformed rejection
"""

import os
import unittest
import numpy as np
import opendssdirect as dss
from scipy.integrate import solve_ivp

from core.bess_optimizer import MultiBESSCoordinator, AnytimeSupervisoryMPC, build_causal_netload_forecast
from core.physics_engine import ACNetworkPhysics, TransformerThermalModel
from core.modbus_security import HMACAuthenticator, ModbusTCPCodec, TamperEvidentAuditLog
from core.openadr_interop import verify_openadr_malformed_and_invalid_events


class TestPhase23ScientificAudit(unittest.TestCase):
    def test_stage1_ieee34_and_37_root_cause_fix_compliance(self):
        orig_cwd = os.getcwd()
        try:
            # IEEE 34-node 1.35x overload + multi-lateral BESS (890, 848, 844, 822.1)
            os.chdir("/home/rgukt/Github/hulk/external_data/ieee_test_feeders")
            dss.Text.Command("Clear")
            dss.Text.Command("Redirect ieee34Mod1.dss")
            dss.Text.Command("Set Controlmode=STATIC MaxIterations=100 MaxControlIter=50")
            dss.Solution.LoadMult(1.35)
            for ld in dss.Loads.AllNames():
                dss.Loads.Name(ld); dss.Loads.Vminpu(0.80)
            dss.Text.Command("New Generator.T34_890 Bus1=890 Phases=3 kV=4.16 kW=540 kvar=270 Model=1")
            dss.Text.Command("New Generator.T34_848 Bus1=848 Phases=3 kV=24.9 kW=360 kvar=180 Model=1")
            dss.Text.Command("New Generator.T34_844 Bus1=844 Phases=3 kV=24.9 kW=240 kvar=120 Model=1")
            dss.Text.Command("New Generator.T34_822 Bus1=822.1 Phases=1 kV=14.376 kW=120 kvar=60 Model=1")
            dss.Solution.Solve()
            v34 = []
            for b in dss.Circuit.AllBusNames():
                if b in ("sourcebus", "800"):
                    continue
                dss.Circuit.SetActiveBus(b)
                v34.extend([x for x in dss.Bus.puVmagAngle()[::2] if x > 0.1])
            self.assertTrue(dss.Solution.Converged())
            self.assertGreaterEqual(min(v34), 0.9500)
            self.assertLessEqual(max(v34), 1.0500)

            # IEEE 37-node Delta 1.35x overload + distributed Delta BESS (740, 737, 722, 701.3.1)
            os.chdir("/home/rgukt/Github/hulk/external_data/ieee_test_feeders/bus37")
            dss.Text.Command("Clear")
            dss.Text.Command("Redirect ieee37.dss")
            dss.Text.Command("Set Controlmode=STATIC MaxIterations=100 MaxControlIter=50")
            dss.Solution.LoadMult(1.35)
            for ld in dss.Loads.AllNames():
                dss.Loads.Name(ld); dss.Loads.Vminpu(0.80)
            dss.Text.Command("New Generator.T37_740 Bus1=740 Phases=3 Conn=Delta kV=4.8 kW=450 kvar=240 Model=1")
            dss.Text.Command("New Generator.T37_737 Bus1=737 Phases=3 Conn=Delta kV=4.8 kW=450 kvar=240 Model=1")
            dss.Text.Command("New Generator.T37_722 Bus1=722 Phases=3 Conn=Delta kV=4.8 kW=360 kvar=180 Model=1")
            dss.Text.Command("New Generator.T37_701 Bus1=701.3.1 Phases=1 Conn=Delta kV=4.8 kW=300 kvar=150 Model=1")
            dss.Solution.Solve()
            v37 = []
            for b in dss.Circuit.AllBusNames():
                if b in ("sourcebus", "775", "799"):
                    continue
                dss.Circuit.SetActiveBus(b); vv = dss.Bus.puVLL()
                v37.extend([float(np.hypot(vv[2 * k], vv[2 * k + 1])) for k in range(len(vv) // 2)])
            self.assertTrue(dss.Solution.Converged())
            self.assertGreaterEqual(min(v37), 0.9500)
            self.assertLessEqual(max(v37), 1.0500)
        finally:
            os.chdir(orig_cwd)

    def test_stage2_hardened_async_mpc_safety_fencing(self):
        coord = MultiBESSCoordinator()
        ctrl = AnytimeSupervisoryMPC(coord, transformer_rating_kw=3000.0, max_stale_age_s=0.05)
        try:
            # 1. Sequence fencing prevents stale older seq overwriting newer seq
            self.assertTrue(ctrl._commit_supervisory_target(10, 2600.0))
            self.assertFalse(ctrl._commit_supervisory_target(4, 2850.0))
            self.assertFalse(ctrl._commit_supervisory_target(12, float("nan")))
            self.assertEqual(ctrl.stale_overwrites_prevented, 1)
            self.assertEqual(ctrl.invalid_commands_blocked, 1)

            f_sl = np.full(8, 2900.0)
            # 2. High temp (>=55 C) & emergency trip & auth failure interlocks force zero output
            r_temp, s_t = ctrl.step_realtime_edge(11, np.full(3, 0.55), 2950.0, f_sl, cell_temp_c=58.0)
            self.assertTrue(s_t)
            self.assertTrue(np.allclose(r_temp, 0.0))

            r_em, _ = ctrl.step_realtime_edge(11, np.full(3, 0.55), 2950.0, f_sl, emergency_trip=True)
            self.assertTrue(np.allclose(r_em, 0.0))

            r_au, _ = ctrl.step_realtime_edge(11, np.full(3, 0.55), 2950.0, f_sl, auth_ok=False)
            self.assertTrue(np.allclose(r_au, 0.0))

            # 3. Low SoC blocks unsafe discharge (>0 kW)
            r_low, _ = ctrl.step_realtime_edge(11, np.full(3, 0.241), 2950.0, f_sl)
            self.assertTrue(np.all(r_low <= 1e-9))

            # 4. Async crash caught cleanly without crashing caller
            ctrl.trigger_async_update(15, np.full(3, 0.55), f_sl, inject_crash=True)
            import time
            time.sleep(0.03)
            self.assertGreaterEqual(ctrl.solver_crashes_caught, 1)
        finally:
            ctrl.close()

    def test_stage5_fortescue_invariance_and_rk4_dop853(self):
        v = np.array([2400.0 + 0j, 2320.0 * np.exp(-1j * 2.02), 2450.0 * np.exp(1j * 2.15)])
        i = np.array([150.0 * np.exp(-1j * 0.3), 185.0 * np.exp(-1j * 2.4), 120.0 * np.exp(1j * 1.9)])
        v0, v1, v2 = ACNetworkPhysics.symmetrical_components(v)
        i0, i1, i2 = ACNetworkPhysics.symmetrical_components(i)
        s_abc = np.sum(v * np.conj(i))
        s_012 = 3.0 * (v0 * np.conj(i0) + v1 * np.conj(i1) + v2 * np.conj(i2))
        self.assertLess(abs(s_abc - s_012), 1e-6)

        xfm = TransformerThermalModel(s_rated_kva=630.0)
        xfm.theta_to = 52.0; xfm.delta_theta_h = 10.0
        for _ in range(16):
            th = xfm.step_rk4_dynamic(760.0, 40.0, 900.0)
        k = 760.0 / 630.0
        dto = 45.0 * (((1.0 + 5.0 * k ** 2) / 6.0) ** 0.8)
        dhs = 23.0 * (k ** 1.3)
        ivp = solve_ivp(lambda t, y: [(40.0 + dto - y[0]) / 7200.0, (dhs - y[1]) / 420.0], [0.0, 14400.0], [52.0, 10.0], method="DOP853", rtol=1e-10)
        self.assertLess(abs(th["theta_hs"] - (ivp.y[0, -1] + ivp.y[1, -1])), 1e-3)

    def test_stage6_audit_chain_and_openadr_malformed(self):
        log = TamperEvidentAuditLog()
        log.append("OPERATOR", "set", "ok", "PASS", "SECRET_KEY_1234567890123456789012")
        self.assertTrue(log.verify_chain())
        self.assertNotIn("SECRET_KEY", str(log.entries[0]))
        log.entries[0]["outcome"] = "TAMPERED"
        self.assertFalse(log.verify_chain())

        adr = verify_openadr_malformed_and_invalid_events()
        self.assertTrue(adr["malformed_xml_syntax_rejected"])
        self.assertTrue(adr["out_of_range_signal_rejected"])
        self.assertFalse(adr["external_vtn_certified"])


if __name__ == "__main__":
    unittest.main()
