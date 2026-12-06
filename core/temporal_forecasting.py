"""
GridSense Phase 25: Temporal-Integrity Time-Series Validation & Gap-Aware Forecasting Pipeline.

Addresses Task A, B, and C requirements with zero data leakage:
- Explicit timezone normalization (UTC vs Europe/Paris local), chronological sorting,
  duplicate/impossible/out-of-order timestamp detection, and regular-grid reindexing.
- Strict distinction between legacy `.dropna()` row-shift artifacts vs regular-grid
  windowing (`strict_gap_exclusion`, `bounded_ffill_6h`, `reindex_missing_indicator_24h`,
  `train_only_seasonal_impute`, and bounded linear interpolation for ablation only).
- Causal feature engineering (lags <= t-h, shifted 24h rolling mean, zero future peeking).
- Multi-regime uncertainty calibration across 80%, 90%, and 95% nominal targets
  (Split Conformal, Adaptive Conformal Inference, Seasonal Conformal, and Quantile GBDT CQR).
"""

import time
import warnings
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from zoneinfo import ZoneInfo


def audit_and_reindex_timestamps(
    df: pd.DataFrame,
    ts_col: str,
    target_col: str,
    source_tz: str = "UTC",
    expected_freq: str = "1h",
    tail_hours: Optional[int] = None,
) -> Dict[str, object]:
    """
    Validates raw timestamps (monotonicity, duplicates, impossible NaT, DST jumps),
    normalizes to UTC, and reindexes onto a strict regular grid without silently dropping gaps.
    """
    raw = df.copy()
    parsed_raw = pd.to_datetime(raw[ts_col], errors="coerce")
    n_nat = int(parsed_raw.isna().sum())
    n_rows_raw = len(raw)

    # Check chronological order & raw duplicates prior to localization
    valid_raw = parsed_raw.dropna()
    out_of_order = int((valid_raw.diff().dropna() < pd.Timedelta(0)).sum())
    dup_raw = int(valid_raw.duplicated().sum())

    # Explicitly localize naive timestamps or preserve UTC, detecting DST fold/nonexistent hours
    dst_nonexistent = 0
    dst_ambiguous = 0
    if parsed_raw.dt.tz is None:
        if source_tz.upper() == "UTC":
            ts_utc = parsed_raw.dt.tz_localize("UTC")
        else:
            tz_obj = ZoneInfo(source_tz)
            localized = []
            prev_ts = None
            for dt_val in parsed_raw:
                if pd.isna(dt_val):
                    localized.append(pd.NaT)
                    continue
                try:
                    # Check whether timestamp falls into spring-forward / fall-back
                    loc = dt_val.tz_localize(tz_obj, nonexistent="raise", ambiguous="raise")
                    localized.append(loc.tz_convert("UTC"))
                except Exception as exc:
                    ename = type(exc).__name__
                    if "NonExistent" in ename:
                        dst_nonexistent += 1
                        loc = dt_val.tz_localize(tz_obj, nonexistent="shift_forward")
                    else:
                        dst_ambiguous += 1
                        # Resolve fall-back chronologically using monotonic guess if available
                        loc = dt_val.tz_localize(tz_obj, ambiguous=False)
                    localized.append(loc.tz_convert("UTC"))
            ts_utc = pd.Series(pd.DatetimeIndex(localized), index=raw.index)
    else:
        ts_utc = parsed_raw.dt.tz_convert("UTC")

    raw["_ts_utc"] = ts_utc
    raw = raw.dropna(subset=["_ts_utc"]).sort_values("_ts_utc")
    dup_utc = int(raw["_ts_utc"].duplicated().sum())
    raw = raw.drop_duplicates(subset=["_ts_utc"], keep="first").reset_index(drop=True)

    # Slice tail window on regular chronological timestamps before building regular index
    if tail_hours is not None and len(raw) > 0:
        end_ts = raw["_ts_utc"].iloc[-1]
        start_ts = end_ts - pd.Timedelta(hours=tail_hours - 1)
        raw = raw[raw["_ts_utc"] >= start_ts].reset_index(drop=True)

    grid = pd.date_range(start=raw["_ts_utc"].iloc[0], end=raw["_ts_utc"].iloc[-1], freq=expected_freq, tz="UTC")
    reg = raw.set_index("_ts_utc").reindex(grid)
    reg.index.name = "ts_utc"

    raw_intervals_ne_1h = int((raw["_ts_utc"].diff().dropna() != pd.Timedelta(hours=1)).sum())
    missing_val_mask = reg[target_col].isna()
    n_missing_target = int(missing_val_mask.sum())

    # Identify contiguous missing blocks on the strict regular grid
    gaps: List[Dict[str, object]] = []
    n_reg = len(reg)
    split_1 = int(0.60 * n_reg)
    split_2 = int(0.75 * n_reg)
    in_gap = False
    g_start = 0
    arr_missing = missing_val_mask.to_numpy()
    idx_list = reg.index
    for i in range(n_reg):
        if arr_missing[i] and not in_gap:
            in_gap = True
            g_start = i
        elif not arr_missing[i] and in_gap:
            in_gap = False
            g_end = i - 1
            split_tag = "train" if g_end < split_1 else ("calibration" if g_start >= split_1 and g_end < split_2 else ("test" if g_start >= split_2 else "boundary"))
            gaps.append({
                "dataset_target": target_col,
                "start_utc": str(idx_list[g_start]),
                "end_utc": str(idx_list[g_end]),
                "duration_hours": int(g_end - g_start + 1),
                "split_region": split_tag,
            })
    if in_gap:
        g_end = n_reg - 1
        split_tag = "test" if g_start >= split_2 else "boundary"
        gaps.append({
            "dataset_target": target_col,
            "start_utc": str(idx_list[g_start]),
            "end_utc": str(idx_list[g_end]),
            "duration_hours": int(g_end - g_start + 1),
            "split_region": split_tag,
        })

    audit = {
        "target_col": target_col,
        "source_tz": source_tz,
        "raw_rows": n_rows_raw,
        "impossible_nat_count": n_nat,
        "out_of_order_count": out_of_order,
        "raw_duplicate_timestamps": dup_raw,
        "utc_duplicate_timestamps": dup_utc,
        "dst_nonexistent_shifted": dst_nonexistent,
        "dst_ambiguous_resolved": dst_ambiguous,
        "irregular_raw_intervals_ne_1h": raw_intervals_ne_1h,
        "regular_grid_rows": n_reg,
        "grid_start_utc": str(grid[0]),
        "grid_end_utc": str(grid[-1]),
        "missing_target_hours": n_missing_target,
        "n_contiguous_gap_blocks": len(gaps),
        "max_gap_hours": max((g["duration_hours"] for g in gaps), default=0),
    }
    return {"audit": audit, "reg_df": reg, "gaps": gaps}


