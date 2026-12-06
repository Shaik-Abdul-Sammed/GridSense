"""
GridSense Phase 26 Tasks 3 & 4:
Task 3 — Forecasting Generalization & Rigorous Statistical Validation:
  - Models: Persistence, Seasonal_Naive_24h, AR24_Fourier_OLS, Ridge_Linear,
    RandomForest, GradientBoosting, HistGradientBoosting, ExtraTrees
  - Datasets: OPSD_DE_NetLoad_MW, OPSD_DE_Solar_MW, OPSD_DE_Wind_MW, UCI_Sceaux_kW,
    PLUS OPSD_FR_Load_MW & DE->FR zero-shot normalized cross-country transfer!
  - Statistics: Stationary Block Bootstrap (24h blocks, B=400) 95% CIs,
    Harvey-Leybourne-Newbold Diebold-Mariano (DM) tests vs Persistence & Ridge,
    and Benjamini-Hochberg FDR q-values!
Task 4 — Conformal Uncertainty & Non-Exchangeable Distribution Shift Challenge:
  - Methods: Split_Conformal, Adaptive_Conformal_ACI (g=0.05), Slow_ACI (g=0.02),
    and Exponentially_Weighted_Quantile_EWC (decay=0.985)
  - Metrics: Marginal coverage, seasonal coverage, conditional day/night & ramp gap,
    post-shock recovery delay (hours to re-attain >=85% 48h trailing coverage), and us/step!
"""

import os
import json
import time
import numpy as np
import pandas as pd
from scipy.stats import t as student_t
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge, LinearRegression
from sklearn.ensemble import (
    RandomForestRegressor,
    GradientBoostingRegressor,
    HistGradientBoostingRegressor,
    ExtraTreesRegressor,
)
from sklearn.pipeline import make_pipeline
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

from core.temporal_forecasting import audit_and_reindex_timestamps, build_gap_aware_supervised_windows

ROOT_DIR = "/home/rgukt/Github/hulk"
DATA_DIR = os.path.join(ROOT_DIR, "external_data/load_datasets")
P26_DIR = os.path.join(ROOT_DIR, "experiments/phase26")
os.makedirs(P26_DIR, exist_ok=True)

S_MAP = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
         6: "Summer", 7: "Summer", 8: "Summer", 9: "Autumn", 10: "Autumn", 11: "Autumn"}


def _metrics_slice(y_true, y_pred, min_thresh: float):
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(root_mean_squared_error(y_true, y_pred))
    mask = np.abs(y_true) >= min_thresh
    mape = 100.0 * float(np.mean(np.abs(y_true[mask] - y_pred[mask]) / np.abs(y_true[mask]))) if np.any(mask) else np.nan
    r2 = float(r2_score(y_true, y_pred))
    return mae, rmse, mape, r2


def _dm_test_hln(e_model: np.ndarray, e_bench: np.ndarray, h: int = 1):
    """Harvey-Leybourne-Newbold finite-sample modified Diebold-Mariano test on |error| loss."""
    d = np.abs(e_model) - np.abs(e_bench)
    T = len(d)
    d_mean = float(np.mean(d))
    # Newey-West / Bartlett HAC variance up to lag max(1, h-1)
    q = max(1, h - 1)
    gamma0 = float(np.mean((d - d_mean) ** 2))
    var_sum = gamma0
    for k in range(1, q + 1):
        wk = 1.0 - k / (q + 1.0)
        cov_k = float(np.mean((d[k:] - d_mean) * (d[:-k] - d_mean)))
        var_sum += 2.0 * wk * cov_k
    se = np.sqrt(max(1e-18, var_sum / T))
    dm_stat = d_mean / se
    # HLN finite-sample correction factor
    hln_factor = np.sqrt(max(1e-9, (T + 1.0 - 2.0 * h + h * (h - 1.0) / T) / T))
    dm_hln = dm_stat * hln_factor
    p_val = float(2.0 * student_t.sf(abs(dm_hln), df=max(1, T - 1)))
    return float(dm_hln), p_val


def _block_bootstrap_mae_ci(y_true: np.ndarray, y_pred: np.ndarray, block_len: int = 24, n_boot: int = 400, seed: int = 26):
    rng = np.random.default_rng(seed)
    err = np.abs(y_true - y_pred)
    n = len(err)
    n_blocks = max(1, int(np.ceil(n / block_len)))
    starts = np.arange(max(1, n - block_len + 1))
    boots = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.choice(starts, size=n_blocks, replace=True)
        samp = np.concatenate([err[s:s + block_len] for s in idx])[:n]
        boots[b] = float(np.mean(samp))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return float(lo), float(hi)


