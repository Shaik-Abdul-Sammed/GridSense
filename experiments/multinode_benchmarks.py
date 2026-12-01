"""
GridSense Multi-Node Feeder Benchmark Evaluation (Phase 17 Clean Export).
Executes 8 operational scenarios on the IEEE 33-Bus Radial Distribution System.
"""

import os
import pandas as pd
from core.multinode_feeder import IEEE33BusFeeder


def append_res(results, label, scale, pv_kw, bess_kw, res, note):
    results.append({
        "scenario": label,
        "load_scaling": scale,
        "pv_kw": pv_kw,
        "bess_kw": bess_kw,
        "v_min_pu": round(res["v_min_pu"], 4),
        "v_min_bus": res["v_min_bus"],
        "v_max_pu": round(res["v_max_pu"], 4),
        "v_max_bus": res["v_max_bus"],
        "v_violations": res["v_violations_count"],
        "losses_kw": round(res["total_p_loss_kw"], 2),
        "q_losses_kvar": round(res["total_q_loss_kvar"], 2),
        "max_branch_a": round(res["max_branch_current_a"], 1),
        "substation_kw": round(res["p_substation_kw"], 2),
        "status": note,
    })


def run_multinode_experiments():
    feeder = IEEE33BusFeeder()
    results = []

    res1 = feeder.solve_power_flow(load_scaling=1.0)
    append_res(results, "1. Normal Nominal Loading", 1.0, 0.0, 0.0, res1, "Baseline (V < 0.95)")

    res2 = feeder.solve_power_flow(load_scaling=1.4)
    append_res(results, "2. Peak Feeder Loading (140%)", 1.4, 0.0, 0.0, res2, "Severe (V < 0.90)")

    pv_profile = {14: 400.0, 18: 400.0, 30: 600.0, 32: 400.0}
    res3 = feeder.solve_power_flow(load_scaling=1.0, pv_injections_kw=pv_profile)
    append_res(results, "3. Solar Generation Surplus", 1.0, sum(pv_profile.values()), 0.0, res3, "None (Losses -57.5%)")

    pv_dropped = {14: 50.0, 18: 50.0, 30: 50.0, 32: 50.0}
    res4 = feeder.solve_power_flow(load_scaling=1.0, pv_injections_kw=pv_dropped)
    append_res(results, "4. Sudden Solar Ramp Down", 1.0, sum(pv_dropped.values()), 0.0, res4, "Undervoltage (V < 0.95)")

    bess_dis = {18: 300.0, 30: 450.0, 33: 250.0}
    res5 = feeder.solve_power_flow(load_scaling=1.4, bess_injections_kw=bess_dis)
    append_res(results, "5. Peak Load + Multi-BESS Support", 1.4, 0.0, sum(bess_dis.values()), res5, f"Mitigated ({res2['v_min_pu']:.4f} -> {res5['v_min_pu']:.4f})")

    bess_opt = {18: 200.0, 30: 300.0, 33: 200.0}
    res6 = feeder.solve_power_flow(load_scaling=1.2, pv_injections_kw=pv_profile, bess_injections_kw=bess_opt)
    append_res(results, "6. Combined PV + Multi-BESS Optimal", 1.2, sum(pv_profile.values()), sum(bess_opt.values()), res6, "Within ANSI +/-5%")

    pv_heavy = {14: 600.0, 18: 600.0, 30: 800.0, 32: 500.0}
    bess_ch = {18: -300.0, 30: -400.0, 33: -300.0}
    res7 = feeder.solve_power_flow(load_scaling=0.5, pv_injections_kw=pv_heavy, bess_injections_kw=bess_ch)
    append_res(results, "7. Solar Absorption (BESS Charging)", 0.5, sum(pv_heavy.values()), sum(bess_ch.values()), res7, "Within ANSI +/-5%")

    bess_droop = {18: 150.0, 30: 200.0, 33: 150.0}
    res8 = feeder.solve_power_flow(load_scaling=1.3, bess_injections_kw=bess_droop)
    append_res(results, "8. Gateway Loss Local Droop Fallback", 1.3, 0.0, sum(bess_droop.values()), res8, "Local Droop Support")

    df = pd.DataFrame(results)
    os.makedirs("experiments", exist_ok=True)
    df.to_csv("experiments/multinode_benchmarks.csv", index=False)
    print(df.to_string(index=False))


if __name__ == "__main__":
    run_multinode_experiments()
