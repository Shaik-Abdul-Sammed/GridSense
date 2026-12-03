"""
GridSense Comprehensive Verification Test Suite.

Validates:
1. Symmetrical Component Transformation & IUF/VUF metrics.
2. AC Complex Apparent Power & Power Factor relationships (S^2 = P^2 + Q^2).
3. Line Voltage scaling (V_LL vs V_LN).
4. Transformer Thermal Dynamic Modeling (IEC 60076-7 RK4 integration, time-constants, Arrhenius aging).
5. BESS SoC continuous evolution, asymmetric efficiencies (eta_ch=0.95, eta_dis=0.94), non-simultaneity (P_ch * P_dis = 0).
6. 5-Mode Comparative Ablation reproducibility.
7. Modbus TCP Big-Endian binary encoding/decoding and HMAC-SHA256 nonce validation.
8. Latency and deterministic sub-second execution.
"""

import unittest
import numpy as np
import time

from core.physics_engine import ACNetworkPhysics, TransformerThermalModel
from core.bess_controller import BESSController, AblationBenchmark
from core.bess_optimizer import build_causal_netload_forecast, MultiBESSCoordinator
from core.battery_thermal_validation import LiteratureBatteryAgingModel
from core.openadr_interop import verify_openleadr_schema_and_xmldsig
from core.modbus_security import (
    ModbusTCPCodec, HMACAuthenticator, verify_tls13_modbus_transport,
    verify_tls_downgrade_and_cert_rejection, verify_mtls_expired_and_revocation,
    load_hmac_key_fail_closed
)


class TestACNetworkPhysics(unittest.TestCase):

    def test_symmetrical_components_balanced(self):
        # Balanced 3-phase positive sequence phasors: V_A = 230∠0°, V_B = 230∠-120°, V_C = 230∠+120°
        v_a = 230.0 + 0j
        v_b = 230.0 * np.exp(-1j * 2.0 * np.pi / 3.0)
        v_c = 230.0 * np.exp(1j * 2.0 * np.pi / 3.0)
        phasors = np.array([v_a, v_b, v_c])

        v0, v1, v2 = ACNetworkPhysics.symmetrical_components(phasors)
        self.assertAlmostEqual(abs(v0), 0.0, places=3)
        self.assertAlmostEqual(abs(v1), 230.0, places=3)
        self.assertAlmostEqual(abs(v2), 0.0, places=3)

        vuf = ACNetworkPhysics.voltage_unbalance_factor(phasors)
        self.assertAlmostEqual(vuf, 0.0, places=3)

    def test_symmetrical_components_unbalanced(self):
        # Unbalanced current phasors with significant negative sequence
        i_a = 150.0 + 0j
        i_b = 80.0 * np.exp(-1j * 2.0 * np.pi / 3.0)
        i_c = 50.0 * np.exp(1j * 2.0 * np.pi / 3.0)
        phasors = np.array([i_a, i_b, i_c])

        i0, i1, i2 = ACNetworkPhysics.symmetrical_components(phasors)
        iuf = ACNetworkPhysics.current_unbalance_factor(phasors)
        self.assertGreater(abs(i2), 10.0)
        self.assertGreater(iuf, 15.0)  # Distinct current unbalance

    def test_line_voltage_scaling(self):
        # 400V Line-to-line should yield 230.94V phase-to-neutral
        v_ll = np.array([400.0, 400.0, 400.0])
        i_rms = np.array([100.0, 100.0, 100.0])
        res = ACNetworkPhysics.calculate_phase_powers(v_ll, i_rms, v_line_to_line=True)
        self.assertAlmostEqual(res["v_ln_mean"], 400.0 / np.sqrt(3.0), places=2)
        # S_total = sqrt(3) * V_LL * I_L = sqrt(3) * 400 * 100 ≈ 69,282 VA
        self.assertAlmostEqual(res["s_total_va"], np.sqrt(3.0) * 400.0 * 100.0, places=1)


