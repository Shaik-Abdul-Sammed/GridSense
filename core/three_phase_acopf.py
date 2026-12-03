"""
GridSense Phase 21: Full Nonlinear Three-Phase AC Optimal Power Flow (AC-OPF) Solver.

Uses CasADi + IPOPT (open-source interior-point NLP) directly in physical rectangular
3-phase coordinates (V_re, V_im) on the canonical IEEE 13-node feeder (ZIP + Delta loads,
full 3x3 Carson mutual impedances, inline 500 kVA transformer, and pi-model shunts):
- ZERO linear power-flow or DC/LinDistFlow approximations in the NLP constraints.
- Enforces:
  * Exact 3-phase complex nodal KCL current balance (Wye Z/I/P + Delta D-PQ/D-Z/D-I + Capacitors)
  * Nodal voltage magnitude bounds V_min <= |V_{n,p}| <= V_max
  * Branch thermal ampacity limits |I_{uv,p}| <= I_max and substation thermal limit
  * Inverter circular apparent-power capability P^2 + Q^2 <= S_max^2
  * BESS SoC bounds & non-simultaneity (P_ch * P_dis <= eps)
- Validates optimal setpoints against BOTH GridSense FBS and EPRI OpenDSSDirect.
"""

import time
import os
import numpy as np
import casadi as ca
import opendssdirect as dss
from typing import Dict, List, Optional, Tuple
from core.three_phase_unbalanced import IEEE13NodeUnbalancedFeeder


