#!/usr/bin/env python3
"""
Optimized XGBoost PM2.5 training.

Differences vs the first baseline:
- lower-dimensional engineered features instead of flattening all 1265 values
- horizon-aware future weather: only weather up to the target horizon
- explicit PM2.5 lag/rolling features
- optional Optuna hyperparameter search on validation MAE
- 24 horizon-specific models with early stopping
- target masks respected throughout

Typical overnight run:
python train_pm25_xgb_optimized.py \
    --dataset-dir datasets/hu_previous_runs \
    --out-dir results/xgb_optimized \
    --optuna-trials 50 \
    --xgb-n-jobs 6
"""

from __future__ import annotations

import argparse, json, math, time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error
import xgboost as xgb


HIST_FEATURES = [
    "pm2_5", "pm10", "no2", "o3",
    "temperature_2m", "relative_humidity_2m", "pressure_msl",
    "precipitation", "wind_u_10m", "wind_v_10m",
]
FC_FEATURES = [
    "temperature_2m_fc", "relative_humidity_2m_fc", "pressure_msl_fc",
    "precipitation_fc", "wind_u_10m_fc", "wind_v_10m_fc",
]


def log(s): print(f"[info] {s}", flush=True)


def load_data(dataset_dir):
    p = Path(dataset_dir) / "processed"
    z = np.load(p / "samples_all_stations.npz", allow_pickle=False)
    idx = pd.read_csv(p / "sample_index.csv")
    idx["decision_time"] = pd.to_datetime(z["t0"])
    return z, idx


def split(idx, train_frac=.70, val_frac=.15):
    times = np.array(sorted(pd.unique(idx["decision_time"])))
    nt = int(np.floor(len(times)*train_frac))
    nv = int(np.floor(len(times)*val_frac))
    trt = set(times[:nt]); vat = set(times[nt:nt+nv]); tet = set(times[nt+nv:])
    a = idx["decision_time"].to_numpy()
    return (
        np.array([x in trt for x in a]),
        np.array([x in vat for x in a]),
        np.array([x in tet for x in a]),
    )


def nanstats(v):
    if np.all(~np.isfinite(v)):
        return [np.nan]*5
    return [
        np.nanmean(v), np.nanstd(v), np.nanmin(v), np.nanmax(v), np.nanmedian(v)
    ]


def latest_finite(arr, mask, col, lag):
    # lag 0 = latest history hour, lag 1 = one hour earlier, ...
    i = arr.shape[1] - 1 - lag
    if i < 0:
        return np.full(len(arr), np.nan, np.float32)
    x = arr[:, i, col]
    m = mask[:, i, col].astype(bool) & np.isfinite(x)
    out = np.full(len(arr), np.nan, np.float32)
    out[m] = x[m]
    return out


def engineer_features(Xh, Mh, Xf, Mf, station_idx, t0, horizon):
    """
    Build horizon-specific compact features.
    """
    N = len(Xh)
    cols = []

    # Exact lags for all history variables.
    for f in range(Xh.shape[2]):
        for lag in [0, 1, 2, 3, 6, 12, 24, 36, 47]:
            cols.append(latest_finite(Xh, Mh, f, lag))

    # Rolling summaries over history windows.
    for f in range(Xh.shape[2]):
        for w in [3, 6, 12, 24, 48]:
            x = Xh[:, -w:, f].copy()
            obs = Mh[:, -w:, f].astype(bool)
            x[~obs] = np.nan
            cols += [
                np.nanmean(x, axis=1),
                np.nanstd(x, axis=1),
                np.nanmin(x, axis=1),
                np.nanmax(x, axis=1),
            ]

    # Current target-horizon weather.
    hidx = horizon - 1
    for f in range(Xf.shape[2]):
        v = Xf[:, hidx, f].copy()
        v[~Mf[:, hidx, f].astype(bool)] = np.nan
        cols.append(v)

    # Weather trajectory summaries from +1 through +h.
    for f in range(Xf.shape[2]):
        x = Xf[:, :horizon, f].copy()
        obs = Mf[:, :horizon, f].astype(bool)
        x[~obs] = np.nan
        cols += [
            np.nanmean(x, axis=1),
            np.nanstd(x, axis=1),
            np.nanmin(x, axis=1),
            np.nanmax(x, axis=1),
        ]

    # Missingness fractions.
    cols.append(1.0 - Mh.mean(axis=(1,2)))
    cols.append(1.0 - Mf[:, :horizon].mean(axis=(1,2)))

    # Station as numeric categorical proxy; XGBoost trees can split on it.
    cols.append(station_idx.astype(np.float32))

    dt = pd.to_datetime(t0)
    doy = np.asarray(dt.dayofyear, np.float32)
    hour = np.asarray(dt.hour, np.float32)
    cols += [
        np.sin(2*np.pi*doy/365.25),
        np.cos(2*np.pi*doy/365.25),
        np.sin(2*np.pi*hour/24.0),
        np.cos(2*np.pi*hour/24.0),
        np.full(N, horizon/24.0, np.float32),
    ]

    X = np.column_stack(cols).astype(np.float32)
    return X


