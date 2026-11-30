"""
GridSense Real Telemetry Forecasting Benchmark Runner.

Executes chronological, leakage-free benchmark comparison on real telemetry (train_telemetry.csv, 4,000 records).
Evaluates 7 distinct forecasting models:
1. Persistence (Naive Last-Value: y_hat(t) = y(t-1))
2. Moving Average (MA-4: mean of previous 4 hours)
3. Ordinary Least Squares (OLS Linear Regression)
4. Ridge Regression (L2 Regularization with alpha=10.0)
5. Random Forest Regressor (n_estimators=100)
6. Multi-Layer Perceptron (MLP Neural Network, 64-32 architecture)
7. Gradient Boosted Decision Trees (GBDT)

Metrics computed:
- Mean Absolute Error (MAE, kW)
- Root Mean Squared Error (RMSE, kW)
- Mean Absolute Percentage Error (MAPE, %)
- Coefficient of Determination (R^2)
- Execution Inference Latency (milliseconds per sample)
"""

import os
import json
import time
import pandas as pd
import numpy as np
from sklearn.linear_model import Ridge, LinearRegression
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def run_benchmark():
    data_path = "train_telemetry.csv"
    if not os.path.exists(data_path):
        raise FileNotFoundError(f"Missing {data_path}")

    df = pd.read_csv(data_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values("timestamp").reset_index(drop=True)

    # In train_telemetry.csv:
    # timestamp, ambient_temp_c, humidity_pct, solar_irradiance_wm2, target_demand_kw
    target_col = "target_demand_kw"

    print(f"Loaded {len(df)} chronological records from {df['timestamp'].min()} to {df['timestamp'].max()}")

    # Feature Engineering (Strictly causal, no future leakage)
    df["hour"] = df["timestamp"].dt.hour
    df["sin_hour"] = np.sin(2.0 * np.pi * df["hour"] / 24.0)
    df["cos_hour"] = np.cos(2.0 * np.pi * df["hour"] / 24.0)
    df["lag_demand_1"] = df[target_col].shift(1)
    df["delta_demand_1"] = df["lag_demand_1"] - df[target_col].shift(2)
    df["is_peak_hour"] = df["hour"].apply(lambda h: 1.0 if 17 <= h <= 21 else 0.0)

    # Drop NaNs created by lagging
    df = df.dropna().reset_index(drop=True)

    feature_cols = [
        "ambient_temp_c",
        "humidity_pct",
        "solar_irradiance_wm2",
        "sin_hour",
        "cos_hour",
        "is_peak_hour",
        "lag_demand_1",
        "delta_demand_1"
    ]

    X = df[feature_cols].values
    y = df[target_col].values

    # Chronological 80/20 train/test split
    split_idx = int(len(df) * 0.80)
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]

    print(f"Chronological split: Train = {len(X_train)} samples, Test = {len(X_test)} samples")

    models = {
        "Persistence (Naive)": None,
        "Moving Average (MA-4)": None,
        "OLS Linear Regression": LinearRegression(),
        "Ridge Regression (alpha=10.0)": Ridge(alpha=10.0),
        "Random Forest (n=100)": RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42),
        "Multi-Layer Perceptron (MLP)": MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=300, random_state=42),
        "Gradient Boosted Trees (GBDT)": GradientBoostingRegressor(n_estimators=100, max_depth=5, random_state=42)
    }

    results = []

    print("-" * 95)
    print(f"| {'Model':<30} | {'MAE (kW)':<10} | {'RMSE (kW)':<10} | {'MAPE (%)':<10} | {'R^2':<8} | {'Latency (ms)':<12} |")
    print("-" * 95)

    for name, model in models.items():
        t0 = time.perf_counter()
        if name == "Persistence (Naive)":
            # y_hat(t) = lag_demand_1 (index 6 in feature_cols)
            y_pred = X_test[:, 6]
            latency_ms = (time.perf_counter() - t0) * 1000.0 / len(y_test)
        elif name == "Moving Average (MA-4)":
            all_demand = df[target_col].values
            ma_preds = []
            for idx in range(split_idx, len(df)):
                ma_preds.append(np.mean(all_demand[idx-4:idx]))
            y_pred = np.array(ma_preds)
            latency_ms = (time.perf_counter() - t0) * 1000.0 / len(y_test)
        else:
            model.fit(X_train, y_train)
            t_infer = time.perf_counter()
            y_pred = model.predict(X_test)
            latency_ms = (time.perf_counter() - t_infer) * 1000.0 / len(y_test)

        mae = float(mean_absolute_error(y_test, y_pred))
        rmse = float(np.sqrt(mean_squared_error(y_test, y_pred)))
        mape = float(np.mean(np.abs((y_test - y_pred) / y_test)) * 100.0)
        r2 = float(r2_score(y_test, y_pred))

        res_entry = {
            "model": name,
            "mae_kw": round(mae, 2),
            "rmse_kw": round(rmse, 2),
            "mape_pct": round(mape, 2),
            "r2_score": round(r2, 4),
            "latency_ms": round(latency_ms, 4)
        }
        results.append(res_entry)
        print(f"| {name:<30} | {mae:>10.2f} | {rmse:>10.2f} | {mape:>9.2f}% | {r2:>8.4f} | {latency_ms:>12.4f} |")

    print("-" * 95)

    # Save benchmark outputs
    res_df = pd.DataFrame(results)
    os.makedirs("experiments", exist_ok=True)
    res_df.to_csv("experiments/benchmark_results.csv", index=False)
    with open("experiments/benchmark_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\nBenchmark results successfully exported to experiments/benchmark_results.csv and .json")


if __name__ == "__main__":
    run_benchmark()
