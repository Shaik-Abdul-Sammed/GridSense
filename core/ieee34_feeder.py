"""
GridSense External Distribution Benchmark: Canonical IEEE 34-Node Unbalanced Feeder.

Reference Provenance:
- W. H. Kersting, "Radial Distribution Test Feeders," IEEE Trans. Power Systems / PES Spec (1991/2001).
- OpenDSS ieee34Mod1.dss & IEEELineCodes.DSS (EPRI / dss-extensions/electricdss-tst).

Physical Features Modeled:
- 24.9 kV nominal trunk + 4.16 kV sub-lateral via 500 kVA 24.9/4.16 kV Yg-Yg transformer (832 -> 888).
- Two inline 3-phase step-voltage regulator banks (814 -> 814r, 852 -> 852r) with per-phase taps.
- Full 3x3 mutual impedance R_abc + j X_abc AND 3x3 shunt admittance Y_shunt = j omega C_abc (line charging).
- Shunt capacitors C844 (300 kvar) and C848 (450 kvar).
- Complete IEEE 34-node spot and Mod-1 distributed Wye/Delta PQ/I/Z loads parsed/represented cleanly.
"""

import numpy as np
from typing import Dict, List, Tuple, Optional


class IEEE34NodeUnbalancedFeeder:
    """
    Canonical IEEE 34-Node Unbalanced Three-Phase Distribution Test Feeder (Mod 1).
    Operates natively in physical 24.9 kV equivalent phase Volts/Amperes with ideal
    per-phase regulator tap matrices and 4.16 kV sub-section reflection at 888-890.
    """

    # Line impedance matrices in Ohms per 1000 ft (kft) from IEEELineCodes.DSS (300-304)
    LINE_Z_PER_KFT = {
        "300": np.array([
            [0.253181818 + 0.252708333j, 0.039791667 + 0.109450758j, 0.040340909 + 0.094981061j],
            [0.039791667 + 0.109450758j, 0.250719697 + 0.256988636j, 0.039128788 + 0.086950758j],
            [0.040340909 + 0.094981061j, 0.039128788 + 0.086950758j, 0.251780303 + 0.255132576j],
        ], dtype=np.complex128),
        "301": np.array([
            [0.365530303 + 0.267329545j, 0.044071970 + 0.122007576j, 0.044678030 + 0.107784091j],
            [0.044071970 + 0.122007576j, 0.362821970 + 0.270473485j, 0.043333333 + 0.099204545j],
            [0.044678030 + 0.107784091j, 0.043333333 + 0.099204545j, 0.363996212 + 0.269109848j],
        ], dtype=np.complex128),
        "302_A": np.diag([0.530208 + 0.281345j, 0.0j, 0.0j]),
        "303_A": np.diag([0.530208 + 0.281345j, 0.0j, 0.0j]),
        "303_B": np.diag([0.0j, 0.530208 + 0.281345j, 0.0j]),
        "304_B": np.diag([0.0j, 0.363958 + 0.269167j, 0.0j]),
    }

    # Shunt capacitance in nF per 1000 ft (kft) from IEEELineCodes.DSS (60 Hz)
    LINE_C_NF_PER_KFT = {
        "300": np.array([
            [2.680150309, -0.769281006, -0.499507676],
            [-0.769281006, 2.561038100, -0.312072984],
            [-0.499507676, -0.312072984, 2.455590387],
        ], dtype=np.float64),
        "301": np.array([
            [2.572492163, -0.721605980, -0.472329395],
            [-0.721605980, 2.464381882, -0.298961096],
            [-0.472329395, -0.298961096, 2.368881119],
        ], dtype=np.float64),
        "302_A": np.diag([2.12257, 0.0, 0.0]),
        "303_A": np.diag([2.12257, 0.0, 0.0]),
        "303_B": np.diag([0.0, 2.12257, 0.0]),
        "304_B": np.diag([0.0, 2.19220, 0.0]),
    }

    # Topology from ieee34Mod1.dss: (from_bus, to_bus, length_kft, cfg, phases_tuple)
    BRANCHES = [
        ("800", "802", 2.58, "300", (0, 1, 2)),
        ("802", "806", 1.73, "300", (0, 1, 2)),
        ("806", "808", 32.23, "300", (0, 1, 2)),
        ("808", "810", 5.804, "303_B", (1,)),
        ("808", "812", 37.50, "300", (0, 1, 2)),
        ("812", "814", 29.73, "300", (0, 1, 2)),
        ("814", "814r", 0.0, "REG1", (0, 1, 2)),
        ("814r", "850", 0.01, "301", (0, 1, 2)),
        ("850", "816", 0.31, "301", (0, 1, 2)),
        ("816", "818", 1.71, "302_A", (0,)),
        ("818", "820", 48.15, "302_A", (0,)),
        ("820", "822", 13.74, "302_A", (0,)),
        ("816", "824", 10.21, "301", (0, 1, 2)),
        ("824", "826", 3.03, "303_B", (1,)),
        ("824", "828", 0.84, "301", (0, 1, 2)),
        ("828", "830", 20.44, "301", (0, 1, 2)),
        ("830", "854", 0.52, "301", (0, 1, 2)),
        ("854", "856", 23.33, "303_B", (1,)),
        ("854", "852", 36.83, "301", (0, 1, 2)),
        ("852", "852r", 0.0, "REG2", (0, 1, 2)),
        ("852r", "832", 0.01, "301", (0, 1, 2)),
        ("832", "888", 0.0, "XFMR_500", (0, 1, 2)),
        ("888", "890", 10.56, "300", (0, 1, 2)),  # Wait: 4.16 kV line -> reflected by (24.9/4.16)^2 = 35.8266 in 24.9kV FBS!
        ("832", "858", 4.90, "301", (0, 1, 2)),
        ("858", "864", 1.62, "303_A", (0,)),
        ("858", "834", 5.83, "301", (0, 1, 2)),
        ("834", "860", 2.02, "301", (0, 1, 2)),
        ("860", "836", 2.68, "301", (0, 1, 2)),
        ("836", "840", 0.86, "301", (0, 1, 2)),
        ("836", "862", 0.28, "301", (0, 1, 2)),
        ("862", "838", 4.86, "304_B", (1,)),
        ("834", "842", 0.28, "301", (0, 1, 2)),
        ("842", "844", 1.35, "301", (0, 1, 2)),
        ("844", "846", 3.64, "301", (0, 1, 2)),
        ("846", "848", 0.53, "301", (0, 1, 2)),
    ]

    CAPACITORS_KVAR = {
        "844": [100.0, 100.0, 100.0],
        "848": [150.0, 150.0, 150.0],
    }

    # Exact Mod-1 Wye Loads: (bus, ph, kw, kvar, zip=(kz, ki, kp)) or model="M4" (P proportional to V, Q to V^2)
    WYE_LOADS = [
        # Spot loads
        ("860", 0, 20.0, 16.0, (0.0, 0.0, 1.0)),
        ("860", 1, 20.0, 16.0, (0.0, 0.0, 1.0)),
        ("860", 2, 20.0, 16.0, (0.0, 0.0, 1.0)),
        ("840", 0, 9.0, 7.0, (0.0, 1.0, 0.0)),
        ("840", 1, 9.0, 7.0, (0.0, 1.0, 0.0)),
        ("840", 2, 9.0, 7.0, (0.0, 1.0, 0.0)),
        ("844", 0, 135.0, 105.0, (1.0, 0.0, 0.0)),
        ("844", 1, 135.0, 105.0, (1.0, 0.0, 0.0)),
        ("844", 2, 135.0, 105.0, (1.0, 0.0, 0.0)),
        # Distributed Wye loads (Mod 1 sending/receiving half split)
        ("802", 1, 15.0, 7.5, (0.0, 0.0, 1.0)), ("806", 1, 15.0, 7.5, (0.0, 0.0, 1.0)),
        ("802", 2, 12.5, 7.0, (0.0, 0.0, 1.0)), ("806", 2, 12.5, 7.0, (0.0, 0.0, 1.0)),
        # D808_810 Model 4 (Constant P ~ V^1, Q ~ V^2 -> represented accurately as (kz_p=0, ki_p=1) P & (kz_q=1) Q -> approximated as I/Z composite or exact in loop)
        ("808", 1, 8.0, 4.0, (0.0, 1.0, 0.0)), ("810", 1, 8.0, 4.0, (0.0, 1.0, 0.0)),
        ("818", 0, 17.0, 8.5, (1.0, 0.0, 0.0)), ("820", 0, 17.0, 8.5, (1.0, 0.0, 0.0)),
        ("820", 0, 67.5, 35.0, (0.0, 0.0, 1.0)), ("822", 0, 67.5, 35.0, (0.0, 0.0, 1.0)),
        ("824", 1, 20.0, 10.0, (0.0, 1.0, 0.0)), ("826", 1, 20.0, 10.0, (0.0, 1.0, 0.0)),
        ("824", 2, 2.0, 1.0, (0.0, 0.0, 1.0)), ("828", 2, 2.0, 1.0, (0.0, 0.0, 1.0)),
        ("828", 0, 3.5, 1.5, (0.0, 0.0, 1.0)), ("830", 0, 3.5, 1.5, (0.0, 0.0, 1.0)),
        ("854", 1, 2.0, 1.0, (0.0, 0.0, 1.0)), ("856", 1, 2.0, 1.0, (0.0, 0.0, 1.0)),
        ("858", 0, 1.0, 0.5, (0.0, 0.0, 1.0)), ("864", 0, 1.0, 0.5, (0.0, 0.0, 1.0)),
        ("862", 1, 14.0, 7.0, (0.0, 0.0, 1.0)), ("838", 1, 14.0, 7.0, (0.0, 0.0, 1.0)),
        ("842", 0, 4.5, 2.5, (0.0, 0.0, 1.0)), ("844", 0, 4.5, 2.5, (0.0, 0.0, 1.0)),
        ("844", 1, 12.5, 6.0, (0.0, 0.0, 1.0)), ("846", 1, 12.5, 6.0, (0.0, 0.0, 1.0)),
        ("844", 2, 10.0, 5.5, (0.0, 0.0, 1.0)), ("846", 2, 10.0, 5.5, (0.0, 0.0, 1.0)),
        ("846", 1, 11.5, 5.5, (0.0, 0.0, 1.0)), ("848", 1, 11.5, 5.5, (0.0, 0.0, 1.0)),
    ]

    # Exact Mod-1 Delta Loads: (bus, ph_a, ph_b, kw, kvar, zip=(kz, ki, kp))
    DELTA_LOADS = [
        # S848 (3-ph D-PQ)
        ("848", 0, 1, 20.0, 16.0, (0.0, 0.0, 1.0)),
        ("848", 1, 2, 20.0, 16.0, (0.0, 0.0, 1.0)),
        ("848", 2, 0, 20.0, 16.0, (0.0, 0.0, 1.0)),
        # S830 a/b/c (D-Z)
        ("830", 0, 1, 10.0, 5.0, (1.0, 0.0, 0.0)),
        ("830", 1, 2, 10.0, 5.0, (1.0, 0.0, 0.0)),
        ("830", 2, 0, 25.0, 10.0, (1.0, 0.0, 0.0)),
        # S890 (4.16 kV 3-ph D-I)
        ("890", 0, 1, 150.0, 75.0, (0.0, 1.0, 0.0)),
        ("890", 1, 2, 150.0, 75.0, (0.0, 1.0, 0.0)),
        ("890", 2, 0, 150.0, 75.0, (0.0, 1.0, 0.0)),
        # Distributed Delta loads (Mod 1)
        ("816", 1, 2, 2.5, 1.0, (0.0, 1.0, 0.0)), ("824", 1, 2, 2.5, 1.0, (0.0, 1.0, 0.0)),
        # Note: in ieee34Mod1.dss lines 121-126 D832_858sa specifies Bus1=832.1 Conn=Delta Model=2 kV=24.9 -> single-terminal Delta line-to-ground/line notation in DSS equals Wye/L-L scaled; OpenDSS interprets Phases=1 Bus1=832.1 Conn=Delta kV=24.9 as V_nom=24.9kV on ph 1->2? Wait: DSS defaults .1 to .1.0 if 1-node given! We parse exact node behavior.
        ("832", 0, None, 3.5, 1.5, (1.0, 0.0, 0.0)), ("858", 0, None, 3.5, 1.5, (1.0, 0.0, 0.0)),
        ("832", 1, None, 1.0, 0.5, (1.0, 0.0, 0.0)), ("858", 1, None, 1.0, 0.5, (1.0, 0.0, 0.0)),
        ("832", 2, None, 3.0, 1.5, (1.0, 0.0, 0.0)), ("858", 2, None, 3.0, 1.5, (1.0, 0.0, 0.0)),
        ("858", 0, 1, 2.0, 1.0, (0.0, 0.0, 1.0)), ("834", 0, 1, 2.0, 1.0, (0.0, 0.0, 1.0)),
        ("858", 1, 2, 7.5, 4.0, (0.0, 0.0, 1.0)), ("834", 1, 2, 7.5, 4.0, (0.0, 0.0, 1.0)),
        ("858", 2, 0, 6.5, 3.5, (0.0, 0.0, 1.0)), ("834", 2, 0, 6.5, 3.5, (0.0, 0.0, 1.0)),
        ("834", 0, 1, 8.0, 4.0, (1.0, 0.0, 0.0)), ("860", 0, 1, 8.0, 4.0, (1.0, 0.0, 0.0)),
        ("834", 1, 2, 10.0, 5.0, (1.0, 0.0, 0.0)), ("860", 1, 2, 10.0, 5.0, (1.0, 0.0, 0.0)),
        ("834", 2, 0, 55.0, 27.5, (1.0, 0.0, 0.0)), ("860", 2, 0, 55.0, 27.5, (1.0, 0.0, 0.0)),
        ("860", 0, 1, 15.0, 7.5, (0.0, 0.0, 1.0)), ("836", 0, 1, 15.0, 7.5, (0.0, 0.0, 1.0)),
        ("860", 1, 2, 5.0, 3.0, (0.0, 0.0, 1.0)), ("836", 1, 2, 5.0, 3.0, (0.0, 0.0, 1.0)),
        ("860", 2, 0, 21.0, 11.0, (0.0, 0.0, 1.0)), ("836", 2, 0, 21.0, 11.0, (0.0, 0.0, 1.0)),
        ("836", 0, 1, 9.0, 4.5, (0.0, 1.0, 0.0)), ("840", 0, 1, 9.0, 4.5, (0.0, 1.0, 0.0)),
        ("836", 1, 2, 11.0, 5.5, (0.0, 1.0, 0.0)), ("840", 1, 2, 11.0, 5.5, (0.0, 1.0, 0.0)),
    ]

    A_OP = np.exp(1j * 2.0 * np.pi / 3.0)
    FORTESCUE = (1.0 / 3.0) * np.array([
        [1.0, 1.0, 1.0],
        [1.0, A_OP, A_OP**2],
        [1.0, A_OP**2, A_OP],
    ], dtype=np.complex128)

    def __init__(self, v_base_ll_kv: float = 24.9, source_pu: float = 1.05):
        self.v_base_ll_kv = v_base_ll_kv
        self.v_base_ll_v = v_base_ll_kv * 1e3
        self.v_base_ln_v = self.v_base_ll_v / np.sqrt(3.0)
        self.source_pu = source_pu

        all_nodes = sorted({b[0] for b in self.BRANCHES} | {b[1] for b in self.BRANCHES})
        self.parent: Dict[str, Optional[str]] = {"800": None}
        self.children: Dict[str, List[str]] = {n: [] for n in all_nodes}
        self.branch_z_ohm: Dict[Tuple[str, str], np.ndarray] = {}
        self.branch_phases: Dict[Tuple[str, str], Tuple[int, ...]] = {}
        self.branch_config: Dict[Tuple[str, str], str] = {}
        self.node_y_shunt: Dict[str, np.ndarray] = {n: np.zeros((3, 3), dtype=np.complex128) for n in all_nodes}

        # Nodes on 4.16 kV sub-section (888, 890) reflected to 24.9 kV base
        turns_ratio_888 = (24.9 / 4.16) ** 2  # 35.82665
        omega = 2.0 * np.pi * 60.0

        for u, v, length_kft, cfg, phases in self.BRANCHES:
            self.parent[v] = u
            self.children[u].append(v)
            self.branch_phases[(u, v)] = phases
            self.branch_config[(u, v)] = cfg
            if cfg in ("REG1", "REG2"):
                # 20,000 kVA 1-ph reg unit, XHL=1% -> Z_base = 14376^2 / 20e6 = 10.333 Ohm
                z_reg = complex(0.0, 0.01 * (self.v_base_ln_v ** 2) / 20e6)
                self.branch_z_ohm[(u, v)] = np.diag([z_reg, z_reg, z_reg])
            elif cfg == "XFMR_500":
                # 500 kVA, 24.9/4.16 kV, %r=0.95/wdg (R=1.9%), Xhl=4.08% -> Z_base = 24900^2/500e3 = 1240.02 Ohm
                z_base_tx = (self.v_base_ll_v ** 2) / 500000.0
                z_tx = complex(0.019, 0.0408) * z_base_tx
                self.branch_z_ohm[(u, v)] = np.diag([z_tx, z_tx, z_tx])
            else:
                z_kft = self.LINE_Z_PER_KFT[cfg]
                c_kft = self.LINE_C_NF_PER_KFT[cfg]
                z_ohm = length_kft * z_kft
                y_sh = 1j * omega * length_kft * (c_kft * 1e-9)
                if u in ("888", "890") and v in ("888", "890"):
                    # Reflect 4.16 kV line (888->890) to 24.9 kV equivalent base
                    z_ohm = z_ohm * turns_ratio_888
                    y_sh = y_sh / turns_ratio_888
                self.branch_z_ohm[(u, v)] = z_ohm
                self.node_y_shunt[u] += 0.5 * y_sh
                self.node_y_shunt[v] += 0.5 * y_sh

        self.node_phases: Dict[str, Tuple[int, ...]] = {"800": (0, 1, 2)}
        queue = ["800"]
        self.forward_order = []
        while queue:
            curr = queue.pop(0)
            self.forward_order.append(curr)
            for ch in self.children[curr]:
                self.node_phases[ch] = self.branch_phases[(curr, ch)]
                queue.append(ch)
        self.backward_order = list(reversed(self.forward_order))

    def solve_power_flow(
        self,
        load_scaling: float = 1.0,
        pv_injections_kw: Optional[Dict[str, List[float]]] = None,
        bess_injections_kw: Optional[Dict[str, List[float]]] = None,
        reg1_taps: Optional[List[float]] = None,
        reg2_taps: Optional[List[float]] = None,
        capacitors_enabled: bool = True,
        max_iter: int = 100,
        tolerance_pu: float = 1e-7,
    ) -> Dict[str, any]:
        """
        Solves IEEE 34-node unbalanced 3-phase power flow via Forward-Backward Sweep
        with two multi-tap regulators, 24.9/4.16 kV transformer, line charging Cmatrix,
        and mixed Wye/Delta ZIP loads.
        """
        pv_injections_kw = pv_injections_kw or {}
        bess_injections_kw = bess_injections_kw or {}

        # OpenDSS Mod1 converged regulator taps (1 + tap * 0.00625)
        taps1 = np.array(reg1_taps if reg1_taps is not None else [1.0 + 14 * 0.00625, 1.0 + 4 * 0.00625, 1.0 + 5 * 0.00625])
        taps2 = np.array(reg2_taps if reg2_taps is not None else [1.0 + 13 * 0.00625] * 3)

        ang = np.array([0.0, -2.0 * np.pi / 3.0, 2.0 * np.pi / 3.0])
        v_src = self.v_base_ln_v * self.source_pu * np.exp(1j * ang)
        v_node = {n: np.copy(v_src) for n in self.forward_order}

        converged = False
        iteration = 0
        branch_currents: Dict[Tuple[str, str], np.ndarray] = {}
        actual_net_p_kw = 0.0

        def eval_injections():
            i_inj = {n: np.zeros(3, dtype=np.complex128) for n in self.forward_order}
            # Wye loads
            for n, ph, pk, qk, (kz, ki, kp) in self.WYE_LOADS:
                if ph in self.node_phases[n]:
                    vn = v_node[n][ph]
                    vr = np.abs(vn) / self.v_base_ln_v
                    s_eff = complex(pk, qk) * load_scaling * 1e3 * (kz * vr**2 + ki * vr + kp)
                    i_inj[n][ph] += np.conj(s_eff / vn)
            # Delta loads
            for n, a, b, pk, qk, (kz, ki, kp) in self.DELTA_LOADS:
                if b is None:
                    # Single-terminal 24.9kV-rated Delta-spec in ieee34Mod1 (D832_858)
                    vn = v_node[n][a]
                    vr = np.abs(vn) / self.v_base_ll_v
                    s_eff = complex(pk, qk) * load_scaling * 1e3 * (kz * vr**2 + ki * vr + kp)
                    i_inj[n][a] += np.conj(s_eff / vn)
                elif a in self.node_phases[n] and b in self.node_phases[n]:
                    v_ab = v_node[n][a] - v_node[n][b]
                    vr_ll = np.abs(v_ab) / self.v_base_ll_v
                    s_eff = complex(pk, qk) * load_scaling * 1e3 * (kz * vr_ll**2 + ki * vr_ll + kp)
                    i_ab = np.conj(s_eff / v_ab)
                    i_inj[n][a] += i_ab
                    i_inj[n][b] -= i_ab
            # PV & BESS injections
            for src in (pv_injections_kw, bess_injections_kw):
                for n, vals in src.items():
                    if n in self.node_phases and n != "800":
                        for ph in self.node_phases[n]:
                            if abs(vals[ph]) > 0.0:
                                i_inj[n][ph] -= np.conj((vals[ph] * 1e3) / v_node[n][ph])
            # Capacitors & Line Shunts
            for n in self.forward_order:
                if n != "800":
                    vn = v_node[n]
                    if capacitors_enabled and n in self.CAPACITORS_KVAR:
                        for ph in self.node_phases[n]:
                            qc = self.CAPACITORS_KVAR[n][ph] * 1e3 * ((np.abs(vn[ph]) / self.v_base_ln_v) ** 2)
                            i_inj[n][ph] += np.conj((-1j * qc) / vn[ph])
                    y_sh = self.node_y_shunt[n]
                    for ph in self.node_phases[n]:
                        i_inj[n][ph] += sum(y_sh[ph, q] * vn[q] for q in self.node_phases[n])

            net_p = 0.0
            for n in self.forward_order:
                if n != "800":
                    for ph in self.node_phases[n]:
                        net_p += float((v_node[n][ph] * np.conj(i_inj[n][ph])).real) / 1e3
            return i_inj, net_p

        while iteration < max_iter and not converged:
            iteration += 1
            v_old = {n: np.copy(v) for n, v in v_node.items()}
            i_inj, actual_net_p_kw = eval_injections()

            # Backward Sweep with ideal regulator current scaling: I_primary = tap * I_secondary
            node_flow = {n: np.copy(i_inj[n]) for n in self.forward_order}
            branch_currents = {}
            for n in self.backward_order:
                if n == "800":
                    continue
                p_node = self.parent[n]
                cfg = self.branch_config[(p_node, n)]
                branch_currents[(p_node, n)] = np.copy(node_flow[n])  # secondary side current
                if cfg == "REG1":
                    node_flow[p_node] += taps1 * node_flow[n]
                elif cfg == "REG2":
                    node_flow[p_node] += taps2 * node_flow[n]
                else:
                    node_flow[p_node] += node_flow[n]

            # Forward Sweep with ideal regulator tap step-up: V_secondary = tap * V_primary - Z * I_sec
            v_node["800"] = np.copy(v_src)
            for n in self.forward_order:
                if n == "800":
                    continue
                p_node = self.parent[n]
                cfg = self.branch_config[(p_node, n)]
                z_mat = self.branch_z_ohm[(p_node, n)]
                i_br = branch_currents[(p_node, n)]
                v_base_p = v_node[p_node]
                if cfg == "REG1":
                    v_base_p = taps1 * v_base_p
                elif cfg == "REG2":
                    v_base_p = taps2 * v_base_p
                v_drop = z_mat @ i_br
                v_new = np.zeros(3, dtype=np.complex128)
                for ph in self.node_phases[n]:
                    v_new[ph] = v_base_p[ph] - v_drop[ph]
                v_node[n] = v_new

            max_diff_pu = max(
                float(np.abs(v_node[n][ph] - v_old[n][ph]) / self.v_base_ln_v)
                for n in self.forward_order for ph in self.node_phases[n]
            )
            if max_diff_pu < tolerance_pu:
                converged = True

        _, actual_net_p_kw = eval_injections()

        total_p_loss_kw = 0.0
        total_q_series_loss_kvar = 0.0
        max_neutral_a = 0.0
        for (u, v), i_br in branch_currents.items():
            cfg = self.branch_config[(u, v)]
            v_up = v_node[u] * (taps1 if cfg == "REG1" else (taps2 if cfg == "REG2" else 1.0))
            dv = v_up - v_node[v]
            # Net branch series loss uses current halfway minus nodal charging? Exact branch series current is i_br at receiving end + receiving shunt!
            # Exact total circuit complex loss = sum(V_n * conj(I_shunt_line,n)) + series, i.e., S_sub - S_loads_and_caps!
            s_loss = sum(dv[ph] * np.conj(i_br[ph]) for ph in self.branch_phases[(u, v)])
            total_p_loss_kw += float(s_loss.real) / 1e3
            total_q_series_loss_kvar += float(s_loss.imag) / 1e3
            max_neutral_a = max(max_neutral_a, float(np.abs(np.sum(i_br))))

        # Account for distributed line capacitive reactive generation (-|V|^2 * B_line)
        q_line_charging_kvar = 0.0
        for n in self.forward_order:
            vn = v_node[n]
            y_sh = self.node_y_shunt[n]
            i_sh = y_sh @ vn
            s_sh = sum(vn[ph] * np.conj(i_sh[ph]) for ph in self.node_phases[n])
            q_line_charging_kvar += float(s_sh.imag) / 1e3
        total_q_loss_kvar = total_q_series_loss_kvar + q_line_charging_kvar

        v_pu_by_node = {}
        vuf_by_node = {}
        all_v = []
        for n in self.forward_order:
            ph_list = []
            for ph in range(3):
                if ph in self.node_phases[n]:
                    vm = float(np.abs(v_node[n][ph]) / self.v_base_ln_v)
                    ph_list.append(round(vm, 4))
                    if n != "800":
                        all_v.append(vm)
                else:
                    ph_list.append(None)
            v_pu_by_node[n] = ph_list
            if self.node_phases[n] == (0, 1, 2):
                seq = self.FORTESCUE @ v_node[n]
                vuf_by_node[n] = round(float((np.abs(seq[2]) / np.abs(seq[1])) * 100.0), 3)

        i_sub = branch_currents[("800", "802")]
        s_sub = np.sum(v_node["800"] * np.conj(i_sub))
        # Account for shunt charging at root bus 800
        y_sh_800 = self.node_y_shunt["800"]
        i_sh_800 = y_sh_800 @ v_node["800"]
        s_sub += np.sum(v_node["800"] * np.conj(i_sh_800))
        p_sub_kw = float(s_sub.real) / 1e3

        return {
            "converged": converged,
            "iterations": iteration,
            "v_min_pu": round(float(min(all_v)), 4),
            "v_max_pu": round(float(max(all_v)), 4),
            "max_vuf_pct": round(float(max(vuf_by_node.values())), 3),
            "v_pu_by_node": v_pu_by_node,
            "v_complex_by_node": {n: v.tolist() for n, v in v_node.items()},
            "p_loss_kw": round(total_p_loss_kw, 2),
            "q_loss_kvar": round(total_q_loss_kvar, 2),
            "p_substation_kw": round(p_sub_kw, 2),
            "power_balance_error_kw": round(abs(p_sub_kw - (actual_net_p_kw + total_p_loss_kw)), 5),
            "max_neutral_a": round(max_neutral_a, 1),
        }
