"""
GridSense Multi-Node Feeder Simulation Engine: IEEE 33-Bus Radial Distribution System.

Standard IEEE 33-Bus System Benchmark:
- Base Voltage: 12.66 kV (Line-to-Line)
- Base Power: 10.0 MVA (or 1.0 MVA base scaling)
- Total Nominal Load: 3715 kW, 2300 kvar
- 33 Buses, 32 Radial Branches
- Solved via Forward-Backward Sweep (FBS) Distribution Power Flow with exact branch impedance matrices.
- Supports distributed PV generation, multiple BESS injection/absorption, voltage deviation monitoring,
  branch current ampacity tracking, real/reactive loss calculation, and sub-second control simulation.
"""

import numpy as np
from typing import Dict, List, Tuple, Optional


class IEEE33BusFeeder:
    """
    Standard IEEE 33-Bus Radial Distribution Feeder with Forward-Backward Sweep (FBS) Power Flow.
    """

    # Branch Data: (from_bus, to_bus, r_ohm, x_ohm)
    # Bus indices are 1-based (Bus 1 is substation slack bus, 12.66 kV, 1.0 p.u.)
    BRANCH_DATA = [
        (1, 2, 0.0922, 0.0470),
        (2, 3, 0.4930, 0.2511),
        (3, 4, 0.3660, 0.1864),
        (4, 5, 0.3811, 0.1941),
        (5, 6, 0.8190, 0.7070),
        (6, 7, 0.1872, 0.6188),
        (7, 8, 0.7114, 0.2351),
        (8, 9, 1.0300, 0.7400),
        (9, 10, 1.0440, 0.7400),
        (10, 11, 0.1966, 0.0650),
        (11, 12, 0.3744, 0.1238),
        (12, 13, 1.4680, 1.1550),
        (13, 14, 0.5416, 0.7129),
        (14, 15, 0.5910, 0.5260),
        (15, 16, 0.7463, 0.5450),
        (16, 17, 1.2890, 1.7210),
        (17, 18, 0.7320, 0.5740),
        (2, 19, 0.1640, 0.1565),
        (19, 20, 1.5042, 1.3554),
        (20, 21, 0.4095, 0.4784),
        (21, 22, 0.7089, 0.9373),
        (3, 23, 0.4512, 0.3083),
        (23, 24, 0.8980, 0.7091),
        (24, 25, 0.8960, 0.7011),
        (6, 26, 0.2030, 0.1034),
        (26, 27, 0.2842, 0.1447),
        (27, 28, 1.0590, 0.9337),
        (28, 29, 0.8042, 0.7006),
        (29, 30, 0.5075, 0.2585),
        (30, 31, 0.9744, 0.9630),
        (31, 32, 0.3105, 0.3619),
        (32, 33, 0.3410, 0.5302)
    ]

    # Baseline Load Data: (bus_id, p_kw, q_kvar)
    LOAD_DATA = [
        (1, 0.0, 0.0),
        (2, 100.0, 60.0),
        (3, 90.0, 40.0),
        (4, 120.0, 80.0),
        (5, 60.0, 30.0),
        (6, 60.0, 20.0),
        (7, 200.0, 100.0),
        (8, 200.0, 100.0),
        (9, 60.0, 20.0),
        (10, 60.0, 20.0),
        (11, 45.0, 30.0),
        (12, 60.0, 35.0),
        (13, 60.0, 35.0),
        (14, 120.0, 80.0),
        (15, 60.0, 10.0),
        (16, 60.0, 20.0),
        (17, 60.0, 20.0),
        (18, 90.0, 40.0),
        (19, 90.0, 40.0),
        (20, 90.0, 40.0),
        (21, 90.0, 40.0),
        (22, 90.0, 40.0),
        (23, 90.0, 50.0),
        (24, 420.0, 200.0),
        (25, 420.0, 200.0),
        (26, 60.0, 25.0),
        (27, 60.0, 25.0),
        (28, 60.0, 20.0),
        (29, 120.0, 70.0),
        (30, 200.0, 600.0),
        (31, 150.0, 70.0),
        (32, 210.0, 100.0),
        (33, 60.0, 40.0)
    ]

    def __init__(self, v_base_kv: float = 12.66, s_base_mva: float = 10.0):
        self.v_base_kv = v_base_kv
        self.s_base_mva = s_base_mva
        self.z_base_ohm = (v_base_kv ** 2) / s_base_mva
        self.i_base_a = (s_base_mva * 1e6) / (np.sqrt(3.0) * v_base_kv * 1e3)

        self.num_buses = 33
        self.num_branches = len(self.BRANCH_DATA)

        # Baseline active and reactive load arrays (kW, kvar)
        self.p_load_kw = np.zeros(self.num_buses + 1, dtype=np.float64)
        self.q_load_kvar = np.zeros(self.num_buses + 1, dtype=np.float64)
        for bus, p, q in self.LOAD_DATA:
            self.p_load_kw[bus] = p
            self.q_load_kvar[bus] = q

        # Build tree topology: parent and children mapping
        self.parent = {1: None}
        self.children = {i: [] for i in range(1, self.num_buses + 1)}
        self.branch_map = {} # (from_bus, to_bus) -> branch_info

        for u, v, r, x in self.BRANCH_DATA:
            self.parent[v] = u
            self.children[u].append(v)
            self.branch_map[(u, v)] = {
                "r_ohm": r,
                "x_ohm": x,
                "r_pu": r / self.z_base_ohm,
                "x_pu": x / self.z_base_ohm,
                "z_pu": complex(r / self.z_base_ohm, x / self.z_base_ohm)
            }

        # Topological sorting for forward and backward sweeps
        self._build_topological_order()

    def _build_topological_order(self):
        """Builds BFS ordering from root to leaves (forward) and leaves to root (backward)."""
        queue = [1]
        self.forward_order = []
        while queue:
            curr = queue.pop(0)
            self.forward_order.append(curr)
            queue.extend(self.children[curr])
        self.backward_order = list(reversed(self.forward_order))

    def solve_power_flow(
        self,
        load_scaling: float = 1.0,
        pv_injections_kw: Optional[Dict[int, float]] = None,
        bess_injections_kw: Optional[Dict[int, float]] = None,
        max_iter: int = 50,
        tolerance: float = 1e-6
    ) -> Dict[str, any]:
        """
        Executes Forward-Backward Sweep (FBS) Distribution Power Flow.
        pv_injections_kw: {bus_id: active_generation_kw}
        bess_injections_kw: {bus_id: active_discharge_kw - active_charge_kw}
        Returns voltages (p.u. and kV), branch currents, total losses, min voltage, and convergence status.
        """
        if pv_injections_kw is None:
            pv_injections_kw = {}
        if bess_injections_kw is None:
            bess_injections_kw = {}

        # Initialize bus voltages to 1.0 + 0j p.u.
        v_bus = np.ones(self.num_buses + 1, dtype=np.complex128)
        # Substation slack bus (Bus 1) fixed at 1.0∠0° p.u.
        v_bus[1] = 1.0 + 0j

        # Compute net active and reactive powers per bus (in p.u.)
        p_net_pu = np.zeros(self.num_buses + 1, dtype=np.float64)
        q_net_pu = np.zeros(self.num_buses + 1, dtype=np.float64)

        for b in range(1, self.num_buses + 1):
            p_demand = self.p_load_kw[b] * load_scaling
            q_demand = self.q_load_kvar[b] * load_scaling
            p_pv = pv_injections_kw.get(b, 0.0)
            p_bess = bess_injections_kw.get(b, 0.0)

            # Net load injected into grid = Load - PV - BESS
            p_net_kw = p_demand - p_pv - p_bess
            q_net_kvar = q_demand

            p_net_pu[b] = (p_net_kw * 1e3) / (self.s_base_mva * 1e6)
            q_net_pu[b] = (q_net_kvar * 1e3) / (self.s_base_mva * 1e6)

        converged = False
        iteration = 0
        branch_currents = {}

        while iteration < max_iter and not converged:
            iteration += 1
            v_old = np.copy(v_bus)

            # 1. Compute nodal current injections: I_inj = conj(S_net / V)
            i_inj = np.zeros(self.num_buses + 1, dtype=np.complex128)
            for b in range(2, self.num_buses + 1):
                s_complex = complex(p_net_pu[b], q_net_pu[b])
                i_inj[b] = np.conj(s_complex / v_bus[b])

            # 2. Backward Sweep: Sum branch currents from leaves to root
            branch_currents = {}
            node_flow_sum = np.copy(i_inj)
            for b in self.backward_order:
                if b == 1:
                    continue
                p_node = self.parent[b]
                # Branch current flowing from p_node to b
                branch_currents[(p_node, b)] = node_flow_sum[b]
                node_flow_sum[p_node] += node_flow_sum[b]

            # 3. Forward Sweep: Update voltages from root to leaves
            v_bus[1] = 1.0 + 0j
            for b in self.forward_order:
                if b == 1:
                    continue
                p_node = self.parent[b]
                z_br = self.branch_map[(p_node, b)]["z_pu"]
                i_br = branch_currents[(p_node, b)]
                v_bus[b] = v_bus[p_node] - (z_br * i_br)

            # 4. Check strict complex voltage convergence
            max_diff = np.max(np.abs(v_bus - v_old))
            if max_diff < tolerance:
                converged = True

        # Calculate line losses and physical metrics
        total_p_loss_kw = 0.0
        total_q_loss_kvar = 0.0
        branch_current_a = {}
        ampacity_violations = []

        for (u, v), i_br in branch_currents.items():
            br_info = self.branch_map[(u, v)]
            r_ohm = br_info["r_ohm"]
            x_ohm = br_info["x_ohm"]
            i_mag_a = float(np.abs(i_br) * self.i_base_a)
            branch_current_a[(u, v)] = i_mag_a

            # Standard feeder thermal ampacity rating: 400 A main trunk (u<=6), 200 A laterals
            i_limit_a = 400.0 if u <= 6 and v <= 7 else 200.0
            if i_mag_a > i_limit_a:
                ampacity_violations.append({"branch": (u, v), "current_a": round(i_mag_a, 2), "limit_a": i_limit_a})

            # 3-Phase Losses: 3 * |I|^2 * R (kW)
            p_loss_w = 3.0 * (i_mag_a ** 2) * r_ohm
            q_loss_var = 3.0 * (i_mag_a ** 2) * x_ohm
            total_p_loss_kw += (p_loss_w / 1e3)
            total_q_loss_kvar += (q_loss_var / 1e3)

        v_mag_pu = np.abs(v_bus)[1:]  # 33 buses
        v_min_pu = float(np.min(v_mag_pu))
        v_min_bus = int(np.argmin(v_mag_pu) + 1)
        v_max_pu = float(np.max(v_mag_pu))
        v_max_bus = int(np.argmax(v_mag_pu) + 1)
        v_violations = int(np.sum((v_mag_pu < 0.95) | (v_mag_pu > 1.05)))

        # Total Substation Feeder Input: S_sub = sum(S_net) + Losses
        p_substation_kw = float(np.sum(p_net_pu) * self.s_base_mva * 1e3 + total_p_loss_kw)
        q_substation_kvar = float(np.sum(q_net_pu) * self.s_base_mva * 1e3 + total_q_loss_kvar)

        return {
            "converged": converged,
            "iterations": iteration,
            "v_bus_pu": v_mag_pu.tolist(),
            "v_bus_angles_deg": np.angle(v_bus[1:], deg=True).tolist(),
            "v_min_pu": v_min_pu,
            "v_min_bus": v_min_bus,
            "v_max_pu": v_max_pu,
            "v_max_bus": v_max_bus,
            "v_violations_count": v_violations,
            "max_branch_current_a": float(max(branch_current_a.values())) if branch_current_a else 0.0,
            "ampacity_violations": ampacity_violations,
            "total_p_loss_kw": float(total_p_loss_kw),
            "total_q_loss_kvar": float(total_q_loss_kvar),
            "p_substation_kw": p_substation_kw,
            "q_substation_kvar": q_substation_kvar,
            "branch_currents_a": branch_current_a
        }