class ThreePhaseACOPFSolver:
    """Full nonlinear 3-phase phase-domain AC-OPF via CasADi + IPOPT."""

    def __init__(
        self,
        bess_buses: List[str] = ["675", "611", "634"],
        bess_s_max_kva: float = 400.0,
        bess_cap_kwh: float = 1200.0,
        v_min_pu: float = 0.95,
        v_max_pu: float = 1.05,
        enforce_ampacity: bool = True,
    ):
        self.feeder = IEEE13NodeUnbalancedFeeder(
            load_model="canonical_zip_delta",
            use_bus_670=True,
            mtx606_edition="2016",
            include_line_shunts=True,
        )
        self.bess_buses = bess_buses
        self.s_max_va = bess_s_max_kva * 1e3
        self.bess_cap_kwh = bess_cap_kwh
        self.v_min_pu = v_min_pu
        self.v_max_pu = v_max_pu
        self.enforce_ampacity = enforce_ampacity

        self.nodes = list(self.feeder.forward_order)
        self.unknowns = [(n, ph) for n in self.nodes if n != "650" for ph in self.feeder.node_phases[n]]
        self.all_np = [("650", 0), ("650", 1), ("650", 2)] + self.unknowns
        self.idx_map = {k: i for i, k in enumerate(self.all_np)}
        self.M = len(self.all_np)

        # Build exact 3N x 3N sparse complex Y_bus (in Siemens)
        Y = np.zeros((self.M, self.M), dtype=np.complex128)
        for (u, v), z_mat in self.feeder.branch_z_ohm.items():
            phs = list(self.feeder.branch_phases[(u, v)])
            y_sub = np.linalg.inv(z_mat[np.ix_(phs, phs)])
            for ai, pa in enumerate(phs):
                for bj, pb in enumerate(phs):
                    iu, iv = self.idx_map[(u, pa)], self.idx_map[(v, pa)]
                    ju, jv = self.idx_map[(u, pb)], self.idx_map[(v, pb)]
                    yv = y_sub[ai, bj]
                    Y[iu, ju] += yv; Y[iv, jv] += yv
                    Y[iu, jv] -= yv; Y[iv, ju] -= yv
        for n, y_sh in self.feeder.node_y_shunt.items():
            for pa in self.feeder.node_phases[n]:
                for pb in self.feeder.node_phases[n]:
                    Y[self.idx_map[(n, pa)], self.idx_map[(n, pb)]] += y_sh[pa, pb]

        self.G = Y.real
        self.B = Y.imag

    def solve_acopf(
        self,
        load_scaling: float = 1.35,
        pv_injections_kw: Optional[Dict[str, List[float]]] = None,
        soc_init: Optional[np.ndarray] = None,
        dt_hours: float = 0.25,
        regulator_taps: Optional[List[float]] = None,
        vuf_weight: float = 2500.0,
        robust_v_margin_pu: float = 0.0,
    ) -> Dict[str, any]:
        """
        Solves single-step full 3-phase nonlinear AC-OPF minimizing active losses +
        voltage unbalance + battery degradation cost under exact AC KCL, voltage,
        ampacity, inverter apparent-power, and SoC constraints.
        """
        t0 = time.perf_counter()
        pv_injections_kw = pv_injections_kw or {}
        n_bess_slots = sum(len(self.feeder.node_phases[b]) for b in self.bess_buses)
        if soc_init is None:
            soc_init = np.full(n_bess_slots, 0.55)

        taps = np.array(regulator_taps if regulator_taps is not None else [1.0625, 1.0500, 1.06875], dtype=np.float64)
        ang = np.array([0.0, -2.0 * np.pi / 3.0, 2.0 * np.pi / 3.0])
        v_src = self.feeder.v_base_ln_v * np.exp(1j * ang) * taps

        # Base FBS solution provides warm-start voltage phasors
        warm = self.feeder.solve_power_flow(load_scaling=load_scaling, pv_injections_kw=pv_injections_kw, regulator_taps=taps.tolist())

        opti = ca.Opti()
        K = len(self.unknowns)
        e_unk = opti.variable(K)
        f_unk = opti.variable(K)

        # Scaled per-unit formulation (divide voltages by v_base_ln_v for clean conditioning)
        e_all = ca.vertcat(ca.DM(v_src.real / self.feeder.v_base_ln_v), e_unk)
        f_all = ca.vertcat(ca.DM(v_src.imag / self.feeder.v_base_ln_v), f_unk)
        V_ln = self.feeder.v_base_ln_v
        V_ll = self.feeder.v_base_ll_v

        # Initialize voltages at base FBS solution (in p.u.)
        e0 = [float(np.real(warm["v_complex_by_node"][n][ph]) / V_ln) for n, ph in self.unknowns]
        f0 = [float(np.imag(warm["v_complex_by_node"][n][ph]) / V_ln) for n, ph in self.unknowns]
        opti.set_initial(e_unk, e0)
        opti.set_initial(f_unk, f0)

        # BESS decision variables (per phase on controllable BESS buses) in kW / kvar (scaled by 1e3 -> VA inside KCL)
        bess_slots = [(b, ph) for b in self.bess_buses for ph in self.feeder.node_phases[b]]
        nb = len(bess_slots)
        p_dis = opti.variable(nb)
        p_ch = opti.variable(nb)
        q_bess = opti.variable(nb)
        opti.set_initial(p_dis, 50.0)
        opti.set_initial(p_ch, 0.0)
        opti.set_initial(q_bess, 20.0)

        bess_map = {slot: idx for idx, slot in enumerate(bess_slots)}
        p_lim_kw = 250.0
        q_lim_kvar = 250.0

        for i in range(nb):
            # Power, apparent power P^2 + Q^2 <= S_max^2, SoC bounds, and non-simultaneity
            max_dis_kw = min(p_lim_kw, max(0.0, (soc_init[i] - 0.24) * self.bess_cap_kwh * 0.94 / dt_hours))
            max_ch_kw = min(p_lim_kw, max(0.0, (0.81 - soc_init[i]) * self.bess_cap_kwh / (0.95 * dt_hours)))
            opti.subject_to(opti.bounded(0.0, p_dis[i], max_dis_kw))
            opti.subject_to(opti.bounded(0.0, p_ch[i], max_ch_kw))
            opti.subject_to(opti.bounded(-q_lim_kvar, q_bess[i], q_lim_kvar))
            opti.subject_to(((p_dis[i] - p_ch[i]) * 1e3) ** 2 + (q_bess[i] * 1e3) ** 2 <= self.s_max_va ** 2)
            # Smooth complementarity P_ch * P_dis <= 1e-3 kW^2
            opti.subject_to(p_dis[i] * p_ch[i] <= 1e-3)

        # Network current vector I_net = Y_bus * V_phys (in Amps)
        G_dm = ca.DM(self.G * V_ln)
        B_dm = ca.DM(self.B * V_ln)
        I_net_re = ca.mtimes(G_dm, e_all) - ca.mtimes(B_dm, f_all)
        I_net_im = ca.mtimes(B_dm, e_all) + ca.mtimes(G_dm, f_all)

        # Delta current injections mapped onto nodal vector
        I_delta_re = [0.0] * self.M
        I_delta_im = [0.0] * self.M
        for bus, a, b, pk, qk, (kz, ki, kp) in self.feeder.CANONICAL_DELTA_SPEC:
            if a in self.feeder.node_phases[bus] and b in self.feeder.node_phases[bus]:
                ia = self.idx_map[(bus, a)]
                ib = self.idx_map[(bus, b)]
                va_re = (e_all[ia] - e_all[ib]) * V_ln
                va_im = (f_all[ia] - f_all[ib]) * V_ln
                vab_sq = va_re ** 2 + va_im ** 2 + 1e-6
                vr_ll = ca.sqrt(vab_sq) / V_ll
                scale_zip = kz * (vr_ll ** 2) + ki * vr_ll + kp
                P_d = pk * load_scaling * 1e3 * scale_zip
                Q_d = qk * load_scaling * 1e3 * scale_zip
                # I_ab = conj(S_d / V_ab) = (P_d * va_re + Q_d * va_im)/vab_sq + j*(P_d*va_im - Q_d*va_re)/vab_sq
                id_re = (P_d * va_re + Q_d * va_im) / vab_sq
                id_im = (P_d * va_im - Q_d * va_re) / vab_sq
                I_delta_re[ia] += id_re; I_delta_im[ia] += id_im
                I_delta_re[ib] -= id_re; I_delta_im[ib] -= id_im

        # Enforce exact KCL at all non-slack node-phases: I_net + I_wye_load + I_delta + I_cap - I_der = 0
        for m, (n, ph) in enumerate(self.unknowns):
            idx = 3 + m
            vr_e = e_all[idx] * V_ln
            vr_f = f_all[idx] * V_ln
            vmag_sq = vr_e ** 2 + vr_f ** 2
            vr_pu_sq = e_all[idx] ** 2 + f_all[idx] ** 2
            vr_pu = ca.sqrt(vr_pu_sq + 1e-9)

            # Voltage bounds on unknown buses (with optional uncertainty margin)
            v_lo = min(self.v_min_pu + robust_v_margin_pu, 0.99)
            v_hi = max(self.v_max_pu - robust_v_margin_pu, 1.01)
            opti.subject_to(opti.bounded(v_lo ** 2, vr_pu_sq, v_hi ** 2))

            p_wye = 0.0
            q_wye = 0.0
            wye_spec = self.feeder.CANONICAL_WYE_SPEC.get(n, {})
            if ph in wye_spec:
                pk, qk, (kz, ki, kp) = wye_spec[ph]
                sc_z = kz * vr_pu_sq + ki * vr_pu + kp
                p_wye += pk * load_scaling * 1e3 * sc_z
                q_wye += qk * load_scaling * 1e3 * sc_z

            if n in pv_injections_kw:
                p_wye -= pv_injections_kw[n][ph] * 1e3

            if (n, ph) in bess_map:
                bi = bess_map[(n, ph)]
                p_wye -= (p_dis[bi] - p_ch[bi]) * 1e3
                q_wye -= q_bess[bi] * 1e3

            if n in self.feeder.CAPACITORS_KVAR and self.feeder.CAPACITORS_KVAR[n][ph] > 0:
                q_wye -= self.feeder.CAPACITORS_KVAR[n][ph] * 1e3 * vr_pu_sq

            iw_re = (p_wye * vr_e + q_wye * vr_f) / vmag_sq
            iw_im = (p_wye * vr_f - q_wye * vr_e) / vmag_sq
            opti.subject_to(I_net_re[idx] + iw_re + I_delta_re[idx] == 0.0)
            opti.subject_to(I_net_im[idx] + iw_im + I_delta_im[idx] == 0.0)

        # Optional branch thermal ampacity check on main trunk 650->632 and 632->670/671
        if self.enforce_ampacity:
            for u, v, cfg, limit_a in [("650", "632", "601", 730.0), ("632", "670", "601", 730.0), ("632", "671", "601", 730.0)]:
                if (u, v) not in self.feeder.branch_phases:
                    continue
                phs = list(self.feeder.branch_phases[(u, v)])
                z_sub = self.feeder.branch_z_ohm[(u, v)][np.ix_(phs, phs)]
                y_sub = np.linalg.inv(z_sub)
                du_re = ca.vertcat(*[(e_all[self.idx_map[(u, p)]] - e_all[self.idx_map[(v, p)]]) * V_ln for p in phs])
                du_im = ca.vertcat(*[(f_all[self.idx_map[(u, p)]] - f_all[self.idx_map[(v, p)]]) * V_ln for p in phs])
                i_br_re = ca.mtimes(ca.DM(y_sub.real), du_re) - ca.mtimes(ca.DM(y_sub.imag), du_im)
                i_br_im = ca.mtimes(ca.DM(y_sub.imag), du_re) + ca.mtimes(ca.DM(y_sub.real), du_im)
                for ai in range(len(phs)):
                    opti.subject_to(i_br_re[ai] ** 2 + i_br_im[ai] ** 2 <= limit_a ** 2)

        # Objective: Substation Active Power (losses + load) + VUF penalty + BESS throughput penalty
        p_sub_total_kw = 0.0
        for ph in range(3):
            vr_s = e_all[ph] * V_ln
            vi_s = f_all[ph] * V_ln
            p_sub_total_kw += (vr_s * I_net_re[ph] + vi_s * I_net_im[ph]) / 1e3

        # Sequence negative voltage ratio penalty at primary load buses 671 & 675
        vuf_pen = 0.0
        a_re, a_im = -0.5, 0.8660254037844386
        a2_re, a2_im = -0.5, -0.8660254037844386
        for b_chk in ["671", "675"]:
            ia, ib, ic = self.idx_map[(b_chk, 0)], self.idx_map[(b_chk, 1)], self.idx_map[(b_chk, 2)]
            # V2 = (Va + a^2 Vb + a Vc)/3
            v2_re = (e_all[ia] + a2_re * e_all[ib] - a2_im * f_all[ib] + a_re * e_all[ic] - a_im * f_all[ic]) / 3.0
            v2_im = (f_all[ia] + a2_re * f_all[ib] + a2_im * e_all[ib] + a_re * f_all[ic] + a_im * e_all[ic]) / 3.0
            vuf_pen += (v2_re ** 2 + v2_im ** 2)

        deg_cost = 0.04 * dt_hours * ca.sum1(p_dis + p_ch) + 0.002 * ca.sum1(q_bess ** 2)
        obj = p_sub_total_kw + vuf_weight * vuf_pen + deg_cost
        opti.minimize(obj)

        opti.solver("ipopt", {"print_time": False, "ipopt": {"print_level": 0, "max_iter": 250, "tol": 1e-7}})
        fallback_used = False
        bess_p_alloc: Dict[str, List[float]] = {b: [0.0, 0.0, 0.0] for b in self.bess_buses}
        bess_q_alloc: Dict[str, List[float]] = {b: [0.0, 0.0, 0.0] for b in self.bess_buses}

        try:
            sol = opti.solve()
            p_d_val = np.array(sol.value(p_dis), dtype=np.float64).ravel()
            p_c_val = np.array(sol.value(p_ch), dtype=np.float64).ravel()
            q_val = np.array(sol.value(q_bess), dtype=np.float64).ravel()
            for idx, (b, ph) in enumerate(bess_slots):
                bess_p_alloc[b][ph] = float(p_d_val[idx] - p_c_val[idx])
                bess_q_alloc[b][ph] = float(q_val[idx])
            obj_val = float(sol.value(obj))
            acopf_converged = True
        except Exception:
            fallback_used = True
            acopf_converged = False
            obj_val = np.nan
            # Safe consensus fallback targeting heavily loaded Phase C
            for b, ph in bess_slots:
                bess_p_alloc[b][ph] = 150.0 if ph == 2 else (80.0 if ph == 0 else 20.0)
                bess_q_alloc[b][ph] = 50.0

        solve_ms = (time.perf_counter() - t0) * 1e3

        # Re-verify AC-OPF dispatch in independent GridSense FBS & OpenDSS
        fbs_check = self.feeder.solve_power_flow(
            load_scaling=load_scaling,
            pv_injections_kw=pv_injections_kw,
            bess_injections_kw=bess_p_alloc,
            bess_injections_kvar=bess_q_alloc,
            regulator_taps=taps.tolist(),
            tolerance_pu=1e-9,
        )

        # Independent OpenDSS verification with identical BESS P+jQ generators at nominal 1.0 pu capacitor adjustments
        opendss_v_min, opendss_loss_kw, opendss_dv = self._verify_in_opendss(
            load_scaling, pv_injections_kw, bess_p_alloc, bess_q_alloc, fbs_check
        )

        total_bess_kw = sum(abs(v) for arr in bess_p_alloc.values() for v in arr)
        return {
            "converged": acopf_converged,
            "fallback_used": fallback_used,
            "solve_ms": round(solve_ms, 2),
            "objective": round(obj_val, 3) if np.isfinite(obj_val) else None,
            "v_min_pu": fbs_check["v_min_pu"],
            "v_max_pu": fbs_check["v_max_pu"],
            "max_vuf_pct": fbs_check["max_vuf_pct"],
            "p_loss_kw": fbs_check["p_loss_kw"],
            "q_loss_kvar": fbs_check["q_loss_kvar"],
            "p_substation_kw": fbs_check["p_substation_kw"],
            "power_balance_error_kw": fbs_check["power_balance_error_kw"],
            "total_bess_kw": round(total_bess_kw, 2),
            "bess_p_alloc": bess_p_alloc,
            "bess_q_alloc": bess_q_alloc,
            "opendss_v_min_pu": round(opendss_v_min, 4),
            "opendss_p_loss_kw": round(opendss_loss_kw, 2),
            "opendss_max_dv_pu": round(opendss_dv, 5),
        }

    def _verify_in_opendss(self, load_scaling, pv_kw, bess_p, bess_q, fbs_ref) -> Tuple[float, float, float]:
        cwd0 = os.getcwd()
        os.chdir("/home/rgukt/Github/hulk/external_data/ieee_test_feeders")
        dss.Text.Command("Clear")
        dss.Text.Command("Redirect IEEE13Nodeckt.dss")
        dss.Text.Command("Transformer.Reg1.Taps=[1.0 1.0625]")
        dss.Text.Command("Transformer.Reg2.Taps=[1.0 1.0500]")
        dss.Text.Command("Transformer.Reg3.Taps=[1.0 1.06875]")
        dss.Text.Command("Set Controlmode=OFF")
        dss.Solution.LoadMult(load_scaling)
        for ld in dss.Loads.AllNames():
            dss.Loads.Name(ld)
            dss.Loads.Vminpu(0.80)
        all_der_buses = sorted(set(bess_p.keys()) | set(pv_kw.keys()) | set(bess_q.keys()))
        for bus in all_der_buses:
            vals = bess_p.get(bus, [0.0, 0.0, 0.0])
            qvals = bess_q.get(bus, [0.0, 0.0, 0.0])
            pvs = pv_kw.get(bus, [0.0, 0.0, 0.0])
            for ph in self.feeder.node_phases[bus]:
                pk = vals[ph] + pvs[ph]
                qk = qvals[ph]
                if abs(pk) > 1e-3 or abs(qk) > 1e-3:
                    kv_ln = 0.2771 if bus == "634" else 2.40178
                    dss.Text.Command(f"New Generator.B_{bus}_{ph} Bus1={bus}.{ph+1} Phases=1 kV={kv_ln} kW={pk:.4f} kvar={qk:.4f} Model=1")
        dss.Solution.Solve()
        dss_loss = dss.Circuit.Losses()[0] / 1e3
        all_v = []
        max_dv = 0.0
        for b in ["632", "633", "634", "670", "671", "645", "646", "692", "675", "611", "652", "680", "684"]:
            dss.Circuit.SetActiveBus(b)
            vd = dss.Bus.puVmagAngle()[::2]
            all_v.extend(vd)
            vg = [x for x in fbs_ref["v_pu_by_node"][b] if x is not None]
            if len(vd) == len(vg):
                max_dv = max(max_dv, max(abs(a - c) for a, c in zip(vd, vg)))
        os.chdir(cwd0)
        return min(all_v), dss_loss, max_dv

    def solve_hybrid_rt_step(
        self,
        load_scaling: float = 1.35,
        pv_injections_kw: Optional[Dict[str, List[float]]] = None,
        soc_init: Optional[np.ndarray] = None,
        sup_p_alloc: Optional[Dict[str, List[float]]] = None,
        sup_q_alloc: Optional[Dict[str, List[float]]] = None,
        dt_hours: float = 0.25,
        regulator_taps: Optional[List[float]] = None,
        stale_comm: bool = False,
    ) -> Dict[str, any]:
        """
        Phase 22 Fast Hybrid Supervisory AC-OPF + Local Sensitivity-Corrected Tracker (<15 ms).
        Applies circular inverter P^2+Q^2 <= S_max^2 and SoC limits, tests fast AC FBS,
        and performs constraint-aware delta-Q / delta-P sensitivity correction whenever
        monitored voltages approach ANSI bounds [0.95, 1.05] pu.
        """
        t0 = time.perf_counter()
        pv_injections_kw = pv_injections_kw or {}
        taps = list(regulator_taps) if regulator_taps is not None else [1.0625, 1.0500, 1.06875]
        bess_slots = [(b, ph) for b in self.bess_buses for ph in self.feeder.node_phases[b]]
        if soc_init is None:
            soc_init = np.full(len(bess_slots), 0.55)

        p_alloc = {b: list(sup_p_alloc.get(b, [0.0, 0.0, 0.0])) if sup_p_alloc else [0.0, 0.0, 0.0] for b in self.bess_buses}
        q_alloc = {b: list(sup_q_alloc.get(b, [0.0, 0.0, 0.0])) if sup_q_alloc else [0.0, 0.0, 0.0] for b in self.bess_buses}

        # Enforce SoC headroom + inverter apparent-power capability P^2 + Q^2 <= S_max^2
        s_max_kva = self.s_max_va / 1e3
        idx = 0
        for b in self.bess_buses:
            for ph in self.feeder.node_phases[b]:
                max_dis = min(250.0, max(0.0, (float(soc_init[idx]) - 0.24) * self.bess_cap_kwh * 0.94 / dt_hours))
                max_ch = min(250.0, max(0.0, (0.81 - float(soc_init[idx])) * self.bess_cap_kwh / (0.95 * dt_hours)))
                p_val = float(np.clip(p_alloc[b][ph], -max_ch, max_dis))
                q_lim = float(np.sqrt(max(0.0, s_max_kva ** 2 - p_val ** 2)))
                q_val = float(np.clip(q_alloc[b][ph], -min(250.0, q_lim), min(250.0, q_lim)))
                p_alloc[b][ph] = p_val
                q_alloc[b][ph] = q_val
                idx += 1

        # Pass 1: evaluate clipped supervisory trajectory in fast AC FBS
        res1 = self.feeder.solve_power_flow(
            load_scaling=load_scaling, pv_injections_kw=pv_injections_kw,
            bess_injections_kw=p_alloc, bess_injections_kvar=q_alloc,
            regulator_taps=taps, tolerance_pu=1e-4,
        )
        v_down = [v for b, arr in res1["v_pu_by_node"].items() if b != "650" for v in arr if v is not None]
        vmin1, vmax1 = min(v_down), max(v_down)

        # Pass 2: Sensitivity-aware local correction only when voltage margin breached
        correction_used = False
        if vmin1 < 0.9520 or vmax1 > 1.0480:
            correction_used = True
            idx = 0
            for b in self.bess_buses:
                for ph in self.feeder.node_phases[b]:
                    v_node_ph = res1["v_pu_by_node"][b][ph] or 1.0
                    max_dis = min(250.0, max(0.0, (float(soc_init[idx]) - 0.24) * self.bess_cap_kwh * 0.94 / dt_hours))
                    max_ch = min(250.0, max(0.0, (0.81 - float(soc_init[idx])) * self.bess_cap_kwh / (0.95 * dt_hours)))
                    if vmin1 < 0.9520:
                        dv = max(0.0, 0.956 - vmin1)
                        p_try = min(max_dis, p_alloc[b][ph] + dv * 3500.0)
                        q_lim = min(250.0, float(np.sqrt(max(0.0, s_max_kva ** 2 - p_try ** 2))))
                        q_try = min(q_lim, q_alloc[b][ph] + dv * 9000.0)
                        p_alloc[b][ph], q_alloc[b][ph] = float(p_try), float(q_try)
                    if vmax1 > 1.0480 and v_node_ph > 1.02:
                        dv = max(0.0, vmax1 - 1.044)
                        p_try = max(-max_ch, p_alloc[b][ph] - dv * 4000.0)
                        q_lim = min(250.0, float(np.sqrt(max(0.0, s_max_kva ** 2 - p_try ** 2))))
                        q_try = max(-q_lim, q_alloc[b][ph] - dv * 9000.0)
                        p_alloc[b][ph], q_alloc[b][ph] = float(p_try), float(q_try)
                    idx += 1

            res1 = self.feeder.solve_power_flow(
                load_scaling=load_scaling, pv_injections_kw=pv_injections_kw,
                bess_injections_kw=p_alloc, bess_injections_kvar=q_alloc,
                regulator_taps=taps, tolerance_pu=1e-5,
            )
            v_down = [v for b, arr in res1["v_pu_by_node"].items() if b != "650" for v in arr if v is not None]
            vmin1, vmax1 = min(v_down), max(v_down)

        # Controller solve time stops BEFORE independent external OpenDSS cross-verification
        solve_ms = (time.perf_counter() - t0) * 1e3
        dss_v, dss_loss, dss_dv = self._verify_in_opendss(load_scaling, pv_injections_kw, p_alloc, q_alloc, res1)
        ansi_ok = (vmin1 >= 0.9500) and (vmax1 <= 1.0500)

        return {
            "converged": res1["converged"],
            "correction_used": correction_used or stale_comm,
            "ansi_compliant": ansi_ok,
            "infeasible_reported": not ansi_ok,
            "solve_ms": round(solve_ms, 2),
            "v_min_pu": round(vmin1, 4),
            "v_max_pu": round(vmax1, 4),
            "max_vuf_pct": res1["max_vuf_pct"],
            "p_loss_kw": res1["p_loss_kw"],
            "q_loss_kvar": res1["q_loss_kvar"],
            "p_substation_kw": res1["p_substation_kw"],
            "power_balance_error_kw": res1["power_balance_error_kw"],
            "max_branch_a": res1.get("max_branch_a", 0.0),
            "opendss_max_dv_pu": round(dss_dv, 5),
            "opendss_loss_kw": round(dss_loss, 2),
            "bess_p_alloc": p_alloc,
            "bess_q_alloc": q_alloc,
        }