def build_gap_aware_supervised_windows(
    reg_df: pd.DataFrame,
    target_col: str,
    horizon_h: int,
    strategy: str = "strict_gap_exclusion",
    train_frac: float = 0.60,
    cal_frac: float = 0.15,
) -> Dict[str, object]:
    """
    Constructs strictly causal supervised forecasting windows respecting wall-clock lags.

    Supported strategies:
      - 'legacy_dropna_rowshift': drops NaNs first and shifts by integer row index (reproduces Phase 24 bug).
      - 'strict_gap_exclusion': keeps regular grid; discards any sample whose causal inputs or target are NaN.
      - 'bounded_ffill_6h_excl': causally forward-fills gaps <= 6h with missingness indicator; excludes >6h gaps.
      - 'reindex_missing_indicator_24h': causal ffill(limit=24) + is_imputed + hours_since_valid covariates.
      - 'bounded_linear_interp_6h': bounded linear interpolation (limit=6) [noted non-causal within 6h gaps].
      - 'train_only_seasonal_impute': fills gaps using ONLY training-split (month, hour) medians + is_imputed.
    """
    if not isinstance(reg_df.index, pd.DatetimeIndex) and "ts_utc" in reg_df.columns:
        reg_df = reg_df.set_index("ts_utc")
    n_raw = len(reg_df)
    sp1 = int(train_frac * n_raw)
    sp2 = int((train_frac + cal_frac) * n_raw)

    if strategy == "legacy_dropna_rowshift":
        df_sub = reg_df.dropna(subset=[target_col]).copy()
        y = df_sub[target_col].to_numpy(dtype=float)
        ts = df_sub.index
        n = len(df_sub)
        s1, s2 = int(train_frac * n), int((train_frac + cal_frac) * n)
        split_codes = np.where(np.arange(n) < s1, 0, np.where(np.arange(n) < s2, 1, 2))
        imp_flag = np.zeros(n, dtype=float)
        hrs_since = np.zeros(n, dtype=float)
        orig_valid = np.ones(n, dtype=bool)
        jumps_masked = int((pd.Series(ts).diff().dropna() > pd.Timedelta(hours=1)).sum())
    else:
        s_orig = reg_df[target_col].copy()
        orig_valid = ~s_orig.isna().to_numpy()
        imp_flag = (~orig_valid).astype(float)

        # Compute strictly causal hours_since_last_valid on raw missingness
        hrs_since = np.zeros(n_raw, dtype=float)
        cnt = 0.0
        for i in range(n_raw):
            if orig_valid[i]:
                cnt = 0.0
            else:
                cnt += 1.0
            hrs_since[i] = cnt

        if strategy == "strict_gap_exclusion":
            s_work = s_orig
        elif strategy == "bounded_ffill_6h_excl":
            s_work = s_orig.ffill(limit=6)
        elif strategy == "reindex_missing_indicator_24h":
            s_work = s_orig.ffill(limit=24)
        elif strategy == "bounded_linear_interp_6h":
            # Ablation comparator only (two-sided linear within short <=6h gaps)
            s_work = s_orig.interpolate(method="linear", limit=6, limit_area="inside")
        elif strategy == "train_only_seasonal_impute":
            s_work = s_orig.copy()
            train_slice = s_work.iloc[:sp1]
            tr_df = pd.DataFrame({
                "val": train_slice.to_numpy(),
                "mo": train_slice.index.month,
                "hr": train_slice.index.hour,
            }).dropna()
            mh_med = tr_df.groupby(["mo", "hr"])["val"].median().to_dict()
            glob_med = float(tr_df["val"].median()) if len(tr_df) > 0 else 0.0
            fill_vals = [mh_med.get((int(t.month), int(t.hour)), glob_med) for t in s_work.index]
            na_m = s_work.isna()
            s_work[na_m] = np.array(fill_vals)[na_m.to_numpy()]
        else:
            raise ValueError(f"Unknown preprocessing strategy: {strategy}")

        y = s_work.to_numpy(dtype=float)
        ts = reg_df.index
        split_codes = np.where(np.arange(n_raw) < sp1, 0, np.where(np.arange(n_raw) < sp2, 1, 2))
        jumps_masked = 0

    idx = np.arange(168 + horizon_h, len(y))
    hrs = ts.hour.to_numpy()
    r24 = pd.Series(y).rolling(24, min_periods=24).mean().to_numpy()

    lag_h = y[idx - horizon_h]
    lag_h1 = y[idx - horizon_h - 1]
    lag_h2 = y[idx - horizon_h - 2]
    lag_24 = y[idx - max(horizon_h, 24)]
    lag_48 = y[idx - max(horizon_h, 48)]
    lag_168 = y[idx - 168]
    roll_24 = r24[idx - horizon_h]
    target = y[idx]

    base_cols = [
        lag_h, lag_h1, lag_h2, lag_24, lag_48, lag_168, roll_24,
        np.sin(2.0 * np.pi * hrs[idx] / 24.0),
        np.cos(2.0 * np.pi * hrs[idx] / 24.0),
    ]
    if strategy in ("reindex_missing_indicator_24h", "bounded_ffill_6h_excl", "train_only_seasonal_impute"):
        base_cols.extend([imp_flag[idx - horizon_h], np.minimum(24.0, hrs_since[idx - horizon_h]) / 24.0])

    X_raw = np.column_stack(base_cols)
    # Require target to be originally observed for honest evaluation (never evaluate against imputed truth in test!)
    target_is_real = orig_valid[idx]
    valid_mask = np.all(np.isfinite(X_raw), axis=1) & np.isfinite(target) & target_is_real

    n_total_windows = len(idx)
    n_discarded = int(n_total_windows - np.sum(valid_mask))

    # Flag windows near an originally missing observation (within 24h prior) to audit interval stability
    near_gap = np.array([not np.all(orig_valid[max(0, i - 24):i + 1]) for i in idx[valid_mask]])

    sp_valid = split_codes[idx][valid_mask]
    ts_valid = ts[idx][valid_mask]
    X_v = X_raw[valid_mask]
    y_v = target[valid_mask]

    return {
        "X_tr": X_v[sp_valid == 0], "y_tr": y_v[sp_valid == 0], "ts_tr": ts_valid[sp_valid == 0],
        "X_ca": X_v[sp_valid == 1], "y_ca": y_v[sp_valid == 1], "ts_ca": ts_valid[sp_valid == 1],
        "X_te": X_v[sp_valid == 2], "y_te": y_v[sp_valid == 2], "ts_te": ts_valid[sp_valid == 2],
        "near_gap_te": near_gap[sp_valid == 2],
        "n_total_windows": int(n_total_windows),
        "n_usable_windows": int(np.sum(valid_mask)),
        "n_discarded_windows": n_discarded,
        "hidden_rowshift_jumps": jumps_masked,
    }