def metrics(y, pred, mask):
    good = mask.astype(bool) & np.isfinite(y) & np.isfinite(pred)
    e = pred[good] - y[good]
    return {
        "mae": float(np.mean(np.abs(e))),
        "rmse": float(np.sqrt(np.mean(e**2))),
        "median_absolute_error": float(np.median(np.abs(e))),
        "n": int(good.sum()),
    }


def objective_factory(z, tr, va, params_base, horizons, n_jobs):
    Xh = z["X_hist"].astype(np.float32)
    Mh = z["X_hist_mask"].astype(np.float32)
    Xf = z["X_weather_fc"].astype(np.float32)
    Mf = z["X_weather_fc_mask"].astype(np.float32)
    y = z["y"].astype(np.float32)
    ym = z["y_mask"].astype(np.float32)
    sid = z["station_idx"].astype(np.int32)
    t0 = z["t0"]

    def objective(trial):
        params = dict(params_base)
        params.update({
            "max_depth": trial.suggest_int("max_depth", 3, 8),
            "learning_rate": trial.suggest_float("learning_rate", 0.015, 0.12, log=True),
            "min_child_weight": trial.suggest_float("min_child_weight", 1.0, 12.0, log=True),
            "subsample": trial.suggest_float("subsample", 0.65, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.55, 1.0),
            "reg_lambda": trial.suggest_float("reg_lambda", 0.3, 10.0, log=True),
            "reg_alpha": trial.suggest_float("reg_alpha", 1e-4, 2.0, log=True),
            "gamma": trial.suggest_float("gamma", 0.0, 2.0),
        })

        maes = []
        for h in horizons:
            X = engineer_features(Xh, Mh, Xf, Mf, sid, t0, h)
            good_tr = tr & ym[:, h-1].astype(bool) & np.isfinite(y[:, h-1])
            good_va = va & ym[:, h-1].astype(bool) & np.isfinite(y[:, h-1])

            model = xgb.XGBRegressor(
                **params,
                n_estimators=1200,
                objective="reg:squarederror",
                eval_metric="mae",
                tree_method="hist",
                n_jobs=n_jobs,
                random_state=100+h,
                early_stopping_rounds=50,
            )
            model.fit(
                X[good_tr], y[good_tr, h-1],
                eval_set=[(X[good_va], y[good_va, h-1])],
                verbose=False,
            )
            pred = model.predict(X[good_va])
            maes.append(mean_absolute_error(y[good_va, h-1], pred))

        return float(np.mean(maes))

    return objective


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset-dir", default="datasets/hu_previous_runs")
    p.add_argument("--out-dir", default="results/xgb_optimized")
    p.add_argument("--train-frac", type=float, default=.70)
    p.add_argument("--val-frac", type=float, default=.15)
    p.add_argument("--optuna-trials", type=int, default=0)
    p.add_argument("--xgb-n-jobs", type=int, default=6)
    p.add_argument("--n-estimators", type=int, default=1500)
    return p.parse_args()


