#!/usr/bin/env python3
"""
Train/evaluate PM2.5 forecasting baselines on the masked Previous-Runs dataset.

Memory-lean revision: same model/data settings, with earlier release of large
temporary arrays between stages and horizons.

Expected dataset files
----------------------
<dataset-dir>/processed/
    samples_all_stations.npz
    sample_index.csv
    stations_selected.csv

The NPZ is expected to contain:
    X_hist              [N, 48, 10]
    X_hist_mask         [N, 48, 10]
    X_weather_fc        [N, 24, 6]
    X_weather_fc_mask   [N, 24, 6]
    y                   [N, 24]
    y_mask              [N, 24]
    station_idx         [N]
    t0                  [N]
    target_start        [N]

Models
------
1. Persistence:
       y_hat(t+h) = most recent observed historical PM2.5

2. Same-hour-yesterday:
       y_hat(t+h) = PM2.5(t+h-24h)
   If that history value is missing, fall back to persistence.

3. Ridge:
   24 independent horizon-specific regressors.

4. XGBoost:
   24 independent horizon-specific regressors with validation-based
   early stopping where supported by the installed xgboost version.

Missing data
------------
- Input feature mean/std are fitted using TRAIN observed values only.
- Interpolated short-gap values remain usable, but their observation mask is 0.
- Remaining NaNs are replaced by 0 *after normalization*.
- Masks are concatenated as input features.
- Targets are NEVER imputed.
- Each horizon model is trained only on rows where y_mask[:, h] == 1.
- Metrics use y_mask and therefore ignore missing target labels.

Split
-----
Chronological by UNIQUE decision timestamp, shared across all stations:
    train = first 70%
    val   = next 15%
    test  = final 15%

This prevents the same date from appearing in different splits at different
stations.

Typical usage
-------------
python train_pm25_baselines.py \
    --dataset-dir datasets/hu_previous_runs \
    --out-dir results/baselines

Quick test without XGBoost:
python train_pm25_baselines.py \
    --dataset-dir datasets/hu_previous_runs \
    --out-dir results/baselines_quick \
    --skip-xgboost
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from sklearn.linear_model import Ridge


HIST_FEATURES = [
    "pm2_5",
    "pm10",
    "no2",
    "o3",
    "temperature_2m",
    "relative_humidity_2m",
    "pressure_msl",
    "precipitation",
    "wind_u_10m",
    "wind_v_10m",
]

FC_FEATURES = [
    "temperature_2m_fc",
    "relative_humidity_2m_fc",
    "pressure_msl_fc",
    "precipitation_fc",
    "wind_u_10m_fc",
    "wind_v_10m_fc",
]

PM25_HIST_INDEX = 0


def log(msg: str) -> None:
    print(f"[info] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def load_dataset(dataset_dir: Path):
    processed = dataset_dir / "processed"
    npz_path = processed / "samples_all_stations.npz"
    idx_path = processed / "sample_index.csv"

    if not npz_path.exists():
        raise RuntimeError(f"Missing {npz_path}")
    if not idx_path.exists():
        raise RuntimeError(f"Missing {idx_path}")

    z = np.load(npz_path, allow_pickle=False)
    required = {
        "X_hist",
        "X_hist_mask",
        "X_weather_fc",
        "X_weather_fc_mask",
        "y",
        "y_mask",
        "station_idx",
        "t0",
    }
    missing = required - set(z.files)
    if missing:
        raise RuntimeError(
            f"{npz_path} is missing arrays: {sorted(missing)}; "
            f"available={z.files}"
        )

    data = {k: z[k] for k in required}
    for k in ["X_static_context", "X_calendar_fc"]:
        if k in z.files:
            data[k] = z[k]

    index = pd.read_csv(idx_path)
    if len(index) != len(data["y"]):
        raise RuntimeError(
            f"sample_index.csv has {len(index)} rows, "
            f"but NPZ has {len(data['y'])} samples."
        )

    # Use the NPZ timestamp as canonical ordering/time source.
    t0 = pd.to_datetime(data["t0"])
    index = index.copy()
    index["decision_time"] = t0

    return processed, data, index


def chronological_split(index: pd.DataFrame, train_frac=0.70, val_frac=0.15):
    times = np.array(sorted(pd.unique(index["decision_time"])))
    n = len(times)
    if n < 10:
        raise RuntimeError(f"Too few unique decision times for split: {n}")

    n_train = max(1, int(math.floor(n * train_frac)))
    n_val = max(1, int(math.floor(n * val_frac)))

    if n_train + n_val >= n:
        n_val = max(1, n - n_train - 1)

    train_times = set(times[:n_train])
    val_times = set(times[n_train:n_train + n_val])
    test_times = set(times[n_train + n_val:])

    t = index["decision_time"].to_numpy()
    train_mask = np.array([x in train_times for x in t], dtype=bool)
    val_mask = np.array([x in val_times for x in t], dtype=bool)
    test_mask = np.array([x in test_times for x in t], dtype=bool)

    if not train_mask.any() or not val_mask.any() or not test_mask.any():
        raise RuntimeError("One chronological split is empty.")

    info = {
        "unique_times_total": int(n),
        "train_unique_times": int(len(train_times)),
        "val_unique_times": int(len(val_times)),
        "test_unique_times": int(len(test_times)),
        "train_start": str(times[0]),
        "train_end": str(times[n_train - 1]),
        "val_start": str(times[n_train]),
        "val_end": str(times[n_train + n_val - 1]),
        "test_start": str(times[n_train + n_val]),
        "test_end": str(times[-1]),
        "train_samples": int(train_mask.sum()),
        "val_samples": int(val_mask.sum()),
        "test_samples": int(test_mask.sum()),
    }

    return train_mask, val_mask, test_mask, info


def fit_feature_scaler(X, observed_mask, row_mask):
    """
    X: [N,T,F]
    observed_mask: same shape, 1 only for values originally observed.
    row_mask: train rows.

    Stats are feature-wise across N and T, using only originally observed,
    finite TRAIN values.
    """
    Xtr = X[row_mask]
    Mtr = observed_mask[row_mask].astype(bool)

    F = X.shape[-1]
    mean = np.zeros(F, dtype=np.float64)
    std = np.ones(F, dtype=np.float64)
    count = np.zeros(F, dtype=np.int64)

    for f in range(F):
        good = Mtr[..., f] & np.isfinite(Xtr[..., f])
        vals = Xtr[..., f][good]
        count[f] = len(vals)

        if len(vals) == 0:
            # Entire feature missing in all training samples.
            # 0/1 makes normalized placeholder 0; mask carries missingness.
            mean[f] = 0.0
            std[f] = 1.0
        else:
            mean[f] = float(np.mean(vals))
            sd = float(np.std(vals))
            std[f] = sd if sd > 1e-8 else 1.0

    return mean.astype(np.float32), std.astype(np.float32), count


def normalize_inputs(X, mean, std):
    Z = (X - mean.reshape(1, 1, -1)) / std.reshape(1, 1, -1)
    # Only now convert truly missing values to the neutral normalized value 0.
    Z = np.where(np.isfinite(Z), Z, 0.0)
    return Z.astype(np.float32)


def fit_static_scaler(X, row_mask):
    if X is None or X.shape[1] == 0:
        return np.zeros(0, np.float32), np.ones(0, np.float32)
    Xtr = X[row_mask].astype(np.float64, copy=False)
    mean = np.nanmean(Xtr, axis=0)
    std = np.nanstd(Xtr, axis=0)
    mean = np.where(np.isfinite(mean), mean, 0.0)
    std = np.where(np.isfinite(std) & (std > 1e-8), std, 1.0)
    return mean.astype(np.float32), std.astype(np.float32)


def normalize_static(X, mean, std):
    if X is None or X.shape[1] == 0:
        return np.zeros((0 if X is None else len(X), 0), dtype=np.float32)
    Z = (X - mean.reshape(1, -1)) / std.reshape(1, -1)
    return np.where(np.isfinite(Z), Z, 0.0).astype(np.float32)


def append_horizon_context(X, calendar_ctx, h):
    if calendar_ctx is None or calendar_ctx.shape[2] == 0:
        return X
    return np.concatenate([X, calendar_ctx[:, h, :]], axis=1).astype(np.float32, copy=False)


def build_tabular_features(
    X_hist,
    X_hist_mask,
    X_fc,
    X_fc_mask,
    station_idx,
    decision_times,
    hist_mean,
    hist_std,
    fc_mean,
    fc_std,
    station_values,
    static_context=None,
):
    hist_z = normalize_inputs(X_hist, hist_mean, hist_std)
    fc_z = normalize_inputs(X_fc, fc_mean, fc_std)

    N = len(X_hist)

    pieces = [
        hist_z.reshape(N, -1),
        X_hist_mask.astype(np.float32).reshape(N, -1),
        fc_z.reshape(N, -1),
        X_fc_mask.astype(np.float32).reshape(N, -1),
    ]

    # Station one-hot.
    station_to_col = {int(s): i for i, s in enumerate(station_values)}
    onehot = np.zeros((N, len(station_values)), dtype=np.float32)
    for i, s in enumerate(station_idx):
        col = station_to_col.get(int(s))
        if col is not None:
            onehot[i, col] = 1.0
    pieces.append(onehot)

    # Calendar seasonality from forecast decision time.
    dt = pd.to_datetime(decision_times)
    doy = np.asarray(dt.dayofyear, dtype=np.float32)
    hour = np.asarray(dt.hour, dtype=np.float32)

    cal = np.column_stack([
        np.sin(2 * np.pi * doy / 365.25),
        np.cos(2 * np.pi * doy / 365.25),
        np.sin(2 * np.pi * hour / 24.0),
        np.cos(2 * np.pi * hour / 24.0),
    ]).astype(np.float32)
    pieces.append(cal)

    # New station/location context. The legacy station one-hot and four
    # decision-time calendar features remain in place so context-mode none
    # exactly reproduces the original tabular baseline.
    if static_context is not None and static_context.shape[1] > 0:
        pieces.append(static_context.astype(np.float32, copy=False))

    return np.concatenate(pieces, axis=1).astype(np.float32, copy=False)


def latest_observed_pm25(X_hist, X_hist_mask, fallback):
    vals = X_hist[:, :, PM25_HIST_INDEX]
    mask = X_hist_mask[:, :, PM25_HIST_INDEX].astype(bool) & np.isfinite(vals)

    out = np.full(len(vals), float(fallback), dtype=np.float32)
    for i in range(len(vals)):
        good = np.flatnonzero(mask[i])
        if len(good):
            out[i] = vals[i, good[-1]]
    return out


def persistence_predictions(X_hist, X_hist_mask, horizon, fallback):
    last = latest_observed_pm25(X_hist, X_hist_mask, fallback)
    return np.repeat(last[:, None], horizon, axis=1).astype(np.float32)


def same_hour_yesterday_predictions(X_hist, X_hist_mask, horizon, fallback):
    """
    For target h=1..24 at decision t, use PM2.5(t+h-24).
    With a 48-h history t-47..t these correspond to indices 24..47.
    Missing corresponding history values fall back to persistence.
    """
    if X_hist.shape[1] < 48 or horizon != 24:
        raise RuntimeError(
            "same-hour-yesterday baseline currently assumes 48 h history "
            "and 24 h horizon."
        )

    p = persistence_predictions(
        X_hist, X_hist_mask, horizon=horizon, fallback=fallback
    )

    vals = X_hist[:, 24:48, PM25_HIST_INDEX]
    obs = (
        X_hist_mask[:, 24:48, PM25_HIST_INDEX].astype(bool)
        & np.isfinite(vals)
    )
    return np.where(obs, vals, p).astype(np.float32)


def masked_metrics(y_true, y_pred, y_mask):
    valid = (
        y_mask.astype(bool)
        & np.isfinite(y_true)
        & np.isfinite(y_pred)
    )
    if not valid.any():
        return {"mae": np.nan, "rmse": np.nan, "n": 0}

    err = y_pred[valid] - y_true[valid]
    return {
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "n": int(valid.sum()),
    }


def metrics_by_horizon(y_true, y_pred, y_mask, model_name):
    rows = []
    H = y_true.shape[1]

    for h in range(H):
        m = masked_metrics(
            y_true[:, h:h+1],
            y_pred[:, h:h+1],
            y_mask[:, h:h+1],
        )
        rows.append({
            "model": model_name,
            "horizon_h": h + 1,
            **m,
        })

    return rows


def fit_ridge_24(
    X_train, y_train, mask_train, X_val, X_test, alpha,
    calendar_train=None, calendar_val=None, calendar_test=None,
):
    H = y_train.shape[1]
    pred_val = np.full((len(X_val), H), np.nan, dtype=np.float32)
    pred_test = np.full((len(X_test), H), np.nan, dtype=np.float32)
    valid_train_counts = []

    for h in range(H):
        good = mask_train[:, h].astype(bool) & np.isfinite(y_train[:, h])
        valid_train_counts.append(int(good.sum()))

        if good.sum() < 20:
            warn(f"Ridge horizon +{h+1}: only {good.sum()} targets; skipping.")
            continue

        Xtr_h = append_horizon_context(X_train, calendar_train, h)
        Xva_h = append_horizon_context(X_val, calendar_val, h)
        Xte_h = append_horizon_context(X_test, calendar_test, h)

        model = Ridge(alpha=alpha)
        model.fit(Xtr_h[good], y_train[good, h])
        pred_val[:, h] = model.predict(Xva_h).astype(np.float32)
        pred_test[:, h] = model.predict(Xte_h).astype(np.float32)

        del model, Xtr_h, Xva_h, Xte_h, good
        gc.collect()

    return pred_val, pred_test, valid_train_counts


def import_xgboost():
    try:
        import xgboost as xgb
        return xgb
    except ImportError as exc:
        raise RuntimeError(
            "xgboost is not installed. Run: pip install xgboost "
            "or use --skip-xgboost."
        ) from exc


def fit_xgboost_24(
    X_train,
    y_train,
    mask_train,
    X_val,
    y_val,
    mask_val,
    X_test,
    n_estimators,
    learning_rate,
    max_depth,
    min_child_weight,
    subsample,
    colsample_bytree,
    reg_lambda,
    n_jobs,
    calendar_train=None,
    calendar_val=None,
    calendar_test=None,
):
    xgb = import_xgboost()

    H = y_train.shape[1]
    pred_val = np.full((len(X_val), H), np.nan, dtype=np.float32)
    pred_test = np.full((len(X_test), H), np.nan, dtype=np.float32)
    best_iterations = []

    for h in range(H):
        tr_good = mask_train[:, h].astype(bool) & np.isfinite(y_train[:, h])
        va_good = mask_val[:, h].astype(bool) & np.isfinite(y_val[:, h])

        if tr_good.sum() < 20:
            warn(f"XGBoost horizon +{h+1}: only {tr_good.sum()} targets; skipping.")
            best_iterations.append(None)
            continue

        Xtr_h = append_horizon_context(X_train, calendar_train, h)
        Xva_h = append_horizon_context(X_val, calendar_val, h)
        Xte_h = append_horizon_context(X_test, calendar_test, h)

        params = dict(
            n_estimators=n_estimators,
            learning_rate=learning_rate,
            max_depth=max_depth,
            min_child_weight=min_child_weight,
            subsample=subsample,
            colsample_bytree=colsample_bytree,
            reg_lambda=reg_lambda,
            objective="reg:squarederror",
            eval_metric="mae",
            tree_method="hist",
            n_jobs=n_jobs,
            random_state=42 + h,
        )

        # xgboost changed early-stopping API between versions. Try the modern
        # constructor form first, then gracefully fall back.
        model = None
        try:
            model = xgb.XGBRegressor(
                **params,
                early_stopping_rounds=50,
            )
            if va_good.sum() >= 20:
                model.fit(
                    Xtr_h[tr_good],
                    y_train[tr_good, h],
                    eval_set=[(Xva_h[va_good], y_val[va_good, h])],
                    verbose=False,
                )
            else:
                model.fit(
                    Xtr_h[tr_good],
                    y_train[tr_good, h],
                    verbose=False,
                )
        except TypeError:
            model = xgb.XGBRegressor(**params)
            fit_kwargs = {"verbose": False}
            if va_good.sum() >= 20:
                fit_kwargs["eval_set"] = [
                    (Xva_h[va_good], y_val[va_good, h])
                ]
                fit_kwargs["early_stopping_rounds"] = 50
            model.fit(
                Xtr_h[tr_good],
                y_train[tr_good, h],
                **fit_kwargs,
            )

        pred_val[:, h] = model.predict(Xva_h).astype(np.float32)
        pred_test[:, h] = model.predict(Xte_h).astype(np.float32)

        best_it = getattr(model, "best_iteration", None)
        if best_it is not None:
            try:
                best_it = int(best_it)
            except Exception:
                best_it = None
        best_iterations.append(best_it)

        if (h + 1) % 4 == 0 or h == 0:
            log(
                f"XGBoost horizon +{h+1:02d}: "
                f"train labels={int(tr_good.sum())}, "
                f"val labels={int(va_good.sum())}, "
                f"best_iteration={best_it}"
            )

        del model, Xtr_h, Xva_h, Xte_h, tr_good, va_good
        gc.collect()

    return pred_val, pred_test, best_iterations


def save_horizon_plot(horizon_df: pd.DataFrame, metric: str, out: Path):
    fig, ax = plt.subplots(figsize=(9, 5))
    for model, g in horizon_df.groupby("model"):
        g = g.sort_values("horizon_h")
        ax.plot(g["horizon_h"], g[metric], marker="o", markersize=3, label=model)

    ax.set_xlabel("Forecast horizon [h]")
    ax.set_ylabel(metric.upper())
    ax.set_title(f"{metric.upper()} by forecast horizon")
    ax.set_xticks(range(1, 25))
    ax.grid(True, alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=160)
    plt.close(fig)


def per_station_metrics(
    index_test,
    station_idx_test,
    y_test,
    y_mask_test,
    predictions,
):
    rows = []

    # Use station_id from sample_index if present; otherwise numerical index.
    if "station_id" in index_test.columns:
        station_labels = index_test["station_id"].astype(str).to_numpy()
    else:
        station_labels = station_idx_test.astype(str)

    for model_name, pred in predictions.items():
        for sid in sorted(pd.unique(station_labels)):
            rows_mask = station_labels == sid
            m = masked_metrics(
                y_test[rows_mask],
                pred[rows_mask],
                y_mask_test[rows_mask],
            )
            rows.append({
                "model": model_name,
                "station_id": sid,
                **m,
            })

    return pd.DataFrame(rows)


def parse_args():
    p = argparse.ArgumentParser()

    p.add_argument(
        "--dataset-dir",
        default="datasets/hu_previous_runs",
    )
    p.add_argument(
        "--out-dir",
        default="results/pm25_baselines",
    )

    p.add_argument("--train-frac", type=float, default=0.70)
    p.add_argument("--val-frac", type=float, default=0.15)

    p.add_argument("--ridge-alpha", type=float, default=10.0)
    p.add_argument(
        "--context-mode",
        choices=["none", "calendar", "static", "all"],
        default="all",
        help=(
            "Context ablation: none=legacy features, calendar=target-hour calendar only, "
            "static=station/location metadata only, all=both."
        ),
    )

    p.add_argument("--skip-xgboost", action="store_true")
    p.add_argument("--xgb-n-estimators", type=int, default=1500)
    p.add_argument("--xgb-learning-rate", type=float, default=0.04)
    p.add_argument("--xgb-max-depth", type=int, default=5)
    p.add_argument("--xgb-min-child-weight", type=float, default=3.0)
    p.add_argument("--xgb-subsample", type=float, default=0.85)
    p.add_argument("--xgb-colsample-bytree", type=float, default=0.80)
    p.add_argument("--xgb-reg-lambda", type=float, default=2.0)
    p.add_argument("--xgb-n-jobs", type=int, default=4)

    return p.parse_args()


def main():
    args = parse_args()

    dataset_dir = Path(args.dataset_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    processed, d, index = load_dataset(dataset_dir)

    X_hist = d["X_hist"].astype(np.float32, copy=False)
    X_hist_mask = d["X_hist_mask"].astype(np.float32, copy=False)
    X_fc = d["X_weather_fc"].astype(np.float32, copy=False)
    X_fc_mask = d["X_weather_fc_mask"].astype(np.float32, copy=False)
    y = d["y"].astype(np.float32, copy=False)
    y_mask = d["y_mask"].astype(np.float32, copy=False)
    station_idx = d["station_idx"].astype(np.int32, copy=False)
    decision_times = d["t0"]

    use_static = args.context_mode in {"static", "all"}
    use_calendar = args.context_mode in {"calendar", "all"}

    if use_static and "X_static_context" not in d:
        raise RuntimeError(
            "--context-mode requires X_static_context, but it is missing. "
            "Run add_pm25_context_features.py first."
        )
    if use_calendar and "X_calendar_fc" not in d:
        raise RuntimeError(
            "--context-mode requires X_calendar_fc, but it is missing. "
            "Run add_pm25_context_features.py first."
        )

    raw_static = (
        d["X_static_context"].astype(np.float32, copy=False)
        if use_static else np.zeros((len(y), 0), dtype=np.float32)
    )
    calendar_ctx = (
        d["X_calendar_fc"].astype(np.float32, copy=False)
        if use_calendar else np.zeros((len(y), y.shape[1], 0), dtype=np.float32)
    )

    if raw_static.shape[0] != len(y):
        raise RuntimeError(f"X_static_context shape mismatch: {raw_static.shape}")
    if calendar_ctx.shape[:2] != y.shape:
        raise RuntimeError(f"X_calendar_fc shape mismatch: {calendar_ctx.shape} vs y={y.shape}")

    # Drop duplicate dictionary references so source arrays can be freed later.
    del d
    gc.collect()

    if y.shape[1] != 24:
        raise RuntimeError(f"Expected 24-hour target, got {y.shape}")

    log(f"samples       : {len(y):,}")
    log(f"X_hist        : {X_hist.shape}")
    log(f"X_weather_fc  : {X_fc.shape}")
    log(f"y             : {y.shape}")
    log(f"context mode  : {args.context_mode}")
    log(f"static ctx    : {raw_static.shape}")
    log(f"calendar ctx  : {calendar_ctx.shape}")
    log(
        f"target labels : {int(y_mask.sum()):,}/"
        f"{y_mask.size:,} observed "
        f"({100.0 * y_mask.mean():.2f}%)"
    )

    train_rows, val_rows, test_rows, split_info = chronological_split(
        index,
        train_frac=args.train_frac,
        val_frac=args.val_frac,
    )

    log(
        f"split samples : train={train_rows.sum():,}, "
        f"val={val_rows.sum():,}, test={test_rows.sum():,}"
    )
    log(
        f"split dates   : train {split_info['train_start']} -> "
        f"{split_info['train_end']}"
    )
    log(
        f"                val   {split_info['val_start']} -> "
        f"{split_info['val_end']}"
    )
    log(
        f"                test  {split_info['test_start']} -> "
        f"{split_info['test_end']}"
    )

    (out_dir / "split.json").write_text(
        json.dumps(split_info, indent=2)
    )

    # Fit scalers ONLY on train observed values.
    hist_mean, hist_std, hist_count = fit_feature_scaler(
        X_hist, X_hist_mask, train_rows
    )
    fc_mean, fc_std, fc_count = fit_feature_scaler(
        X_fc, X_fc_mask, train_rows
    )
    static_mean, static_std = fit_static_scaler(raw_static, train_rows)
    static_context = normalize_static(raw_static, static_mean, static_std)

    scaler_info = {
        "history": {
            name: {
                "mean": float(hist_mean[i]),
                "std": float(hist_std[i]),
                "observed_train_values": int(hist_count[i]),
            }
            for i, name in enumerate(HIST_FEATURES)
        },
        "forecast": {
            name: {
                "mean": float(fc_mean[i]),
                "std": float(fc_std[i]),
                "observed_train_values": int(fc_count[i]),
            }
            for i, name in enumerate(FC_FEATURES)
        },
        "static_context": {
            "mean": static_mean.tolist(),
            "std": static_std.tolist(),
            "enabled": use_static,
        },
    }
    (out_dir / "scalers.json").write_text(
        json.dumps(scaler_info, indent=2)
    )

    station_values = sorted(np.unique(station_idx).tolist())

    X_tab = build_tabular_features(
        X_hist=X_hist,
        X_hist_mask=X_hist_mask,
        X_fc=X_fc,
        X_fc_mask=X_fc_mask,
        station_idx=station_idx,
        decision_times=decision_times,
        hist_mean=hist_mean,
        hist_std=hist_std,
        fc_mean=fc_mean,
        fc_std=fc_std,
        station_values=station_values,
        static_context=static_context,
    )

    log(f"tabular X     : {X_tab.shape}")

    # Keep only the split matrices. The full unsplit copies are no longer needed.
    tabular_feature_count_base = int(X_tab.shape[1])
    calendar_context_dim_per_horizon = int(calendar_ctx.shape[2])

    Xtr, Xva, Xte = X_tab[train_rows], X_tab[val_rows], X_tab[test_rows]
    Ctr, Cva, Cte = calendar_ctx[train_rows], calendar_ctx[val_rows], calendar_ctx[test_rows]
    ytr, yva, yte = y[train_rows], y[val_rows], y[test_rows]
    mtr, mva, mte = y_mask[train_rows], y_mask[val_rows], y_mask[test_rows]

    del X_tab
    del calendar_ctx
    del raw_static
    del static_context
    gc.collect()

    # Training fallback for persistence if a history window has no observed PM2.5.
    train_pm25_vals = X_hist[train_rows, :, PM25_HIST_INDEX]
    train_pm25_obs = (
        X_hist_mask[train_rows, :, PM25_HIST_INDEX].astype(bool)
        & np.isfinite(train_pm25_vals)
    )
    if train_pm25_obs.any():
        pm25_fallback = float(np.median(train_pm25_vals[train_pm25_obs]))
    else:
        # Extremely unlikely, but robust fallback from labels.
        label_good = mtr.astype(bool) & np.isfinite(ytr)
        pm25_fallback = float(np.nanmedian(ytr[label_good]))

    log(f"persistence fallback PM2.5: {pm25_fallback:.3f}")

    predictions_val = {}
    predictions_test = {}

    # -------------------------------------------------------------------------
    # Baseline 1: persistence
    # -------------------------------------------------------------------------
    p_val = persistence_predictions(
        X_hist[val_rows], X_hist_mask[val_rows], 24, pm25_fallback
    )
    p_test = persistence_predictions(
        X_hist[test_rows], X_hist_mask[test_rows], 24, pm25_fallback
    )
    predictions_val["persistence"] = p_val
    predictions_test["persistence"] = p_test

    # -------------------------------------------------------------------------
    # Baseline 2: same hour yesterday
    # -------------------------------------------------------------------------
    sy_val = same_hour_yesterday_predictions(
        X_hist[val_rows], X_hist_mask[val_rows], 24, pm25_fallback
    )
    sy_test = same_hour_yesterday_predictions(
        X_hist[test_rows], X_hist_mask[test_rows], 24, pm25_fallback
    )
    predictions_val["same_hour_yesterday"] = sy_val
    predictions_test["same_hour_yesterday"] = sy_test

    # These large source tensors are no longer needed after the simple baselines.
    del X_hist
    del X_hist_mask
    del X_fc
    del X_fc_mask
    gc.collect()

    # -------------------------------------------------------------------------
    # Ridge, 24 horizon-specific models
    # -------------------------------------------------------------------------
    t = time.perf_counter()
    ridge_val, ridge_test, ridge_counts = fit_ridge_24(
        Xtr, ytr, mtr, Xva, Xte, alpha=args.ridge_alpha,
        calendar_train=Ctr, calendar_val=Cva, calendar_test=Cte,
    )
    log(f"Ridge training: {time.perf_counter() - t:.1f}s")
    predictions_val["ridge"] = ridge_val
    predictions_test["ridge"] = ridge_test

    # -------------------------------------------------------------------------
    # XGBoost, 24 horizon-specific models
    # -------------------------------------------------------------------------
    xgb_best_iterations = None
    if not args.skip_xgboost:
        t = time.perf_counter()
        xgb_val, xgb_test, xgb_best_iterations = fit_xgboost_24(
            X_train=Xtr,
            y_train=ytr,
            mask_train=mtr,
            X_val=Xva,
            y_val=yva,
            mask_val=mva,
            X_test=Xte,
            n_estimators=args.xgb_n_estimators,
            learning_rate=args.xgb_learning_rate,
            max_depth=args.xgb_max_depth,
            min_child_weight=args.xgb_min_child_weight,
            subsample=args.xgb_subsample,
            colsample_bytree=args.xgb_colsample_bytree,
            reg_lambda=args.xgb_reg_lambda,
            n_jobs=args.xgb_n_jobs,
            calendar_train=Ctr,
            calendar_val=Cva,
            calendar_test=Cte,
        )
        log(f"XGBoost training: {time.perf_counter() - t:.1f}s")
        predictions_val["xgboost"] = xgb_val
        predictions_test["xgboost"] = xgb_test

    # -------------------------------------------------------------------------
    # Metrics
    # -------------------------------------------------------------------------
    overall_rows = []
    horizon_rows = []

    for split_name, yy, mm, preds in [
        ("val", yva, mva, predictions_val),
        ("test", yte, mte, predictions_test),
    ]:
        for model_name, pred in preds.items():
            met = masked_metrics(yy, pred, mm)
            overall_rows.append({
                "split": split_name,
                "model": model_name,
                **met,
            })

            hh = metrics_by_horizon(yy, pred, mm, model_name)
            for row in hh:
                row["split"] = split_name
            horizon_rows.extend(hh)

    overall_df = pd.DataFrame(overall_rows)
    horizon_df = pd.DataFrame(horizon_rows)

    overall_df.to_csv(out_dir / "metrics_overall.csv", index=False)
    horizon_df.to_csv(out_dir / "metrics_by_horizon.csv", index=False)

    station_df = per_station_metrics(
        index_test=index.loc[test_rows].reset_index(drop=True),
        station_idx_test=station_idx[test_rows],
        y_test=yte,
        y_mask_test=mte,
        predictions=predictions_test,
    )
    station_df.to_csv(out_dir / "metrics_by_station.csv", index=False)

    test_horizon_df = horizon_df[horizon_df["split"] == "test"].copy()
    save_horizon_plot(
        test_horizon_df,
        "mae",
        out_dir / "test_mae_by_horizon.png",
    )
    save_horizon_plot(
        test_horizon_df,
        "rmse",
        out_dir / "test_rmse_by_horizon.png",
    )

    # Save predictions for later plots/error analysis/GRU comparison.
    pred_npz = {
        "y_test": yte,
        "y_test_mask": mte,
        "station_idx_test": station_idx[test_rows],
        "t0_test": decision_times[test_rows],
    }
    for name, pred in predictions_test.items():
        pred_npz[f"pred_{name}"] = pred

    np.savez_compressed(
        out_dir / "test_predictions.npz",
        **pred_npz,
    )

    config = vars(args).copy()
    config["ridge_valid_train_labels_by_horizon"] = ridge_counts
    config["xgb_best_iterations"] = xgb_best_iterations
    config["tabular_feature_count_base"] = tabular_feature_count_base
    config["calendar_context_dim_per_horizon"] = calendar_context_dim_per_horizon
    config["tabular_feature_count_effective_per_horizon"] = int(
        tabular_feature_count_base + calendar_context_dim_per_horizon
    )
    config["pm25_persistence_fallback"] = pm25_fallback

    (out_dir / "run_config.json").write_text(
        json.dumps(config, indent=2)
    )

    # Console summary.
    test_summary = (
        overall_df[overall_df["split"] == "test"]
        .sort_values("mae")
        [["model", "mae", "rmse", "n"]]
    )

    print()
    print("TEST RESULTS")
    print(test_summary.to_string(index=False))
    print()
    log(f"results saved to: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