def _benjamini_hochberg(p_vals: np.ndarray) -> np.ndarray:
    m = len(p_vals)
    order = np.argsort(p_vals)
    q = np.empty(m, dtype=float)
    min_val = 1.0
    for rank_rev in range(m - 1, -1, -1):
        rank = rank_rev + 1
        val = min(min_val, p_vals[order[rank_rev]] * m / rank)
        min_val = val
        q[order[rank_rev]] = min(1.0, val)
    return q


def run_tasks_3_4_forecasting_and_uq():
    print("[Phase 26 Task 3] Loading OPSD (DE+FR) & UCI Sceaux on strict regular UTC grids...")
    df_op = pd.read_csv(os.path.join(DATA_DIR, "opsd_entsoe_de_fr_hourly.csv"))
    df_op["DE_net_load_mw"] = df_op["DE_load_actual_entsoe_transparency"] - 0.5 * df_op["DE_solar_generation_actual"] - 0.5 * df_op["DE_wind_generation_actual"]
    df_uc = pd.read_csv(os.path.join(DATA_DIR, "uci_sceaux_hourly.csv"))

    series_specs = [
        ("OPSD_DE_NetLoad_MW", df_op, "utc_timestamp", "DE_net_load_mw", 35040, 500.0, False),
        ("OPSD_DE_Solar_MW", df_op, "utc_timestamp", "DE_solar_generation_actual", 35040, 200.0, True),
        ("OPSD_DE_Wind_MW", df_op, "utc_timestamp", "DE_wind_generation_actual", 35040, 200.0, True),
        ("OPSD_FR_Load_MW", df_op, "utc_timestamp", "FR_load_actual_entsoe_transparency", 35040, 500.0, False),
        ("UCI_Sceaux_kW", df_uc, "ts_local", "kw_filled", 34589, 0.15, True),
    ]

    reg_map = {}
    for nm, df_s, tc, yc, th, m_th, cnn in series_specs:
        res = audit_and_reindex_timestamps(df_s, tc, yc, source_tz="UTC", expected_freq="1h", tail_hours=th)
        reg_map[nm] = (res["reg_df"], yc, m_th, cnn)

    bench_rows = []
    dm_rows = []
    regime_rows = []
    uq_rows = []
    de_hgb_models = {}

    for nm, (reg_df, yc, m_th, cnn) in reg_map.items():
        for h in [1, 4, 24]:
            ds = build_gap_aware_supervised_windows(reg_df, yc, horizon_h=h, strategy="strict_gap_exclusion")
            X_tr, y_tr, ts_tr = ds["X_tr"], ds["y_tr"], ds["ts_tr"]
            X_ca, y_ca, ts_ca = ds["X_ca"], ds["y_ca"], ds["ts_ca"]
            X_te, y_te, ts_te = ds["X_te"], ds["y_te"], ds["ts_te"]

            p_ca_pers, p_te_pers = X_ca[:, 0], X_te[:, 0]
            p_ca_s24, p_te_s24 = X_ca[:, 3], X_te[:, 3]
            mae_pers = float(mean_absolute_error(y_te, p_te_pers))

            models = {
                "Persistence": (p_ca_pers, p_te_pers),
                "Seasonal_Naive_24h": (p_ca_s24, p_te_s24),
                "AR24_Fourier_OLS": make_pipeline(StandardScaler(), LinearRegression()),
                "Ridge_Linear": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
                "RandomForest": RandomForestRegressor(n_estimators=15, max_depth=8, random_state=42, n_jobs=1),
                "GradientBoosting": GradientBoostingRegressor(n_estimators=45, max_depth=4, learning_rate=0.08, random_state=42),
                "HistGradientBoosting": HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42),
                "ExtraTrees": ExtraTreesRegressor(n_estimators=20, max_depth=10, random_state=42, n_jobs=1),
            }

            preds_te = {}
            preds_ca = {}
            mos = np.array([S_MAP[int(m)] for m in ts_te.month])

            for m_nm, m_obj in models.items():
                t0 = time.perf_counter()
                if isinstance(m_obj, tuple):
                    p_ca, p_te = m_obj
                else:
                    m_obj.fit(X_tr, y_tr)
                    p_ca = m_obj.predict(X_ca)
                    p_te = m_obj.predict(X_te)
                rt_ms = (time.perf_counter() - t0) * 1e3
                if cnn:
                    p_ca = np.maximum(0.0, p_ca)
                    p_te = np.maximum(0.0, p_te)
                preds_ca[m_nm] = p_ca
                preds_te[m_nm] = p_te

                if m_nm == "HistGradientBoosting" and nm == "OPSD_DE_NetLoad_MW":
                    de_hgb_models[h] = (m_obj, float(np.mean(y_tr)), float(np.std(y_tr)))

                mae, rmse, mape, r2 = _metrics_slice(y_te, p_te, m_th)
                ci_lo, ci_hi = _block_bootstrap_mae_ci(y_te, p_te, block_len=24, n_boot=400, seed=26)
                bench_rows.append({
                    "series": nm, "horizon_h": h, "model": m_nm, "n_test": len(y_te),
                    "mae": round(mae, 3), "mae_ci95_lo": round(ci_lo, 3), "mae_ci95_hi": round(ci_hi, 3),
                    "rmse": round(rmse, 3), "mape_masked_pct": round(mape, 2), "r2": round(r2, 4),
                    "skill_vs_pers_pct": round(100.0 * (mae_pers - mae) / max(1e-9, mae_pers), 2),
                    "winter_mae": round(float(mean_absolute_error(y_te[mos == "Winter"], p_te[mos == "Winter"])), 3),
                    "summer_mae": round(float(mean_absolute_error(y_te[mos == "Summer"], p_te[mos == "Summer"])), 3),
                    "runtime_ms": round(rt_ms, 1),
                })

            # Statistical DM tests (HGB vs Persistence, HGB vs Ridge, GBR vs Persistence, Ridge vs Persistence)
            pairs = [
                ("HistGradientBoosting", "Persistence"),
                ("HistGradientBoosting", "Ridge_Linear"),
                ("GradientBoosting", "Persistence"),
                ("Ridge_Linear", "Persistence"),
            ]
            e_map = {k: (y_te - v) for k, v in preds_te.items()}
            for m1, m2 in pairs:
                dm_stat, p_val = _dm_test_hln(e_map[m1], e_map[m2], h=h)
                dm_rows.append({
                    "series": nm, "horizon_h": h, "model_a": m1, "model_b": m2,
                    "mae_a": round(float(np.mean(np.abs(e_map[m1]))), 3),
                    "mae_b": round(float(np.mean(np.abs(e_map[m2]))), 3),
                    "dm_hln_stat": round(dm_stat, 4),
                    "p_value": p_val,
                    "model_a_better": bool(dm_stat < 0),
                })

            # Per-regime stress table (Normal vs Extreme Tails <=p5|>=p95 vs Large Ramps >=p90)
            dy = np.abs(y_te - X_te[:, 0])
            ramp_m = dy >= np.percentile(dy, 90)
            ext_m = (y_te <= np.percentile(y_te, 5)) | (y_te >= np.percentile(y_te, 95))
            norm_m = (~ramp_m) & (~ext_m)
            for mod_k in ["Persistence", "Ridge_Linear", "GradientBoosting", "HistGradientBoosting"]:
                pt = preds_te[mod_k]
                regime_rows.append({
                    "series": nm, "horizon_h": h, "model": mod_k,
                    "normal_mae": round(float(mean_absolute_error(y_te[norm_m], pt[norm_m])), 3),
                    "ramp_p90_mae": round(float(mean_absolute_error(y_te[ramp_m], pt[ramp_m])), 3),
                    "extreme_p05_95_mae": round(float(mean_absolute_error(y_te[ext_m], pt[ext_m])), 3),
                    "winter_mae": round(float(mean_absolute_error(y_te[mos == "Winter"], pt[mos == "Winter"])), 3),
                    "summer_mae": round(float(mean_absolute_error(y_te[mos == "Summer"], pt[mos == "Summer"])), 3),
                })

            # Task 4: Conformal Uncertainty Challenge (1h and 24h) across 4 online/static calibrators
            if h in (1, 24):
                p_ca_hgb = preds_ca["HistGradientBoosting"]
                p_te_hgb = preds_te["HistGradientBoosting"]
                res_ca = np.abs(y_ca - p_ca_hgb)
                res_te = np.abs(y_te - p_te_hgb)
                sorted_ca = np.sort(res_ca)
                n_ca = len(sorted_ca)
                pk_m = (ts_te.hour.to_numpy() >= 17) & (ts_te.hour.to_numpy() <= 21)
                if "Solar" in nm:
                    cond_lbl = "Daylight>=200"
                    cond_m = y_te >= 200.0
                else:
                    cond_lbl = "Ramp>=p90"
                    cond_m = ramp_m

                for nom in [0.80, 0.90, 0.95]:
                    alpha = 1.0 - nom
                    # 1. Static Split Conformal
                    t_c0 = time.perf_counter_ns()
                    q_sp = float(np.quantile(sorted_ca, np.clip(nom * (1.0 + 1.0 / max(1, n_ca)), 0.01, 0.999)))
                    sp_hits = res_te <= q_sp
                    sp_w = np.full(len(res_te), 2.0 * q_sp)
                    sp_us = (time.perf_counter_ns() - t_c0) / (1e3 * len(res_te))

                    # 2. ACI gamma=0.05 & 3. Slow ACI gamma=0.02
                    aci_res = {}
                    for m_lbl, gam in [("ACI_gamma0.05", 0.05), ("ACI_gamma0.02", 0.02)]:
                        t_a0 = time.perf_counter_ns()
                        a_t = alpha
                        hits = np.zeros(len(res_te), dtype=bool)
                        ws = np.zeros(len(res_te), dtype=float)
                        for i_t in range(len(res_te)):
                            q_lv = float(np.clip(1.0 - a_t, 0.005, 0.999))
                            q_r = float(np.quantile(sorted_ca, q_lv))
                            hit = res_te[i_t] <= q_r
                            hits[i_t] = hit
                            ws[i_t] = 2.0 * q_r
                            err_t = 0.0 if hit else 1.0
                            a_t = float(np.clip(a_t + gam * (alpha - err_t), 0.002, 0.95))
                        us_step = (time.perf_counter_ns() - t_a0) / (1e3 * len(res_te))
                        aci_res[m_lbl] = (hits, ws, us_step)

                    # 4. Exponentially Weighted Rolling Residual Quantile (EWC decay=0.985)
                    t_e0 = time.perf_counter_ns()
                    ew_hits = np.zeros(len(res_te), dtype=bool)
                    ew_w = np.zeros(len(res_te), dtype=float)
                    buf = list(res_ca[-240:])
                    decay = 0.985
                    wts = np.array([decay ** (len(buf) - 1 - k) for k in range(len(buf))])
                    for i_t in range(len(res_te)):
                        arr_b = np.array(buf)
                        ord_b = np.argsort(arr_b)
                        cw = np.cumsum(wts[ord_b]) / np.sum(wts)
                        q_r = float(arr_b[ord_b[min(len(arr_b) - 1, np.searchsorted(cw, nom))]])
                        hit = res_te[i_t] <= q_r
                        ew_hits[i_t] = hit
                        ew_w[i_t] = 2.0 * q_r
                        buf.pop(0); buf.append(float(res_te[i_t]))
                    ew_us = (time.perf_counter_ns() - t_e0) / (1e3 * len(res_te))

                    # Measure shock recovery delay (hours to recover >=85% trailing 48h cov after worst 48h dip)
                    def _shock_rec(hits_arr):
                        roll = pd.Series(hits_arr.astype(float)).rolling(48).mean().to_numpy()
                        valid = np.where(np.isfinite(roll))[0]
                        if len(valid) == 0:
                            return 0
                        w_idx = int(valid[np.argmin(roll[valid])])
                        post = np.where(roll[w_idx:] >= (nom - 0.03))[0]
                        return int(post[0]) if len(post) else int(len(roll) - w_idx)

                    for meth, (hh, ww, us_s) in [
                        ("Split_Conformal", (sp_hits, sp_w, sp_us)),
                        ("ACI_gamma0.05", aci_res["ACI_gamma0.05"]),
                        ("ACI_gamma0.02", aci_res["ACI_gamma0.02"]),
                        ("EWC_Decay0.985", (ew_hits, ew_w, ew_us)),
                    ]:
                        marg = 100.0 * float(np.mean(hh))
                        wint = 100.0 * float(np.mean(hh[mos == "Winter"]))
                        summ = 100.0 * float(np.mean(hh[mos == "Summer"]))
                        cond = 100.0 * float(np.mean(hh[cond_m])) if np.any(cond_m) else marg
                        uq_rows.append({
                            "series": nm, "horizon_h": h, "method": meth, "nominal_pct": nom * 100.0,
                            "marginal_cov_pct": round(marg, 2),
                            "cov_error_pct": round(marg - nom * 100.0, 2),
                            "mean_width": round(float(np.mean(ww)), 2),
                            "winter_cov_pct": round(wint, 2),
                            "summer_cov_pct": round(summ, 2),
                            "seasonal_gap_pct": round(abs(summ - wint), 2),
                            "cond_regime": cond_lbl,
                            "cond_cov_pct": round(cond, 2),
                            "cond_gap_vs_marginal_pct": round(cond - marg, 2),
                            "peak_17_21_cov_pct": round(100.0 * float(np.mean(hh[pk_m])), 2),
                            "shock_recovery_hours": _shock_rec(hh),
                            "overhead_us_per_step": round(us_s, 3),
                        })

    # Apply Benjamini-Hochberg FDR multiple-comparison correction to DM p-values
    df_dm = pd.DataFrame(dm_rows)
    df_dm["fdr_q_value"] = _benjamini_hochberg(df_dm["p_value"].to_numpy())
    df_dm["significant_fdr_05"] = df_dm["fdr_q_value"] < 0.05

    # Cross-Dataset Generalization Check: Zero-shot DE-trained HGB applied to FR Load via train-mean/std scaling
    cross_rows = []
    reg_fr, _, _, _ = reg_map["OPSD_FR_Load_MW"]
    for h in [1, 4, 24]:
        ds_de = build_gap_aware_supervised_windows(reg_map["OPSD_DE_NetLoad_MW"][0], "DE_net_load_mw", horizon_h=h, strategy="strict_gap_exclusion")
        ds_fr = build_gap_aware_supervised_windows(reg_fr, "FR_load_actual_entsoe_transparency", horizon_h=h, strategy="strict_gap_exclusion")
        mu_de, sd_de = float(np.mean(ds_de["y_tr"])), float(np.std(ds_de["y_tr"]))
        mu_fr, sd_fr = float(np.mean(ds_fr["y_tr"])), float(np.std(ds_fr["y_tr"]))
        # Fit standardized-feature z-score transfer vs unscaled raw MW model
        X_de_z = (ds_de["X_tr"] - ds_de["X_tr"].mean(axis=0)) / np.maximum(1e-6, ds_de["X_tr"].std(axis=0))
        X_fr_z = (ds_fr["X_te"] - ds_fr["X_tr"].mean(axis=0)) / np.maximum(1e-6, ds_fr["X_tr"].std(axis=0))
        m_de = HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42).fit(X_de_z, (ds_de["y_tr"] - mu_de) / sd_de)
        p_fr_zeroshot = m_de.predict(X_fr_z) * sd_fr + mu_fr
        m_de_raw = HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42).fit(ds_de["X_tr"], ds_de["y_tr"])
        p_fr_raw = m_de_raw.predict(ds_fr["X_te"])
        m_fr = HistGradientBoostingRegressor(max_iter=60, max_depth=6, learning_rate=0.08, random_state=42).fit(ds_fr["X_tr"], ds_fr["y_tr"])
        p_fr_in = m_fr.predict(ds_fr["X_te"])
        p_fr_pers = ds_fr["X_te"][:, 0]
        cross_rows.append({
            "horizon_h": h, "n_test": len(ds_fr["y_te"]),
            "fr_persistence_mae_mw": round(float(mean_absolute_error(ds_fr["y_te"], p_fr_pers)), 2),
            "fr_indomain_hgb_mae_mw": round(float(mean_absolute_error(ds_fr["y_te"], p_fr_in)), 2),
            "de_to_fr_raw_zeroshot_mae_mw": round(float(mean_absolute_error(ds_fr["y_te"], p_fr_raw)), 2),
            "de_to_fr_zscore_zeroshot_mae_mw": round(float(mean_absolute_error(ds_fr["y_te"], p_fr_zeroshot)), 2),
            "zscore_transfer_degradation_pct": round(100.0 * (mean_absolute_error(ds_fr["y_te"], p_fr_zeroshot) - mean_absolute_error(ds_fr["y_te"], p_fr_in)) / mean_absolute_error(ds_fr["y_te"], p_fr_in), 2),
        })

    pd.DataFrame(bench_rows).to_csv(os.path.join(P26_DIR, "Phase26_Forecasting_Extended.csv"), index=False)
    df_dm.to_csv(os.path.join(P26_DIR, "Phase26_Diebold_Mariano_Tests.csv"), index=False)
    pd.DataFrame(regime_rows).to_csv(os.path.join(P26_DIR, "Phase26_Regime_Shift_Forecasts.csv"), index=False)
    pd.DataFrame(cross_rows).to_csv(os.path.join(P26_DIR, "Phase26_CrossDataset_Transfer.csv"), index=False)
    pd.DataFrame(uq_rows).to_csv(os.path.join(P26_DIR, "Phase26_Conformal_Challenge.csv"), index=False)
    print(f"[Phase 26 Tasks 3 & 4] Saved Extended ({len(bench_rows)}), DM ({len(df_dm)}), Regime ({len(regime_rows)}), CrossDataset ({len(cross_rows)}), Conformal ({len(uq_rows)}).")


if __name__ == "__main__":
    run_tasks_3_4_forecasting_and_uq()
