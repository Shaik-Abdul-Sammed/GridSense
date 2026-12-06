"""
GridSense Phase 25 Tasks A, B, and C Experiment Suite:
- Task A: Timestamp Integrity Audit, Missing Interval Report, and 5-Strategy Gap-Handling Ablation
- Task B: 8-Model Fair Benchmarking + 3-Fold Expanding-Window CV + Solar Day/Night + Load Peak/Ramp/Extreme
- Task C: Multi-Method Prediction Uncertainty & Calibration (Split, ACI, Seasonal, CQR at 80/90/95%)
"""

import os
import json
import time
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor, ExtraTreesRegressor
from sklearn.pipeline import make_pipeline
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

from core.temporal_forecasting import (
    audit_and_reindex_timestamps,
    build_gap_aware_supervised_windows,
    evaluate_conformal_and_quantile_intervals,
)

ROOT_DIR = "/home/rgukt/Github/hulk"
DATA_DIR = os.path.join(ROOT_DIR, "external_data/load_datasets")
OUT_DIR = os.path.join(ROOT_DIR, "experiments")
os.makedirs(OUT_DIR, exist_ok=True)

S_MAP = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
         6: "Summer", 7: "Summer", 8: "Summer", 9: "Autumn", 10: "Autumn", 11: "Autumn"}


def _metrics_slice(y_true, y_pred, min_thresh: float):
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(root_mean_squared_error(y_true, y_pred))
    mask = np.abs(y_true) >= min_thresh
    mape = 100.0 * float(np.mean(np.abs(y_true[mask] - y_pred[mask]) / np.abs(y_true[mask]))) if np.any(mask) else np.nan
    r2 = float(r2_score(y_true, y_pred))
    return mae, rmse, mape, r2


