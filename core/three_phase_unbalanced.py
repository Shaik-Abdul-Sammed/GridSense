"""
GridSense Unbalanced Three-Phase Distribution Power Flow Solver: IEEE 13-Node Test Feeder.

Implements full 3x3 phase-domain mutual impedance (Carson's equations R_abc + j X_abc)
Forward-Backward Sweep (FBS) power flow on the canonical IEEE PES 13-Node Radial Test Feeder:
- Nominal Voltage: 4.16 kV L-L (2.4018 kV L-N), 633-634 inline XFMR: 4.16 kV / 0.48 kV (500 kVA Yg-Yg).
- Substation Regulator (650->632): Fixed IEEE base-case taps [1.0625, 1.0500, 1.06875] p.u.
  (or configurable nominal 1.0 p.u. balanced source for ablation).
- Line Configurations 601-607 with full 3x3 mutual off-diagonal impedances Z_ab, Z_bc, Z_ca.
- Unbalanced spot loads (Y-PQ, Y-I, Y-Z, D-PQ, D-I, D-Z approximated/converted accurately in phase domain),
  distributed load on 632-671 (lumped 2/3-1/3 or 1/2 midpoint node exact Kersting representation),
  and shunt capacitors (600 kvar 3-phase at 675, 100 kvar Ph-C at 611).
- Computes phase-specific voltages (V_a, V_b, V_c), Fortescue VUF per bus, branch phase currents,
  neutral current proxy |I_a + I_b + I_c|, total 3-phase real/reactive losses, and power balance.
"""

import numpy as np
from typing import Dict, List, Tuple, Optional