class TestTransformerThermalModel(unittest.TestCase):

    def setUp(self):
        self.model = TransformerThermalModel(
            s_rated_kva=630.0,
            tau_oil_min=120.0,
            tau_winding_min=7.0
        )

    def test_rated_steady_state(self):
        # At K=1.0 and theta_amb=30°C:
        # delta_theta_to = 45K, delta_theta_hs = 23K => theta_hs = 30 + 45 + 23 = 98°C
        # At 98°C, relative aging V should be exactly 2^((98-98)/6) = 1.00
        res = self.model.calculate_instantaneous_hotspot(s_actual_kva=630.0, theta_amb=30.0)
        self.assertAlmostEqual(res["load_factor_k"], 1.0, places=3)
        self.assertAlmostEqual(res["delta_theta_to"], 45.0, places=1)
        self.assertAlmostEqual(res["delta_theta_h"], 23.0, places=1)
        self.assertAlmostEqual(res["theta_hs"], 98.0, places=1)
        self.assertAlmostEqual(res["relative_aging_rate_v"], 1.0, places=2)

    def test_thermal_overload_aging(self):
        # At 130% load (K=1.3), theta_hs exceeds 115°C, V >> 1.0
        res = self.model.calculate_instantaneous_hotspot(s_actual_kva=630.0 * 1.3, theta_amb=35.0)
        self.assertGreater(res["theta_hs"], 115.0)
        self.assertGreater(res["relative_aging_rate_v"], 6.0)

    def test_rk4_dynamic_integration(self):
        # Simulate 1 hour (3600s) step under rated load
        res = self.model.step_rk4_dynamic(s_actual_kva=630.0, theta_amb=30.0, dt_seconds=3600.0)
        self.assertGreater(res["theta_to"], 30.0)
        self.assertGreater(res["theta_hs"], res["theta_to"])
        self.assertGreater(res["cumulative_lol_hours"], 0.0)


class TestBESSController(unittest.TestCase):

    def setUp(self):
        self.bess = BESSController(
            e_rated_kwh=1200.0,
            p_max_kw=500.0,
            eta_ch=0.95,
            eta_dis=0.94,
            soc_min=0.15,
            soc_max=0.90,
            initial_soc=0.50
        )

    def test_charge_discharge_efficiency(self):
        # Charge 100 kW for 1 hour (3600s)
        # delta_energy = 0.95 * 100 * 1 = 95 kWh
        # delta_soc = 95 / 1200 ≈ 0.07917
        soc_after_ch = self.bess.update_soc(p_ch_kw=100.0, p_dis_kw=0.0, dt_seconds=3600.0)
        self.assertAlmostEqual(soc_after_ch, 0.50 + (95.0 / 1200.0), places=4)

        # Discharge 100 kW for 1 hour (3600s)
        # delta_energy = - (1 / 0.94) * 100 * 1 ≈ -106.38 kWh
        # delta_soc = -106.38 / 1200 ≈ -0.08865
        soc_after_dis = self.bess.update_soc(p_ch_kw=0.0, p_dis_kw=100.0, dt_seconds=3600.0)
        expected_soc = (0.50 + (95.0 / 1200.0)) - ((100.0 / 0.94) / 1200.0)
        self.assertAlmostEqual(soc_after_dis, expected_soc, places=4)

    def test_non_simultaneity_assertion(self):
        # Enforces P_ch * P_dis == 0
        with self.assertRaises(ValueError):
            self.bess.update_soc(p_ch_kw=50.0, p_dis_kw=50.0, dt_seconds=1.0)

    def test_5_mode_ablation_consistency(self):
        # Generate synthetic 24-hour profile (96 steps, 15-min each)
        time_steps = 96
        hours = np.linspace(0, 24, time_steps)
        demand = 350.0 + 200.0 * np.sin(np.pi * (hours - 6) / 12).clip(min=0) + 150.0 * np.sin(np.pi * (hours - 17) / 5).clip(min=0)
        pv = 300.0 * np.sin(np.pi * (hours - 6) / 12).clip(min=0)

        results = AblationBenchmark.run_5_modes(demand, pv, p_transformer_rated_kw=600.0, dt_seconds=900.0)
        self.assertIn("Mode 0 (Uncontrolled)", results)
        self.assertIn("Mode 4 (GridSense Full)", results)

        # Mode 4 should achieve lower peak demand than Mode 0
        self.assertLess(
            results["Mode 4 (GridSense Full)"]["peak_demand_kw"],
            results["Mode 0 (Uncontrolled)"]["peak_demand_kw"]
        )