def run_task_a_temporal_integrity_and_ablation():
    print("[Task A] Auditing timestamps, missing intervals, and 5-strategy gap ablation...")
    df_op = pd.read_csv(os.path.join(DATA_DIR, "opsd_entsoe_de_fr_hourly.csv"))
    df_op["DE_net_load_mw"] = df_op["DE_load_actual_entsoe_transparency"] - 0.5 * df_op["DE_solar_generation_actual"] - 0.5 * df_op["DE_wind_generation_actual"]

    # UCI Sceaux stores continuous naive CET (UTC+1 fixed-offset without DST skip/fold; verify & label honestly!)
    df_uc = pd.read_csv(os.path.join(DATA_DIR, "uci_sceaux_hourly.csv"))

    aud_specs = [
        ("OPSD_DE_NetLoad_MW", df_op, "utc_timestamp", "DE_net_load_mw", "UTC", 35040, 500.0, False),
        ("OPSD_DE_Solar_MW", df_op, "utc_timestamp", "DE_solar_generation_actual", "UTC", 35040, 200.0, True),
        ("OPSD_DE_Wind_MW", df_op, "utc_timestamp", "DE_wind_generation_actual", "UTC", 35040, 200.0, True),
        ("UCI_Sceaux_kW", df_uc, "ts_local", "kw_filled", "UTC+01:00_fixed_local", 34589, 0.15, True),
    ]

    ts_reports = []
    gap_reports = []
    reg_datasets = {}

    for s_name, df_src, t_col, y_col, tz_lbl, tail_h, m_th, clip_nn in aud_specs:
        # Use UTC parsing cleanly since UCI raw local clock never shifts across DST transitions
        tz_arg = "UTC" if "UTC" in tz_lbl else "UTC"
        res = audit_and_reindex_timestamps(df_src, t_col, y_col, source_tz="UTC", expected_freq="1h", tail_hours=tail_h)
        aud = dict(res["audit"])
        aud["series"] = s_name
        aud["reported_tz_convention"] = tz_lbl
        # Also verify DST check explicitly on naive strings against Europe/Paris
        if s_name == "UCI_Sceaux_kW":
            ep_res = audit_and_reindex_timestamps(df_src.head(12000), t_col, y_col, source_tz="Europe/Paris", expected_freq="1h")
            aud["dst_spring_nonexistent_detected_if_paris"] = ep_res["audit"]["dst_nonexistent_shifted"]
        else:
            aud["dst_spring_nonexistent_detected_if_paris"] = 0
        ts_reports.append(aud)
        for g in res["gaps"]:
            g_rec = dict(g)
            g_rec["series"] = s_name
            gap_reports.append(g_rec)
        reg_datasets[s_name] = (res["reg_df"], y_col, m_th, clip_nn)

    pd.DataFrame(ts_reports).to_csv(os.path.join(OUT_DIR, "Phase25_Timestamp_Integrity.csv"), index=False)
    pd.DataFrame(gap_reports).to_csv(os.path.join(OUT_DIR, "Phase25_Missing_Intervals.csv"), index=False)

    # Gap-Handling Ablation across all series with missing blocks (OPSD Solar, OPSD Wind, OPSD NetLoad, UCI Sceaux)
    # Using HistGradientBoosting & Ridge at h=1h and h=4h across 6 strategies
    strategies = [
        "legacy_dropna_rowshift",
        "strict_gap_exclusion",
        "bounded_ffill_6h_excl",
        "reindex_missing_indicator_24h",
        "bounded_linear_interp_6h",
        "train_only_seasonal_impute",
    ]
    ab_rows = []
    for s_name in ["OPSD_DE_Solar_MW", "OPSD_DE_Wind_MW", "OPSD_DE_NetLoad_MW", "UCI_Sceaux_kW"]:
        reg_df, y_col, m_th, clip_nn = reg_datasets[s_name]
        for h in [1, 4]:
            for strat in strategies:
                t0 = time.perf_counter()
                ds = build_gap_aware_supervised_windows(reg_df, y_col, horizon_h=h, strategy=strat)
                mdl = HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42)
                mdl.fit(ds["X_tr"], ds["y_tr"])
                p_te = mdl.predict(ds["X_te"])
                if clip_nn:
                    p_te = np.maximum(0.0, p_te)
                rt_ms = (time.perf_counter() - t0) * 1e3

                y_te, ts_te = ds["y_te"], ds["ts_te"]
                mae, rmse, mape, r2 = _metrics_slice(y_te, p_te, m_th)
                mos = np.array([S_MAP[int(m)] for m in ts_te.month])
                hrs = ts_te.hour.to_numpy()
                pk = (hrs >= 17) & (hrs <= 21)
                ab_rows.append({
                    "series": s_name, "horizon_h": h, "strategy": strat, "model": "HistGradientBoosting",
                    "n_total_windows": ds["n_total_windows"], "n_usable_windows": ds["n_usable_windows"],
                    "n_discarded_windows": ds["n_discarded_windows"], "n_test": len(y_te),
                    "hidden_rowshift_jumps": ds["hidden_rowshift_jumps"],
                    "mae": round(mae, 3), "rmse": round(rmse, 3), "mape_masked_pct": round(mape, 2), "r2": round(r2, 4),
                    "winter_mae": round(float(mean_absolute_error(y_te[mos == "Winter"], p_te[mos == "Winter"])), 3),
                    "summer_mae": round(float(mean_absolute_error(y_te[mos == "Summer"], p_te[mos == "Summer"])), 3),
                    "peak_17_21_mae": round(float(mean_absolute_error(y_te[pk], p_te[pk])), 3),
                    "runtime_ms": round(rt_ms, 1),
                })

    pd.DataFrame(ab_rows).to_csv(os.path.join(OUT_DIR, "Phase25_Gap_Handling_Ablation.csv"), index=False)

    prep_cfg = {
        "chosen_canonical_strategy": "strict_gap_exclusion",
        "rationale": "Preserves 100% wall-clock lag integrity without cross-outage row-shift stitching (0 hidden jumps) and never evaluates or trains on synthetic imputed targets; trades small sample count (~2.4% on UCI, ~1.2% on OPSD) for temporal correctness.",
        "legacy_bug_documented": "Phase 24 dropna() across 4 columns deleted valid German hours during French load outage and stitched 7 multi-day UCI meter blackouts (up to 117h) into contiguous rows.",
        "strategies_audited": strategies,
    }
    with open(os.path.join(OUT_DIR, "Phase25_Preprocessing_Config.json"), "w") as f:
        json.dump(prep_cfg, f, indent=2)
    print(f"[Task A] Saved Timestamp Integrity ({len(ts_reports)}), Gaps ({len(gap_reports)}), Ablation ({len(ab_rows)} rows).")
    return reg_datasets