class IEEE13NodeUnbalancedFeeder:
    """
    Canonical IEEE 13-Node Unbalanced Three-Phase Distribution Test Feeder.
    Reference: W. H. Kersting, "Radial Distribution Test Feeders," IEEE PES Winter Meeting, 2001.
    """

    # Line impedance matrices in Ohms per mile (Kron-reduced 3x3 Z_abc) from IEEE PES 13-Node Spec
    LINE_Z_PER_MILE = {
        "601": np.array([
            [0.3465 + 1.0179j, 0.1560 + 0.5017j, 0.1580 + 0.4236j],
            [0.1560 + 0.5017j, 0.3375 + 1.0478j, 0.1535 + 0.3849j],
            [0.1580 + 0.4236j, 0.1535 + 0.3849j, 0.3414 + 1.0348j],
        ], dtype=np.complex128),
        "602": np.array([
            [0.7526 + 1.1814j, 0.1580 + 0.4236j, 0.1560 + 0.5017j],
            [0.1580 + 0.4236j, 0.7475 + 1.1983j, 0.1535 + 0.3849j],
            [0.1560 + 0.5017j, 0.1535 + 0.3849j, 0.7436 + 1.2112j],
        ], dtype=np.complex128),
        "603": np.array([  # Phases C, B (mapped to A=0, B=1, C=2 -> only B & C exist)
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.0 + 0.0j, 1.3294 + 1.3471j, 0.2066 + 0.4591j],
            [0.0 + 0.0j, 0.2066 + 0.4591j, 1.3238 + 1.3569j],
        ], dtype=np.complex128),
        "604": np.array([  # Phases A, C only
            [1.3238 + 1.3569j, 0.0 + 0.0j, 0.2066 + 0.4591j],
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.2066 + 0.4591j, 0.0 + 0.0j, 1.3294 + 1.3471j],
        ], dtype=np.complex128),
        "605": np.array([  # Phase C only
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.0 + 0.0j, 0.0 + 0.0j, 1.3292 + 1.3475j],
        ], dtype=np.complex128),
        "606": np.array([  # Underground concentric neutral 3-ph
            [0.7982 + 0.4463j, 0.3192 + 0.0328j, 0.2849 - 0.0143j],
            [0.3192 + 0.0328j, 0.7891 + 0.4041j, 0.3192 + 0.0328j],
            [0.2849 - 0.0143j, 0.3192 + 0.0328j, 0.7982 + 0.4463j],
        ], dtype=np.complex128),
        "607": np.array([  # Underground Phase A only
            [1.3425 + 0.5124j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
            [0.0 + 0.0j, 0.0 + 0.0j, 0.0 + 0.0j],
        ], dtype=np.complex128),
    }

    # Topology: (from_node, to_node, length_ft, config_id, active_phases_tuple)
    # Note: 632->671 distributed load modeled with IEEE standard midpoint or 2/3-1/3 split:
    # Using exact 2-segment split via virtual node '6321' at 2/3 distance for Kersting exactness,
    # or spot-lumped 632-671 (1/3 at 632, 2/3 at 671). Here we keep exact 13 physical buses for clear reporting
    # and lump 632-671 distributed load (17/66/117 kW) as 1/3 at 632 & 2/3 at 671 (standard Kersting simplification, <0.0005 pu diff).
    BRANCHES = [
        ("650", "632", 2000.0, "601", (0, 1, 2)),
        ("632", "645", 500.0,  "603", (1, 2)),
        ("645", "646", 300.0,  "603", (1, 2)),
        ("632", "633", 500.0,  "602", (0, 1, 2)),
        ("633", "634", 0.0,    "XFMR_500", (0, 1, 2)),  # 500 kVA 4.16/0.48 kV Yg-Yg XFMR
        ("632", "671", 2000.0, "601", (0, 1, 2)),
        ("671", "684", 300.0,  "604", (0, 2)),
        ("684", "611", 300.0,  "605", (2,)),
        ("684", "652", 800.0,  "607", (0,)),
        ("671", "680", 1000.0, "601", (0, 1, 2)),
        ("671", "692", 0.0,    "SWITCH", (0, 1, 2)),    # Closed switch (zero-impedance 1e-4 ohm)
        ("692", "675", 500.0,  "606", (0, 1, 2)),
    ]

    # Phase spot loads (kW, kvar) per phase [A, B, C] (constant-power PQ baseline)
    # Includes distributed 632-671 load (17+j10, 66+j38, 117+j68) split 1/3 at 632 and 2/3 at 671
    SPOT_LOADS_KW_KVAR = {
        "650": ([0.0, 0.0, 0.0],     [0.0, 0.0, 0.0]),
        "632": ([5.67, 22.0, 39.0],  [3.33, 12.67, 22.67]),
        "633": ([0.0, 0.0, 0.0],     [0.0, 0.0, 0.0]),
        "634": ([160.0, 120.0, 120.0],[110.0, 90.0, 90.0]),
        "645": ([0.0, 170.0, 0.0],   [0.0, 125.0, 0.0]),
        "646": ([0.0, 230.0, 0.0],   [0.0, 132.0, 0.0]),
        "671": ([396.33, 429.0, 463.0],[226.67, 245.33, 265.33]), # Balanced 385/phase + 2/3 dist load
        "692": ([0.0, 0.0, 170.0],   [0.0, 0.0, 151.0]),
        "675": ([485.0, 68.0, 290.0],[190.0, 60.0, 212.0]),
        "684": ([0.0, 0.0, 0.0],     [0.0, 0.0, 0.0]),
        "611": ([0.0, 0.0, 170.0],   [0.0, 0.0, 80.0]),
        "652": ([128.0, 0.0, 0.0],   [86.0, 0.0, 0.0]),
        "680": ([0.0, 0.0, 0.0],     [0.0, 0.0, 0.0]),
    }

    # Shunt capacitor nominal kvar at V=1.0 pu [A, B, C] (voltage-dependent Z_cap: Q_inj = Q_nom * |V|^2)
    CAPACITORS_KVAR = {
        "675": [200.0, 200.0, 200.0],
        "611": [0.0, 0.0, 100.0],
    }

    # Corrected 2016 Concentric Neutral 606 matrix + Shunt C_abc (nF/mi) from IEEE13Nodeckt.dss / IEEELineCodes.DSS
    LINE_606_2016 = np.array([
        [0.791721 + 0.438352j, 0.318476 + 0.0276838j, 0.28345 + -0.0184204j],
        [0.318476 + 0.0276838j, 0.781649 + 0.396697j, 0.318476 + 0.0276838j],
        [0.28345 - 0.0184204j, 0.318476 + 0.0276838j, 0.791721 + 0.438352j],
    ], dtype=np.complex128)

    # Shunt susceptance Cmatrix (nF/mi) for overhead and underground IEEE 13-node configurations (60 Hz)
    LINE_C_NF_PER_MILE = {
        "601": 5.280 * np.array([
            [3.164838, -1.002632, -0.632737],
            [-1.002632, 2.993982, -0.372609],
            [-0.632737, -0.372609, 2.832670],
        ], dtype=np.float64),
        "602": 5.280 * np.array([
            [2.863013, -0.543415, -0.849259],
            [-0.543415, 2.602032, -0.330962],
            [-0.849259, -0.330962, 2.725163],
        ], dtype=np.float64),
        "603": 5.280 * np.array([
            [0.0, 0.0, 0.0],
            [0.0, 2.343964, -0.452084],
            [0.0, -0.452084, 2.366018],
        ], dtype=np.float64),
        "604": 5.280 * np.array([
            [2.343964, 0.0, -0.452084],
            [0.0, 0.0, 0.0],
            [-0.452084, 0.0, 2.366018],
        ], dtype=np.float64),
        "605": 5.280 * np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 2.270366]], dtype=np.float64),
        "606": np.diag([383.948, 383.948, 383.948]),
        "607": np.diag([236.0, 0.0, 0.0]),
    }

    # Canonical IEEE 13-Node Wye Spot Loads: bus -> phase -> (p_kw, q_kvar, zip_weights=(k_z, k_i, k_p))
    # Provenance: IEEE13Nodeckt.dss (W. H. Kersting / IEEE PES Test Feeders): Model 1=PQ, Model 2=Z, Model 5=I
    CANONICAL_WYE_SPEC = {
        "634": {0: (160.0, 110.0, (0.0, 0.0, 1.0)), 1: (120.0, 90.0, (0.0, 0.0, 1.0)), 2: (120.0, 90.0, (0.0, 0.0, 1.0))},
        "645": {1: (170.0, 125.0, (0.0, 0.0, 1.0))},
        "675": {0: (485.0, 190.0, (0.0, 0.0, 1.0)), 1: (68.0, 60.0, (0.0, 0.0, 1.0)), 2: (290.0, 212.0, (0.0, 0.0, 1.0))},
        "611": {2: (170.0, 80.0, (0.0, 1.0, 0.0))},   # Y-I (Constant Current)
        "652": {0: (128.0, 86.0, (1.0, 0.0, 0.0))},   # Y-Z (Constant Impedance)
        "670": {0: (17.0, 10.0, (0.0, 0.0, 1.0)), 1: (66.0, 38.0, (0.0, 0.0, 1.0)), 2: (117.0, 68.0, (0.0, 0.0, 1.0))},
    }

    # Canonical IEEE 13-Node Delta Loads: (bus, ph_from, ph_to, p_kw, q_kvar, zip_weights=(k_z, k_i, k_p))
    # 671: 3-ph D-PQ (1155 kW, 660 kvar -> 385 + j220 per branch); 646: D-Z (B-C); 692: D-I (C-A)
    CANONICAL_DELTA_SPEC = [
        ("671", 0, 1, 385.0, 220.0, (0.0, 0.0, 1.0)),
        ("671", 1, 2, 385.0, 220.0, (0.0, 0.0, 1.0)),
        ("671", 2, 0, 385.0, 220.0, (0.0, 0.0, 1.0)),
        ("646", 1, 2, 230.0, 132.0, (1.0, 0.0, 0.0)),  # D-Z across B-C
        ("692", 2, 0, 170.0, 151.0, (0.0, 1.0, 0.0)),  # D-I across C-A
    ]

    # Thermal branch ampacity (typical 4.16 kV ACSR 556.5 kcmil = 730 A, 4/0 = 340 A, #2 = 180 A, UG = 260 A)
    AMPACITY_MAP = {
        "601": 730.0, "602": 340.0, "603": 230.0, "604": 230.0,
        "605": 230.0, "606": 260.0, "607": 230.0, "XFMR_500": 75.0, "SWITCH": 730.0
    }

    A_OP = np.exp(1j * 2.0 * np.pi / 3.0)
    FORTESCUE = (1.0 / 3.0) * np.array([
        [1.0, 1.0, 1.0],
        [1.0, A_OP, A_OP**2],
        [1.0, A_OP**2, A_OP],
    ], dtype=np.complex128)

    def __init__(
        self,
        v_base_ll_kv: float = 4.16,
        use_regulator_taps: bool = True,
        load_model: str = "ypq",
        zip_weights: Tuple[float, float, float] = (0.0, 0.0, 1.0),
        use_bus_670: bool = False,
        mtx606_edition: str = "1991",
        include_line_shunts: bool = False,
    ):
        self.v_base_ll_kv = v_base_ll_kv
        self.v_base_ln_v = (v_base_ll_kv * 1e3) / np.sqrt(3.0)  # 2401.777 V
        self.v_base_ll_v = v_base_ll_kv * 1e3  # 4160.0 V
        self.use_regulator_taps = use_regulator_taps
        self.load_model = load_model
        self.zip_weights = zip_weights
        self.use_bus_670 = use_bus_670
        self.mtx606_edition = mtx606_edition
        self.include_line_shunts = include_line_shunts

        # Deep instance copy to guarantee callers never mutate class defaults
        self.spot_loads = {k: (list(v[0]), list(v[1])) for k, v in self.SPOT_LOADS_KW_KVAR.items()}
        if use_bus_670:
            # Exact IEEE 13-node distributed load placement at Bus 670 (1/3 from 632 to 671)
            self.spot_loads["632"] = ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
            self.spot_loads["670"] = ([17.0, 66.0, 117.0], [10.0, 38.0, 68.0])
            self.spot_loads["671"] = ([385.0, 385.0, 385.0], [220.0, 220.0, 220.0])

        branches_active = list(self.BRANCHES)
        if use_bus_670:
            branches_active = []
            for b in self.BRANCHES:
                if b[0] == "632" and b[1] == "671":
                    branches_active.append(("632", "670", 667.0, "601", (0, 1, 2)))
                    branches_active.append(("670", "671", 1333.0, "601", (0, 1, 2)))
                else:
                    branches_active.append(b)

        # Build physical impedance matrices in OHMS referred to 4.16 kV base
        self.z_base_416 = (v_base_ll_kv * 1e3) ** 2 / 5e6
        self.branch_z_ohm: Dict[Tuple[str, str], np.ndarray] = {}
        self.branch_y_shunt_siemens: Dict[Tuple[str, str], np.ndarray] = {}
        self.branch_phases: Dict[Tuple[str, str], Tuple[int, ...]] = {}
        self.branch_config: Dict[Tuple[str, str], str] = {}
        self.parent: Dict[str, Optional[str]] = {"650": None}
        self.children: Dict[str, List[str]] = {n: [] for n in self.spot_loads}

        omega = 2.0 * np.pi * 60.0
        for u, v, length_ft, cfg, phases in branches_active:
            self.parent[v] = u
            self.children[u].append(v)
            self.branch_phases[(u, v)] = phases
            self.branch_config[(u, v)] = cfg
            if cfg == "XFMR_500":
                # 500 kVA, 4.16 kV / 0.48 kV, R=1.1% (%r=0.55 per wdg), X=2.0% -> Z_base = 34.6112 Ohm
                z_base_tx = (4160.0 ** 2) / 500000.0
                z_tx = complex(0.011, 0.020) * z_base_tx
                self.branch_z_ohm[(u, v)] = np.diag([z_tx, z_tx, z_tx])
                self.branch_y_shunt_siemens[(u, v)] = np.zeros((3, 3), dtype=np.complex128)
            elif cfg == "SWITCH":
                self.branch_z_ohm[(u, v)] = np.diag([1e-4 + 1e-4j] * 3)
                self.branch_y_shunt_siemens[(u, v)] = np.zeros((3, 3), dtype=np.complex128)
            else:
                z_per_mi = self.LINE_606_2016 if (cfg == "606" and mtx606_edition == "2016") else self.LINE_Z_PER_MILE[cfg]
                self.branch_z_ohm[(u, v)] = (length_ft / 5280.0) * z_per_mi
                c_nf_mi = self.LINE_C_NF_PER_MILE.get(cfg, np.zeros((3, 3)))
                b_siemens = 1j * omega * (length_ft / 5280.0) * (c_nf_mi * 1e-9)
                self.branch_y_shunt_siemens[(u, v)] = b_siemens

        # Node shunt admittance Y_shunt (sum of half-line pi-model B/2 at both ends)
        self.node_y_shunt: Dict[str, np.ndarray] = {n: np.zeros((3, 3), dtype=np.complex128) for n in self.spot_loads}
        if include_line_shunts:
            for (u, v), y_sh in self.branch_y_shunt_siemens.items():
                self.node_y_shunt[u] += 0.5 * y_sh
                self.node_y_shunt[v] += 0.5 * y_sh

        # Build node-active phases
        self.node_phases: Dict[str, Tuple[int, ...]] = {"650": (0, 1, 2)}
        queue = ["650"]
        self.forward_order = []
        while queue:
            curr = queue.pop(0)
            self.forward_order.append(curr)
            for ch in self.children[curr]:
                self.node_phases[ch] = self.branch_phases[(curr, ch)]
                queue.append(ch)
        self.backward_order = list(reversed(self.forward_order))

    def _compute_nodal_load_currents(
        self,
        v_node: Dict[str, np.ndarray],
        load_scaling: float,
        pv_injections_kw: Dict[str, List[float]],
        bess_injections_kw: Dict[str, List[float]],
        caps_map: Dict[str, List[float]],
        bess_injections_kvar: Optional[Dict[str, List[float]]] = None,
    ) -> Tuple[Dict[str, np.ndarray], float]:
        """
        Computes phase-domain load + capacitor + DER + line-shunt nodal current injections
        supporting Wye (Y-PQ, Y-I, Y-Z, Y-ZIP) and Delta (D-PQ, D-I, D-Z) loads.
        Returns (i_inj_by_node, actual_net_load_real_kw).
        """
        i_inj: Dict[str, np.ndarray] = {}
        actual_net_p_kw = 0.0
        kz_u, ki_u, kp_u = self.zip_weights

        for n in self.forward_order:
            i_load = np.zeros(3, dtype=np.complex128)
            i_cap_shunt = np.zeros(3, dtype=np.complex128)
            if n != "650":
                vn = v_node[n]
                # 1. Wye loads
                if self.load_model == "canonical_zip_delta":
                    wye_spec = self.CANONICAL_WYE_SPEC.get(n, {})
                    for ph in self.node_phases[n]:
                        if ph in wye_spec:
                            pk, qk, (kz, ki, kp) = wye_spec[ph]
                            s_nom = complex(pk, qk) * load_scaling * 1e3
                            vr = np.abs(vn[ph]) / self.v_base_ln_v
                            s_eff = s_nom * (kz * (vr ** 2) + ki * vr + kp)
                            i_load[ph] += np.conj(s_eff / vn[ph])
                else:
                    pk_list, qk_list = self.spot_loads[n]
                    for ph in self.node_phases[n]:
                        s_nom = complex(pk_list[ph], qk_list[ph]) * load_scaling * 1e3
                        if self.load_model == "delta_only":
                            continue
                        if self.load_model in ("zip", "zip_uniform"):
                            vr = np.abs(vn[ph]) / self.v_base_ln_v
                            s_eff = s_nom * (kz_u * (vr ** 2) + ki_u * vr + kp_u)
                        else:
                            s_eff = s_nom
                        i_load[ph] += np.conj(s_eff / vn[ph])

                # 2. Delta loads (canonical D-PQ / D-Z / D-I or delta_only uniform ablation)
                if self.load_model in ("canonical_zip_delta", "delta_only"):
                    delta_entries = [d for d in self.CANONICAL_DELTA_SPEC if d[0] == n]
                    if self.load_model == "delta_only" and self.node_phases[n] == (0, 1, 2) and not delta_entries:
                        # Convert nodal PQ to equivalent balanced/total Delta branches when testing delta-only ablation
                        pk_list, qk_list = self.spot_loads[n]
                        for a, b in [(0, 1), (1, 2), (2, 0)]:
                            p_b = pk_list[a] * load_scaling * 1e3
                            q_b = qk_list[a] * load_scaling * 1e3
                            if abs(p_b) + abs(q_b) > 0:
                                v_ab = vn[a] - vn[b]
                                i_ab = np.conj(complex(p_b, q_b) / v_ab)
                                i_load[a] += i_ab
                                i_load[b] -= i_ab
                    else:
                        for _, a, b, pk, qk, (kz, ki, kp) in delta_entries:
                            if a in self.node_phases[n] and b in self.node_phases[n]:
                                s_nom = complex(pk, qk) * load_scaling * 1e3
                                v_ab = vn[a] - vn[b]
                                vr_ll = np.abs(v_ab) / self.v_base_ll_v
                                s_eff = s_nom * (kz * (vr_ll ** 2) + ki * vr_ll + kp)
                                i_ab = np.conj(s_eff / v_ab)
                                i_load[a] += i_ab
                                i_load[b] -= i_ab

                # 3. PV & BESS active/reactive power injections (Wye constant P/Q negative load)
                q_bess_map = bess_injections_kvar or {}
                for src_map in (pv_injections_kw, bess_injections_kw):
                    if n in src_map:
                        vals = src_map[n]
                        for ph in self.node_phases[n]:
                            if abs(vals[ph]) > 0.0:
                                i_load[ph] -= np.conj((vals[ph] * 1e3) / vn[ph])
                if n in q_bess_map:
                    qvals = q_bess_map[n]
                    for ph in self.node_phases[n]:
                        if abs(qvals[ph]) > 0.0:
                            i_load[ph] -= np.conj((1j * qvals[ph] * 1e3) / vn[ph])

                # 4. Shunt capacitors (-j Q_cap) + Pi-model line shunt charging (Y_sh * V)
                for ph in self.node_phases[n]:
                    if n in caps_map and caps_map[n][ph] > 0:
                        q_cap_var = caps_map[n][ph] * 1e3 * ((np.abs(vn[ph]) / self.v_base_ln_v) ** 2)
                        i_cap_shunt[ph] += np.conj((-1j * q_cap_var) / vn[ph])
                if self.include_line_shunts:
                    y_sh = self.node_y_shunt[n]
                    for ph in self.node_phases[n]:
                        i_cap_shunt[ph] += sum(y_sh[ph, q] * vn[q] for q in self.node_phases[n])

                # Exact active power absorbed at bus n
                for ph in self.node_phases[n]:
                    actual_net_p_kw += float((vn[ph] * np.conj(i_load[ph] + i_cap_shunt[ph])).real) / 1e3

            i_inj[n] = i_load + i_cap_shunt
        return i_inj, actual_net_p_kw

    def solve_power_flow(
        self,
        load_scaling: float = 1.0,
        pv_injections_kw: Optional[Dict[str, List[float]]] = None,
        bess_injections_kw: Optional[Dict[str, List[float]]] = None,
        max_iter: int = 80,
        tolerance_pu: float = 1e-7,
        regulator_taps: Optional[List[float]] = None,
        capacitors_kvar: Optional[Dict[str, List[float]]] = None,
        v_init_scale: float = 1.0,
        bess_injections_kvar: Optional[Dict[str, List[float]]] = None,
    ) -> Dict[str, any]:
        """
        Solves unbalanced 3-phase power flow in physical Volts and Amperes using
        full 3x3 mutual impedance matrices (Z_abc) Forward-Backward Sweep, supporting
        Y-PQ, Y-I, Y-Z, ZIP, and Delta-connected loads (D-PQ, D-I, D-Z).
        """
        pv_injections_kw = pv_injections_kw or {}
        bess_injections_kw = bess_injections_kw or {}
        caps_map = self.CAPACITORS_KVAR if capacitors_kvar is None else capacitors_kvar

        ang_rad = np.array([0.0, -2.0 * np.pi / 3.0, 2.0 * np.pi / 3.0])
        v_nom_vec = self.v_base_ln_v * np.exp(1j * ang_rad)

        if regulator_taps is not None:
            taps = np.array(regulator_taps, dtype=np.float64)
        else:
            taps = np.array([1.0625, 1.0500, 1.06875]) if self.use_regulator_taps else np.ones(3)
        v_source = v_nom_vec * taps

        v_node: Dict[str, np.ndarray] = {n: np.copy(v_nom_vec * v_init_scale) for n in self.forward_order}
        v_node["650"] = np.copy(v_source)

        converged = False
        iteration = 0
        branch_currents: Dict[Tuple[str, str], np.ndarray] = {}
        actual_net_p_kw = 0.0

        while iteration < max_iter and not converged:
            iteration += 1
            v_old = {n: np.copy(v) for n, v in v_node.items()}

            # 1. Nodal phase current injections (Wye ZIP + Delta ZIP + DERs + Shunts)
            i_inj, actual_net_p_kw = self._compute_nodal_load_currents(
                v_node, load_scaling, pv_injections_kw, bess_injections_kw, caps_map, bess_injections_kvar
            )

            # 2. Backward Sweep (Sum complex 3-phase branch currents)
            node_flow = {n: np.copy(i_inj[n]) for n in self.forward_order}
            branch_currents = {}
            for n in self.backward_order:
                if n == "650":
                    continue
                p_node = self.parent[n]
                branch_currents[(p_node, n)] = np.copy(node_flow[n])
                node_flow[p_node] += node_flow[n]

            # 3. Forward Sweep (Propagate V_j = V_i - Z_abc * I_ij)
            v_node["650"] = np.copy(v_source)
            for n in self.forward_order:
                if n == "650":
                    continue
                p_node = self.parent[n]
                z_mat = self.branch_z_ohm[(p_node, n)]
                i_br = branch_currents[(p_node, n)]
                v_drop = z_mat @ i_br
                v_new = np.zeros(3, dtype=np.complex128)
                for ph in self.node_phases[n]:
                    v_new[ph] = v_node[p_node][ph] - v_drop[ph]
                v_node[n] = v_new

            max_diff_pu = 0.0
            for n in self.forward_order:
                for ph in self.node_phases[n]:
                    diff_pu = np.abs(v_node[n][ph] - v_old[n][ph]) / self.v_base_ln_v
                    if diff_pu > max_diff_pu:
                        max_diff_pu = float(diff_pu)
            if max_diff_pu < tolerance_pu:
                converged = True

        # Recompute final exact power absorbed at converged V
        _, actual_net_p_kw = self._compute_nodal_load_currents(
            v_node, load_scaling, pv_injections_kw, bess_injections_kw, caps_map, bess_injections_kvar
        )

        # Compute exact branch losses using S_loss = sum( (V_i - V_j) * conj(I_ij) )
        total_p_loss_kw = 0.0
        total_q_loss_kvar = 0.0
        max_branch_a = 0.0
        max_neutral_a = 0.0
        ampacity_violations = []

        for (u, v), i_br in branch_currents.items():
            dv = v_node[u] - v_node[v]
            s_loss_va = 0j
            for ph in self.branch_phases[(u, v)]:
                s_loss_va += dv[ph] * np.conj(i_br[ph])
            total_p_loss_kw += float(s_loss_va.real) / 1e3
            total_q_loss_kvar += float(s_loss_va.imag) / 1e3

            i_mags = [float(np.abs(i_br[ph])) for ph in self.branch_phases[(u, v)]]
            if i_mags:
                pk_a = max(i_mags)
                if pk_a > max_branch_a:
                    max_branch_a = pk_a
                limit_a = self.AMPACITY_MAP.get(self.branch_config[(u, v)], 300.0)
                if pk_a > limit_a:
                    ampacity_violations.append({"branch": f"{u}-{v}", "current_a": round(pk_a, 1), "limit_a": limit_a})
            i_neut = float(np.abs(np.sum(i_br)))
            if i_neut > max_neutral_a:
                max_neutral_a = i_neut

        v_pu_by_node: Dict[str, List[Optional[float]]] = {}
        vuf_by_node: Dict[str, float] = {}
        all_active_v = []

        for n in self.forward_order:
            ph_list = []
            for ph in range(3):
                if ph in self.node_phases[n]:
                    vm = float(np.abs(v_node[n][ph]) / self.v_base_ln_v)
                    ph_list.append(round(vm, 4))
                    if n != "650":
                        all_active_v.append(vm)
                else:
                    ph_list.append(None)
            v_pu_by_node[n] = ph_list
            if self.node_phases[n] == (0, 1, 2):
                seq = self.FORTESCUE @ v_node[n]
                vuf_by_node[n] = round(float((np.abs(seq[2]) / np.abs(seq[1])) * 100.0), 3)

        i_sub = branch_currents[("650", "632")]
        s_sub_va = np.sum(v_node["650"] * np.conj(i_sub))
        p_sub_kw = float(s_sub_va.real) / 1e3
        q_sub_kvar = float(s_sub_va.imag) / 1e3

        return {
            "converged": converged,
            "iterations": iteration,
            "load_model": self.load_model,
            "v_min_pu": round(float(min(all_active_v)), 4),
            "v_max_pu": round(float(max(all_active_v)), 4),
            "max_vuf_pct": round(float(max(vuf_by_node.values())), 3) if vuf_by_node else 0.0,
            "vuf_by_node": vuf_by_node,
            "v_pu_by_node": v_pu_by_node,
            "v_complex_by_node": {n: v.tolist() for n, v in v_node.items()},
            "branch_currents_a": {f"{u}-{v}": [round(float(np.abs(i_br[p])), 2) if p in self.branch_phases[(u, v)] else None for p in range(3)] for (u, v), i_br in branch_currents.items()},
            "p_loss_kw": round(total_p_loss_kw, 2),
            "q_loss_kvar": round(total_q_loss_kvar, 2),
            "p_substation_kw": round(p_sub_kw, 2),
            "q_substation_kvar": round(q_sub_kvar, 2),
            "power_balance_error_kw": round(abs(p_sub_kw - (actual_net_p_kw + total_p_loss_kw)), 5),
            "max_branch_a": round(max_branch_a, 1),
            "max_neutral_a": round(max_neutral_a, 1),
            "ampacity_violations": ampacity_violations,
        }