def main():
    args = parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    z, idx = load_data(args.dataset_dir)
    tr, va, te = split(idx, args.train_frac, args.val_frac)

    Xh = z["X_hist"].astype(np.float32)
    Mh = z["X_hist_mask"].astype(np.float32)
    Xf = z["X_weather_fc"].astype(np.float32)
    Mf = z["X_weather_fc_mask"].astype(np.float32)
    y = z["y"].astype(np.float32)
    ym = z["y_mask"].astype(np.float32)
    sid = z["station_idx"].astype(np.int32)
    t0 = z["t0"]

    params = dict(
        max_depth=5,
        learning_rate=0.035,
        min_child_weight=3.0,
        subsample=.85,
        colsample_bytree=.80,
        reg_lambda=2.0,
        reg_alpha=.02,
        gamma=.0,
    )

    if args.optuna_trials > 0:
        try:
            import optuna
        except ImportError:
            raise RuntimeError("Run: pip install optuna")

        study = optuna.create_study(direction="minimize")
        objective = objective_factory(
            z, tr, va, params,
            horizons=[1, 4, 8, 12, 18, 24],
            n_jobs=args.xgb_n_jobs,
        )
        study.optimize(objective, n_trials=args.optuna_trials)
        params.update(study.best_params)
        (out / "optuna_best.json").write_text(
            json.dumps({
                "best_value": study.best_value,
                "best_params": study.best_params,
            }, indent=2)
        )
        log(f"Optuna best representative-horizon MAE: {study.best_value:.4f}")
        log(f"Best params: {study.best_params}")

    preds = np.full_like(y, np.nan, dtype=np.float32)
    rows = []

    tstart = time.perf_counter()

    for h in range(1, 25):
        X = engineer_features(Xh, Mh, Xf, Mf, sid, t0, h)

        good_tr = tr & ym[:, h-1].astype(bool) & np.isfinite(y[:, h-1])
        good_va = va & ym[:, h-1].astype(bool) & np.isfinite(y[:, h-1])
        good_te = te & ym[:, h-1].astype(bool) & np.isfinite(y[:, h-1])

        model = xgb.XGBRegressor(
            **params,
            n_estimators=args.n_estimators,
            objective="reg:squarederror",
            eval_metric="mae",
            tree_method="hist",
            n_jobs=args.xgb_n_jobs,
            random_state=200+h,
            early_stopping_rounds=60,
        )

        model.fit(
            X[good_tr], y[good_tr, h-1],
            eval_set=[(X[good_va], y[good_va, h-1])],
            verbose=False,
        )

        pred = model.predict(X[te])
        preds[te, h-1] = pred

        m = metrics(
            y[te, h-1:h],
            preds[te, h-1:h],
            ym[te, h-1:h],
        )
        m.update({
            "horizon_h": h,
            "best_iteration": getattr(model, "best_iteration", None),
            "n_features": int(X.shape[1]),
        })
        rows.append(m)

        log(
            f"h+{h:02d}: MAE={m['mae']:.4f}, RMSE={m['rmse']:.4f}, "
            f"best_iter={m['best_iteration']}, features={X.shape[1]}"
        )

    test_met = metrics(y[te], preds[te], ym[te])
    elapsed = time.perf_counter() - tstart

    pd.DataFrame(rows).to_csv(out / "metrics_by_horizon.csv", index=False)
    np.savez_compressed(
        out / "test_predictions.npz",
        y_test=y[te],
        y_test_mask=ym[te],
        pred_xgb_optimized=preds[te],
        station_idx_test=sid[te],
        t0_test=t0[te],
    )

    summary = {
        "test": test_met,
        "params": params,
        "seconds": elapsed,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    print()
    print("OPTIMIZED XGBOOST TEST RESULTS")
    print(f"MAE       : {test_met['mae']:.6f}")
    print(f"RMSE      : {test_met['rmse']:.6f}")
    print(f"Median AE : {test_met['median_absolute_error']:.6f}")
    print(f"N         : {test_met['n']:,}")
    print()


if __name__ == "__main__":
    main()