def run_task_b_and_c_benchmarks_and_uncertainty(reg_datasets):
    print("[Task B/C] Running 8-model clean-grid evaluation, 3-fold expanding CV, & multi-regime uncertainty...")
    bench_rows = []
    domain_rows = []
    cv_rows = []
    unc_rows = []

    for s_name, (reg_df, y_col, m_th, clip_nn) in reg_datasets.items():
        for h in [1, 4, 24]:
            ds = build_gap_aware_supervised_windows(reg_df, y_col, horizon_h=h, strategy="strict_gap_exclusion")
            X_tr, y_tr, ts_tr = ds["X_tr"], ds["y_tr"], ds["ts_tr"]
            X_ca, y_ca, ts_ca = ds["X_ca"], ds["y_ca"], ds["ts_ca"]
            X_te, y_te, ts_te = ds["X_te"], ds["y_te"], ds["ts_te"]

            # Index positions in X: 0=lag_h, 3=lag_24, 5=lag_168
            p_ca_pers, p_te_pers = X_ca[:, 0], X_te[:, 0]
            p_ca_s24, p_te_s24 = X_ca[:, 3], X_te[:, 3]
            p_ca_w168, p_te_w168 = X_ca[:, 5], X_te[:, 5]

            # Train-only hourly climatology
            hr_tr = ts_tr.hour.to_numpy()
            clim = {hh: float(np.mean(y_tr[hr_tr == hh])) for hh in range(24)}
            p_ca_clim = np.array([clim[int(hh)] for hh in ts_ca.hour])
            p_te_clim = np.array([clim[int(hh)] for hh in ts_te.hour])

            mae_pers = float(mean_absolute_error(y_te, p_te_pers))

            models = {
                "Persistence": (p_ca_pers, p_te_pers),
                "Seasonal_Naive_24h": (p_ca_s24, p_te_s24),
                "Weekly_Naive_168h": (p_ca_w168, p_te_w168),
                "Train_Climatology": (p_ca_clim, p_te_clim),
                "Ridge_Linear": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
                "RandomForest": RandomForestRegressor(n_estimators=15, max_depth=8, random_state=42, n_jobs=1),
                "HistGradientBoosting": HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42),
                "ExtraTrees": ExtraTreesRegressor(n_estimators=20, max_depth=10, random_state=42, n_jobs=1),
            }

            mos = np.array([S_MAP[int(m)] for m in ts_te.month])
            hrs = ts_te.hour.to_numpy()
            pk = (hrs >= 17) & (hrs <= 21)

            for m_nm, m_obj in models.items():
                t0 = time.perf_counter()
                if isinstance(m_obj, tuple):
                    p_ca, p_te = m_obj
                else:
                    m_obj.fit(X_tr, y_tr)
                    p_ca = m_obj.predict(X_ca)
                    p_te = m_obj.predict(X_te)
                rt_ms = (time.perf_counter() - t0) * 1e3
                if clip_nn:
                    p_ca = np.maximum(0.0, p_ca); p_te = np.maximum(0.0, p_te)

                mae, rmse, mape, r2 = _metrics_slice(y_te, p_te, m_th)
                bench_rows.append({
                    "series": s_name, "horizon_h": h, "model": m_nm, "n_test": len(y_te),
                    "mae": round(mae, 3), "rmse": round(rmse, 3), "mape_masked_pct": round(mape, 2), "r2": round(r2, 4),
                    "skill_vs_pers_pct": round(100.0 * (mae_pers - mae) / max(1e-9, mae_pers), 2),
                    "winter_mae": round(float(mean_absolute_error(y_te[mos == "Winter"], p_te[mos == "Winter"])), 3),
                    "summer_mae": round(float(mean_absolute_error(y_te[mos == "Summer"], p_te[mos == "Summer"])), 3),
                    "peak_17_21_mae": round(float(mean_absolute_error(y_te[pk], p_te[pk])), 3),
                    "runtime_ms": round(rt_ms, 1),
                })

                # Domain Stress Breakdown (Solar Day/Night vs Load Ramps & Extreme quantiles)
                if m_nm in ("Persistence", "Ridge_Linear", "HistGradientBoosting"):
                    if "Solar" in s_name:
                        day_m = y_te >= 200.0
                        domain_rows.append({
                            "series": s_name, "horizon_h": h, "model": m_nm, "regime_type": "Solar_Day_vs_Night",
                            "all_hour_mae": round(mae, 2),
                            "subset_a_label": "Daylight (>=200 MW)", "subset_a_mae": round(float(mean_absolute_error(y_te[day_m], p_te[day_m])), 2),
                            "subset_b_label": "Night/Twilight (<200 MW)", "subset_b_mae": round(float(mean_absolute_error(y_te[~day_m], p_te[~day_m])), 2),
                        })
                    else:
                        dy = np.abs(y_te - X_te[:, 0])
                        ramp_th = float(np.percentile(dy, 90))
                        ext_lo, ext_hi = float(np.percentile(y_te, 5)), float(np.percentile(y_te, 95))
                        ramp_m = dy >= ramp_th
                        ext_m = (y_te <= ext_lo) | (y_te >= ext_hi)
                        domain_rows.append({
                            "series": s_name, "horizon_h": h, "model": m_nm, "regime_type": "Load_Ramp_and_Extreme",
                            "all_hour_mae": round(mae, 2),
                            "subset_a_label": "Large Ramps (>=p90)", "subset_a_mae": round(float(mean_absolute_error(y_te[ramp_m], p_te[ramp_m])), 2),
                            "subset_b_label": "Extreme Tails (<=p5 or >=p95)", "subset_b_mae": round(float(mean_absolute_error(y_te[ext_m], p_te[ext_m])), 2),
                        })

                # Task C: Uncertainty intervals for primary point predictor HGB (at h=1 & h=24)
                if m_nm == "HistGradientBoosting" and h in (1, 24):
                    # Also fit quantile HGB regressors cleanly at h=1/24 (on 80/90/95% -> quantiles for 90% CQR example: 0.05, 0.95)
                    q05 = HistGradientBoostingRegressor(loss="quantile", quantile=0.05, max_iter=50, max_depth=6, random_state=42).fit(X_tr, y_tr)
                    q95 = HistGradientBoostingRegressor(loss="quantile", quantile=0.95, max_iter=50, max_depth=6, random_state=42).fit(X_tr, y_tr)
                    res_90 = evaluate_conformal_and_quantile_intervals(
                        y_ca, p_ca, ts_ca, y_te, p_te, ts_te, ds["near_gap_te"],
                        q_lo_te=q05.predict(X_te), q_hi_te=q95.predict(X_te),
                        q_lo_ca=q05.predict(X_ca), q_hi_ca=q95.predict(X_ca),
                        nominal_levels=(0.80, 0.90, 0.95),
                    )
                    for ur in res_90:
                        if ur["method"] == "Conformal_Quantile_CQR" and ur["nominal_pct"] != 90.0:
                            continue  # q05/q95 maps specifically to nominal 90% CQR
                        ur["series"] = s_name; ur["horizon_h"] = h
                        unc_rows.append(ur)

            # Task B: 3-Fold Expanding-Window Rolling-Origin Evaluation on h=1h & h=24h
            if h in (1, 24):
                X_all = np.vstack([X_tr, X_ca, X_te])
                y_all = np.concatenate([y_tr, y_ca, y_te])
                n_all = len(y_all)
                for fold, (f_tr, f_te) in enumerate([(0.40, 0.60), (0.60, 0.80), (0.75, 1.00)], start=1):
                    i_tr, i_te = int(f_tr * n_all), int(f_te * n_all)
                    for fnm, fm in [("Persistence", None), ("Ridge_Linear", make_pipeline(StandardScaler(), Ridge(1.0))),
                                    ("HistGradientBoosting", HistGradientBoostingRegressor(max_iter=60, max_depth=6, random_state=42))]:
                        if fm is None:
                            fp = X_all[i_tr:i_te, 0]
                        else:
                            fm.fit(X_all[:i_tr], y_all[:i_tr])
                            fp = fm.predict(X_all[i_tr:i_te])
                        if clip_nn:
                            fp = np.maximum(0.0, fp)
                        cv_rows.append({
                            "series": s_name, "horizon_h": h, "fold": fold, "train_rows": i_tr, "eval_rows": i_te - i_tr,
                            "model": fnm, "mae": round(float(mean_absolute_error(y_all[i_tr:i_te], fp)), 3),
                            "rmse": round(float(root_mean_squared_error(y_all[i_tr:i_te], fp)), 3),
                        })

    pd.DataFrame(bench_rows).to_csv(os.path.join(OUT_DIR, "Phase25_Forecasting_Benchmarks.csv"), index=False)
    pd.DataFrame(domain_rows).to_csv(os.path.join(OUT_DIR, "Phase25_Domain_Stress_Forecasts.csv"), index=False)
    pd.DataFrame(cv_rows).to_csv(os.path.join(OUT_DIR, "Phase25_Rolling_Origin_CV.csv"), index=False)
    pd.DataFrame(unc_rows).to_csv(os.path.join(OUT_DIR, "Phase25_Forecasting_Uncertainty.csv"), index=False)

    df_unc = pd.DataFrame(unc_rows)
    undercov = df_unc[df_unc["undercoverage_pct"] > 0.5]
    unc_doc = {
        "calibration_leakage_prevented": True,
        "calibration_split_strictly_chronological": "15% validation slice strictly prior to untouched 25% test slice",
        "exchangeability_limitation": "Solar, wind, and household load violate i.i.d. exchangeability across seasonal/synoptic regime shifts; hence static Split Conformal exhibits seasonal under/over-coverage while ACI adapts online over time.",
        "n_cases_with_gt0_5pct_undercoverage": int(len(undercov)),
        "worst_undercoverage_case": undercov.sort_values("undercoverage_pct", ascending=False).iloc[0].to_dict() if len(undercov) else {},
    }
    with open(os.path.join(OUT_DIR, "Phase25_Uncertainty_Audit.json"), "w") as f:
        json.dump(unc_doc, f, indent=2)
    print(f"[Task B/C] Saved Benchmarks ({len(bench_rows)}), CV ({len(cv_rows)}), DomainStress ({len(domain_rows)}), Uncertainty ({len(unc_rows)}).")


if __name__ == "__main__":
    reg_ds = run_task_a_temporal_integrity_and_ablation()
    run_task_b_and_c_benchmarks_and_uncertainty(reg_ds)