class TestModbusSecurity(unittest.TestCase):

    def test_modbus_codec_roundtrip(self):
        original = {
            "p_grid_kw": 435.5,
            "p_bess_net_kw": -120.5,
            "soc": 0.654,
            "theta_hs": 87.2,
            "iuf_pct": 2.35,
            "theta_to": 61.4,
            "s_total_kva": 460.0,
            "power_factor": 0.950
        }
        raw_bytes = ModbusTCPCodec.encode_registers(original)
        self.assertEqual(len(raw_bytes), 16)

        decoded = ModbusTCPCodec.decode_registers(raw_bytes)
        self.assertAlmostEqual(decoded["p_grid_kw"], original["p_grid_kw"], places=1)
        self.assertAlmostEqual(decoded["p_bess_net_kw"], original["p_bess_net_kw"], places=1)
        self.assertAlmostEqual(decoded["soc"], original["soc"], places=3)
        self.assertAlmostEqual(decoded["theta_hs"], original["theta_hs"], places=1)
        self.assertAlmostEqual(decoded["iuf_pct"], original["iuf_pct"], places=2)

    def test_hmac_replay_and_tampering(self):
        key = b"gridsense-secret-test-key-2026"
        auth = HMACAuthenticator(secret_key=key, tolerance_seconds=5.0)
        payload = b"telemetry_packet_12345"

        sig, ts = auth.sign_payload(payload)

        # Valid verification
        valid, msg = auth.verify_payload(payload, sig, ts, current_time=ts + 1.0)
        self.assertTrue(valid)
        self.assertEqual(msg, "Valid")

        # Replay attack detection (same payload and timestamp)
        valid_replay, msg_replay = auth.verify_payload(payload, sig, ts, current_time=ts + 2.0)
        self.assertFalse(valid_replay)
        self.assertIn("Replay", msg_replay)

        # Tampered payload
        tampered_payload = b"telemetry_packet_12346"
        valid_tamper, msg_tamper = auth.verify_payload(tampered_payload, sig, ts + 0.1, current_time=ts + 1.0)
        self.assertFalse(valid_tamper)
        self.assertIn("Cryptographic integrity failure", msg_tamper)

        # Stale timestamp
        valid_stale, msg_stale = auth.verify_payload(payload, sig, ts - 100.0, current_time=ts)
        self.assertFalse(valid_stale)
        self.assertIn("clock drift", msg_stale)

    def test_mbap_framing_and_security_vectors(self):
        data = {
            "p_grid_kw": 410.2, "p_bess_net_kw": 85.0, "soc": 0.72,
            "theta_hs": 82.4, "iuf_pct": 1.45, "theta_to": 58.1,
            "s_total_kva": 430.0, "power_factor": 0.954
        }
        adu = ModbusTCPCodec.build_mbap_write_frame(101, 1, 40001, data, func_code=0x10)
        tid, uid, addr, dec = ModbusTCPCodec.parse_mbap_write_frame(adu)
        self.assertEqual(tid, 101)
        self.assertEqual(uid, 1)
        self.assertEqual(addr, 40001)
        self.assertAlmostEqual(dec["soc"], 0.72, places=3)
        self.assertAlmostEqual(dec["power_factor"], 0.954, places=3)

        # Unauthorized Unit ID
        with self.assertRaises(PermissionError):
            ModbusTCPCodec.build_mbap_write_frame(102, 99, 40001, data)

        # Unauthorized Function Code
        with self.assertRaises(PermissionError):
            ModbusTCPCodec.build_mbap_write_frame(103, 1, 40001, data, func_code=0x06)

        # Malformed ADU truncation
        with self.assertRaises(ValueError):
            ModbusTCPCodec.parse_mbap_write_frame(adu[:-3])

        # Out-of-range SoC register
        bad_data = dict(data, soc=1.25)
        with self.assertRaises(ValueError):
            ModbusTCPCodec.encode_registers(bad_data, validate_ranges=True)

        # Dual-key rotation acceptance during grace window
        k_old = b"old-key-2026"
        k_new = b"new-key-2026"
        rot_auth = HMACAuthenticator(secret_key=k_old)
        sig_old, ts_old = rot_auth.sign_payload(adu)
        rot_auth.rotate_key(k_new)
        ok_rot, _ = rot_auth.verify_payload(adu, sig_old, ts_old, current_time=ts_old + 0.5)
        self.assertTrue(ok_rot)

        # TLS 1.3 encrypted loopback verification + TLS 1.2 downgrade & cert checks
        tls_res = verify_tls13_modbus_transport(adu + sig_old)
        self.assertEqual(tls_res["tls_version"], "TLSv1.3")
        self.assertTrue(tls_res["payload_match"])
        sec_checks = verify_tls_downgrade_and_cert_rejection()
        self.assertTrue(sec_checks["tls12_downgrade_rejected"])
        self.assertTrue(sec_checks["untrusted_cert_rejected"])

    def test_forecast_strict_causality_no_future_leakage(self):
        # Prove changing future realized load at t > 0 has ZERO effect on forecast computed at t = 0
        dem_a = np.full(96, 2500.0)
        pv_a = np.zeros(96)
        dem_b = np.copy(dem_a)
        dem_b[1:] = 9999.0 # Massive future shock at t >= 1
        f_a = build_causal_netload_forecast(dem_a, pv_a, horizon_steps=16, seed=42)
        f_b = build_causal_netload_forecast(dem_b, pv_a, horizon_steps=16, seed=42)
        np.testing.assert_allclose(f_a[0], f_b[0], atol=1e-9)

    def test_mtls_crl_and_openleadr_xmldsig(self):
        mtls = verify_mtls_expired_and_revocation()
        self.assertTrue(mtls["mtls_authorized_passed"])
        self.assertTrue(mtls["missing_client_cert_rejected"])
        self.assertTrue(mtls["revoked_serial_blocked"])
        self.assertTrue(mtls["expired_cert_rejected"])
        with self.assertRaises(EnvironmentError):
            load_hmac_key_fail_closed("UNSET_GRIDSENSE_TEST_KEY")
        oadr = verify_openleadr_schema_and_xmldsig()
        self.assertTrue(oadr["xmldsig_verified"])
        self.assertTrue(oadr["xmldsig_tamper_rejected"])

    def test_realtime_mpc_and_fallback_safety(self):
        hours = np.linspace(0, 24, 96)
        demand = 3715.0 * (0.55 + 0.35 * np.sin(np.pi * (hours - 5) / 14).clip(min=0) + 0.30 * np.exp(-((hours - 19.5) / 2.2) ** 2))
        pv = 2400.0 * np.sin(np.pi * (hours - 6) / 12).clip(min=0) ** 1.2
        rt = MultiBESSCoordinator().run_realtime_mpc_comparison(demand, pv, deadline_ms=20.0)
        self.assertGreater(rt["G. Fault-Injected Safe Fallback"]["fallback_activations"], 0)
        self.assertEqual(rt["F. Hierarchical Dual-Tier MPC"]["feasible_rate_pct"], 100.0)
        self.assertLess(rt["F. Hierarchical Dual-Tier MPC"]["p50_step_ms"], 5.0)

    def test_literature_battery_sensitivity(self):
        lit = LiteratureBatteryAgingModel()
        r_cold = lit.evaluate_degradation(4500.0, 1500.0, 0.80, 0.50, 0.50, 0.0, soh_pct=100.0)
        r_hot = lit.evaluate_degradation(4500.0, 1500.0, 0.80, 0.50, 0.50, 45.0, soh_pct=80.0)
        self.assertGreater(r_cold["r_int_pu"], 0.025)  # Arrhenius cold polarization
        self.assertGreater(r_hot["total_fade_pct"], r_cold["total_fade_pct"])


if __name__ == "__main__":
    unittest.main()