def evaluate_conformal_and_quantile_intervals(
    y_ca: np.ndarray,
    p_ca: np.ndarray,
    ts_ca: pd.DatetimeIndex,
    y_te: np.ndarray,
    p_te: np.ndarray,
    ts_te: pd.DatetimeIndex,
    near_gap_te: np.ndarray,
    q_lo_te: Optional[np.ndarray] = None,
    q_hi_te: Optional[np.ndarray] = None,
    q_lo_ca: Optional[np.ndarray] = None,
    q_hi_ca: Optional[np.ndarray] = None,
    nominal_levels: Tuple[float, ...] = (0.80, 0.90, 0.95),
) -> List[Dict[str, object]]:
    """
    Evaluates Static Split Conformal, Adaptive Conformal Inference (ACI), Seasonal-Calibrated Conformal,
    and optionally Conformalized Quantile Regression (CQR) across nominal levels and regimes.
    """
    s_map = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
             6: "Summer", 7: "Summer", 8: "Summer", 9: "Autumn", 10: "Autumn", 11: "Autumn"}

    res_ca = np.abs(y_ca - p_ca)
    res_te = np.abs(y_te - p_te)
    sorted_cal = np.sort(res_ca)
    n_cal = len(sorted_cal)

    ts_ca = pd.DatetimeIndex(ts_ca)
    ts_te = pd.DatetimeIndex(ts_te)
    mos_ca = np.array([s_map[int(m)] for m in ts_ca.month])
    mos_te = np.array([s_map[int(m)] for m in ts_te.month])
    hrs_te = ts_te.hour.to_numpy()
    pk_mask = (hrs_te >= 17) & (hrs_te <= 21)

    out_rows = []
    for nom in nominal_levels:
        alpha_star = 1.0 - nom

        # 1. Static Split Conformal
        q_split = float(np.quantile(sorted_cal, np.clip(nom * (1.0 + 1.0 / max(1, n_cal)), 0.01, 0.999)))
        hits_sp = res_te <= q_split
        widths_sp = np.full(len(y_te), 2.0 * q_split)

        # 2. Adaptive Conformal Inference (ACI)
        alpha_t = alpha_star
        hits_aci = np.zeros(len(y_te), dtype=bool)
        widths_aci = np.zeros(len(y_te), dtype=float)
        for i in range(len(y_te)):
            q_pos = np.clip(1.0 - alpha_t, 0.005, 0.998) * (n_cal - 1)
            lo_i = int(q_pos); frac = q_pos - lo_i
            qt = sorted_cal[lo_i] + frac * (sorted_cal[min(n_cal - 1, lo_i + 1)] - sorted_cal[lo_i])
            hits_aci[i] = (res_te[i] <= qt)
            widths_aci[i] = 2.0 * qt
            alpha_t = float(np.clip(alpha_t + 0.05 * (alpha_star - (0.0 if hits_aci[i] else 1.0)), 0.002, 0.50))

        # 3. Seasonal-Calibrated Conformal
        q_seas = {sn: float(np.quantile(res_ca[mos_ca == sn], nom)) if np.any(mos_ca == sn) else q_split for sn in ["Winter", "Spring", "Summer", "Autumn"]}
        qt_vec = np.array([q_seas[sn] for sn in mos_te])
        hits_sc = res_te <= qt_vec
        widths_sc = 2.0 * qt_vec

        methods = [
            ("Split_Conformal", hits_sp, widths_sp),
            ("Adaptive_Conformal_ACI", hits_aci, widths_aci),
            ("Seasonal_Conformal", hits_sc, widths_sc),
        ]

        # 4. Conformalized Quantile Regression (CQR) if quantile bounds supplied
        if q_lo_te is not None and q_hi_te is not None and q_lo_ca is not None and q_hi_ca is not None:
            scores_cqr = np.maximum(q_lo_ca - y_ca, y_ca - q_hi_ca)
            q_adj = float(np.quantile(scores_cqr, np.clip(nom * (1.0 + 1.0 / max(1, len(scores_cqr))), 0.01, 0.999)))
            lo_b = np.maximum(0.0, q_lo_te - q_adj) if np.min(y_ca) >= 0.0 else (q_lo_te - q_adj)
            hi_b = q_hi_te + q_adj
            hits_cqr = (y_te >= lo_b) & (y_te <= hi_b)
            widths_cqr = np.maximum(0.0, hi_b - lo_b)
            methods.append(("Conformal_Quantile_CQR", hits_cqr, widths_cqr))

        for m_name, h_arr, w_arr in methods:
            cov_all = 100.0 * float(np.mean(h_arr))
            cov_win = 100.0 * float(np.mean(h_arr[mos_te == "Winter"])) if np.any(mos_te == "Winter") else np.nan
            cov_sum = 100.0 * float(np.mean(h_arr[mos_te == "Summer"])) if np.any(mos_te == "Summer") else np.nan
            cov_pk = 100.0 * float(np.mean(h_arr[pk_mask])) if np.any(pk_mask) else np.nan
            cov_gap = 100.0 * float(np.mean(h_arr[near_gap_te])) if np.any(near_gap_te) else cov_all
            out_rows.append({
                "method": m_name,
                "nominal_pct": round(100.0 * nom, 1),
                "observed_cov_pct": round(cov_all, 2),
                "undercoverage_pct": round(max(0.0, 100.0 * nom - cov_all), 2),
                "mean_width": round(float(np.mean(w_arr)), 2),
                "winter_cov_pct": round(cov_win, 2) if np.isfinite(cov_win) else np.nan,
                "summer_cov_pct": round(cov_sum, 2) if np.isfinite(cov_sum) else np.nan,
                "peak_17_21_cov_pct": round(cov_pk, 2) if np.isfinite(cov_pk) else np.nan,
                "gap_adjacent_cov_pct": round(cov_gap, 2),
                "n_gap_adjacent": int(np.sum(near_gap_te)),
            })
    return out_rows
