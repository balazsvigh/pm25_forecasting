#!/usr/bin/env python3
"""
Seasonality / calendar diagnostic tool for the pooled PM2.5 forecasting dataset.

Reports
-------
DATA DISTRIBUTION:
  - PM2.5 distribution by month
  - PM2.5 distribution by season
  - PM2.5 distribution by split x month
  - PM2.5 distribution by split x season
  - PM2.5 distribution by country x month
  - PM2.5 distribution by country x season
  - threshold frequencies (>25, >50, >100, >200)

MODEL PERFORMANCE (if per-sample predictions are found):
  - MAE / Median AE / RMSE / bias by month
  - by season
  - by country x month
  - by country x season
  - by horizon x month
  - by horizon x season

Calendar assignment uses TARGET TIME, not decision time.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


MODEL_NAMES = [
    "persistence",
    "same_hour_yesterday",
    "ridge",
    "xgboost",
    "gru",
]


def season_from_month(month: np.ndarray) -> np.ndarray:
    m = np.asarray(month)
    out = np.empty(m.shape, dtype=object)
    out[np.isin(m, [12, 1, 2])] = "DJF"
    out[np.isin(m, [3, 4, 5])] = "MAM"
    out[np.isin(m, [6, 7, 8])] = "JJA"
    out[np.isin(m, [9, 10, 11])] = "SON"
    return out


def dist_stats(values: np.ndarray) -> dict:
    x = np.asarray(values, dtype=np.float64)
    x = x[np.isfinite(x)]

    if len(x) == 0:
        return {
            "n": 0,
            "mean": np.nan,
            "std": np.nan,
            "p50": np.nan,
            "p90": np.nan,
            "p95": np.nan,
            "p99": np.nan,
            "p99_5": np.nan,
            "p99_9": np.nan,
            "max": np.nan,
            "n_gt_25": 0,
            "pct_gt_25": np.nan,
            "n_gt_50": 0,
            "pct_gt_50": np.nan,
            "n_gt_100": 0,
            "pct_gt_100": np.nan,
            "n_gt_200": 0,
            "pct_gt_200": np.nan,
        }

    out = {
        "n": int(len(x)),
        "mean": float(np.mean(x)),
        "std": float(np.std(x)),
        "p50": float(np.percentile(x, 50)),
        "p90": float(np.percentile(x, 90)),
        "p95": float(np.percentile(x, 95)),
        "p99": float(np.percentile(x, 99)),
        "p99_5": float(np.percentile(x, 99.5)),
        "p99_9": float(np.percentile(x, 99.9)),
        "max": float(np.max(x)),
    }

    for thr in [25, 50, 100, 200]:
        n = int(np.sum(x > thr))
        out[f"n_gt_{thr}"] = n
        out[f"pct_gt_{thr}"] = 100.0 * n / len(x)

    return out


def error_stats(actual: np.ndarray, pred: np.ndarray) -> dict:
    actual = np.asarray(actual, dtype=np.float64)
    pred = np.asarray(pred, dtype=np.float64)

    valid = np.isfinite(actual) & np.isfinite(pred)
    a = actual[valid]
    p = pred[valid]

    if len(a) == 0:
        return {
            "n": 0,
            "mae": np.nan,
            "median_absolute_error": np.nan,
            "rmse": np.nan,
            "bias": np.nan,
        }

    e = p - a
    ae = np.abs(e)

    return {
        "n": int(len(a)),
        "mae": float(np.mean(ae)),
        "median_absolute_error": float(np.median(ae)),
        "rmse": float(np.sqrt(np.mean(e * e))),
        "bias": float(np.mean(e)),
    }


def build_split_labels(decision_time: pd.Series, train_end: str, val_end: str):
    t = pd.to_datetime(decision_time, utc=True)

    train_end_ts = pd.Timestamp(train_end, tz="UTC") + pd.Timedelta(
        hours=23, minutes=59, seconds=59
    )
    val_end_ts = pd.Timestamp(val_end, tz="UTC") + pd.Timedelta(
        hours=23, minutes=59, seconds=59
    )

    split = np.full(len(t), "test", dtype=object)
    split[t <= train_end_ts] = "train"
    split[(t > train_end_ts) & (t <= val_end_ts)] = "val"
    return split


def aggregate_distribution(df: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    rows = []
    for key, g in df.groupby(group_cols, sort=True, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        row = dict(zip(group_cols, key))
        row.update(dist_stats(g["actual_pm2_5"].to_numpy()))
        rows.append(row)
    return pd.DataFrame(rows)


def aggregate_errors(df: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    rows = []
    for key, g in df.groupby(group_cols, sort=True, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        row = dict(zip(group_cols, key))
        row.update(
            error_stats(
                g["actual_pm2_5"].to_numpy(),
                g["predicted_pm2_5"].to_numpy(),
            )
        )
        rows.append(row)
    return pd.DataFrame(rows)


def load_dataset(dataset_dir: Path, train_end: str, val_end: str):
    processed = dataset_dir / "processed"
    npz_path = processed / "samples_all_stations.npz"
    index_path = processed / "sample_index.csv"

    if not npz_path.exists():
        raise FileNotFoundError(npz_path)
    if not index_path.exists():
        raise FileNotFoundError(index_path)

    d = np.load(npz_path, mmap_mode="r")
    y = np.asarray(d["y"])
    y_mask = np.asarray(d["y_mask"])

    idx = pd.read_csv(index_path)

    if len(idx) != y.shape[0]:
        raise RuntimeError(
            f"sample_index rows={len(idx)} but dataset samples={y.shape[0]}"
        )

    if "decision_time_utc" in idx.columns:
        decision_time = pd.to_datetime(idx["decision_time_utc"], utc=True)
    elif "t0" in d.files:
        decision_time = pd.to_datetime(d["t0"], utc=True)
        idx["decision_time_utc"] = decision_time
    else:
        raise RuntimeError(
            "Need decision_time_utc in sample_index.csv or t0 in NPZ."
        )

    idx["split"] = build_split_labels(decision_time, train_end, val_end)

    sample_i, h0 = np.where(y_mask > 0)
    actual = y[sample_i, h0].astype(np.float32, copy=False)
    horizon_h = h0 + 1

    decision_obs = decision_time.iloc[sample_i].reset_index(drop=True)
    target_time = decision_obs + pd.to_timedelta(horizon_h, unit="h")

    long_df = pd.DataFrame({
        "sample_i": sample_i.astype(np.int32),
        "horizon_h": horizon_h.astype(np.int16),
        "actual_pm2_5": actual,
        "decision_time_utc": decision_obs.to_numpy(),
        "target_time_utc": target_time.to_numpy(),
        "split": idx["split"].to_numpy()[sample_i],
    })

    long_df["country"] = (
        idx["country"].astype(str).to_numpy()[sample_i]
        if "country" in idx.columns
        else "UNKNOWN"
    )
    long_df["station_id"] = (
        idx["station_id"].astype(str).to_numpy()[sample_i]
        if "station_id" in idx.columns
        else "UNKNOWN"
    )

    target_dt = pd.to_datetime(long_df["target_time_utc"], utc=True)
    long_df["year"] = target_dt.dt.year.astype(np.int16)
    long_df["month"] = target_dt.dt.month.astype(np.int8)
    long_df["month_name"] = target_dt.dt.strftime("%b")
    long_df["year_month"] = target_dt.dt.strftime("%Y-%m")
    long_df["season"] = season_from_month(long_df["month"].to_numpy())

    return d, idx, long_df


def canonical_model_name(name: str) -> str | None:
    s = name.lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "persistence": "persistence",
        "same_hour_yesterday": "same_hour_yesterday",
        "samehouryesterday": "same_hour_yesterday",
        "yesterday": "same_hour_yesterday",
        "ridge": "ridge",
        "xgb": "xgboost",
        "xgboost": "xgboost",
        "gru": "gru",
    }

    if s in aliases:
        return aliases[s]

    for prefix in ["pred_", "prediction_", "predictions_"]:
        if s.startswith(prefix):
            s = s[len(prefix):]

    for suffix in ["_pred", "_prediction", "_predictions"]:
        if s.endswith(suffix):
            s = s[:-len(suffix)]

    return aliases.get(s)


def predictions_from_long_csv(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_csv(path)
    except Exception:
        return None

    pred_col = next(
        (c for c in ["predicted_pm2_5", "prediction", "pred", "y_pred"]
         if c in df.columns),
        None,
    )
    if pred_col is None:
        return None

    if not {"model", "sample_i", "horizon_h"}.issubset(df.columns):
        return None

    out = df[["model", "sample_i", "horizon_h", pred_col]].copy()
    out = out.rename(columns={pred_col: "predicted_pm2_5"})
    out["model"] = out["model"].map(
        lambda x: canonical_model_name(str(x)) or str(x)
    )
    return out


def extract_prediction_arrays_from_npz(path: Path) -> dict[str, np.ndarray]:
    out = {}
    try:
        d = np.load(path, allow_pickle=False)
    except Exception:
        return out

    for key in d.files:
        model = canonical_model_name(key)
        if model is None:
            continue
        arr = np.asarray(d[key])
        if arr.ndim == 2:
            out[model] = arr
    return out


def discover_predictions(results_dir: Path):
    notes = []

    for name in [
        "predictions.csv",
        "test_predictions.csv",
        "predictions_long.csv",
        "test_predictions_long.csv",
    ]:
        p = results_dir / name
        if p.exists():
            df = predictions_from_long_csv(p)
            if df is not None:
                notes.append(f"loaded long predictions from {p.name}")
                return df, {}, notes

    for p in sorted(results_dir.glob("*prediction*.csv")):
        df = predictions_from_long_csv(p)
        if df is not None:
            notes.append(f"loaded long predictions from {p.name}")
            return df, {}, notes

    arrays = {}

    npz_candidates = [
        results_dir / "predictions.npz",
        results_dir / "test_predictions.npz",
        results_dir / "predictions_test.npz",
        results_dir / "baseline_predictions.npz",
    ]
    npz_candidates += sorted(results_dir.glob("*.npz"))

    seen = set()
    for p in npz_candidates:
        if not p.exists() or p in seen:
            continue
        seen.add(p)
        got = extract_prediction_arrays_from_npz(p)
        if got:
            arrays.update(got)
            notes.append(
                f"{p.name}: " +
                ", ".join(f"{k}{tuple(v.shape)}" for k, v in got.items())
            )

    for p in sorted(results_dir.glob("*.npy")):
        model = canonical_model_name(p.stem)
        if model is None:
            continue
        try:
            arr = np.load(p, mmap_mode="r")
        except Exception:
            continue
        if arr.ndim == 2:
            arrays[model] = np.asarray(arr)
            notes.append(f"{p.name}: {model}{tuple(arr.shape)}")

    return None, arrays, notes


def prediction_arrays_to_long(
    arrays: dict[str, np.ndarray],
    y: np.ndarray,
    y_mask: np.ndarray,
    sample_index: pd.DataFrame,
    train_end: str,
    val_end: str,
) -> pd.DataFrame:
    decision_time = pd.to_datetime(sample_index["decision_time_utc"], utc=True)
    split = build_split_labels(decision_time, train_end, val_end)
    test_samples = np.where(split == "test")[0]

    rows = []

    for model, pred in arrays.items():
        if pred.shape[1] != y.shape[1]:
            print(
                f"[warn] skipping {model}: prediction shape {pred.shape} "
                f"incompatible with target shape {y.shape}"
            )
            continue

        if pred.shape[0] == y.shape[0]:
            global_sample_idx = np.arange(y.shape[0], dtype=np.int32)
            p = pred
        elif pred.shape[0] == len(test_samples):
            global_sample_idx = test_samples.astype(np.int32)
            p = pred
        else:
            print(
                f"[warn] skipping {model}: sample count {pred.shape[0]} is "
                f"neither all samples ({y.shape[0]}) nor test samples "
                f"({len(test_samples)})"
            )
            continue

        mm = y_mask[global_sample_idx] > 0
        local_i, h0 = np.where(mm & np.isfinite(p))
        g_i = global_sample_idx[local_i]

        rows.append(pd.DataFrame({
            "model": model,
            "sample_i": g_i,
            "horizon_h": h0 + 1,
            "predicted_pm2_5": p[local_i, h0].astype(np.float32, copy=False),
        }))

    if not rows:
        return pd.DataFrame(
            columns=["model", "sample_i", "horizon_h", "predicted_pm2_5"]
        )

    return pd.concat(rows, ignore_index=True)


def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--dataset-dir",
        default="datasets/europe_previous_runs",
    )
    ap.add_argument(
        "--results-dir",
        default="results/europe_baselines",
    )
    ap.add_argument(
        "--out-dir",
        default="results/europe_seasonality",
    )
    ap.add_argument("--train-end", default="2026-03-02")
    ap.add_argument("--val-end", default="2026-06-01")

    args = ap.parse_args()

    dataset_dir = Path(args.dataset_dir)
    results_dir = Path(args.results_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[info] loading dataset...")
    d, sample_index, targets = load_dataset(
        dataset_dir,
        args.train_end,
        args.val_end,
    )

    print(f"[info] samples       : {len(sample_index):,}")
    print(f"[info] target labels : {len(targets):,}")
    print(f"[info] countries     : {targets['country'].nunique():,}")

    print("[info] computing PM2.5 calendar distributions...")

    reports = {
        "pm25_distribution_by_month.csv":
            aggregate_distribution(targets, ["month", "month_name"]),
        "pm25_distribution_by_season.csv":
            aggregate_distribution(targets, ["season"]),
        "pm25_distribution_by_split_month.csv":
            aggregate_distribution(targets, ["split", "month", "month_name"]),
        "pm25_distribution_by_split_season.csv":
            aggregate_distribution(targets, ["split", "season"]),
        "pm25_distribution_by_country_month.csv":
            aggregate_distribution(targets, ["country", "month", "month_name"]),
        "pm25_distribution_by_country_season.csv":
            aggregate_distribution(targets, ["country", "season"]),
        "pm25_distribution_by_year_month.csv":
            aggregate_distribution(targets, ["year_month"]),
    }

    for name, df in reports.items():
        df.to_csv(out_dir / name, index=False)

    pred_long, pred_arrays, notes = discover_predictions(results_dir)

    print()
    print("[info] prediction discovery:")
    if notes:
        for note in notes:
            print("       ", note)
    else:
        print("        no prediction files recognized")

    y = np.asarray(d["y"])
    y_mask = np.asarray(d["y_mask"])

    if pred_long is None and pred_arrays:
        pred_long = prediction_arrays_to_long(
            pred_arrays,
            y,
            y_mask,
            sample_index,
            args.train_end,
            args.val_end,
        )

    if pred_long is not None and len(pred_long):
        meta_cols = [
            "sample_i",
            "horizon_h",
            "actual_pm2_5",
            "split",
            "country",
            "station_id",
            "target_time_utc",
            "year",
            "month",
            "month_name",
            "year_month",
            "season",
        ]

        perf = pred_long.merge(
            targets[meta_cols],
            on=["sample_i", "horizon_h"],
            how="inner",
            validate="many_to_one",
        )

        perf_reports = {
            "model_metrics_by_month.csv":
                aggregate_errors(perf, ["model", "month", "month_name"]),
            "model_metrics_by_season.csv":
                aggregate_errors(perf, ["model", "season"]),
            "model_metrics_by_country_month.csv":
                aggregate_errors(
                    perf, ["model", "country", "month", "month_name"]
                ),
            "model_metrics_by_country_season.csv":
                aggregate_errors(perf, ["model", "country", "season"]),
            "model_metrics_by_horizon_month.csv":
                aggregate_errors(
                    perf, ["model", "horizon_h", "month", "month_name"]
                ),
            "model_metrics_by_horizon_season.csv":
                aggregate_errors(perf, ["model", "horizon_h", "season"]),
            "model_metrics_by_year_month.csv":
                aggregate_errors(perf, ["model", "year_month"]),
        }

        for name, df in perf_reports.items():
            df.to_csv(out_dir / name, index=False)

        print()
        print("MODEL METRICS BY MONTH")
        print(
            perf_reports["model_metrics_by_month.csv"][
                [
                    "model", "month", "month_name",
                    "n", "mae", "median_absolute_error", "rmse", "bias"
                ]
            ].to_string(index=False)
        )

        print()
        print("MODEL METRICS BY SEASON")
        print(
            perf_reports["model_metrics_by_season.csv"][
                [
                    "model", "season",
                    "n", "mae", "median_absolute_error", "rmse", "bias"
                ]
            ].to_string(index=False)
        )
    else:
        print()
        print(
            "[warn] No per-sample predictions recognized. "
            "Data seasonality reports were still generated."
        )
        print(
            f"[warn] If needed, run:\n"
            f"  find {results_dir} -maxdepth 2 -type f -printf '%f\\n' | sort\n"
            f"and adapt prediction discovery to those exact files."
        )

    month_dist = reports["pm25_distribution_by_month.csv"]
    season_dist = reports["pm25_distribution_by_season.csv"]

    print()
    print("=" * 100)
    print("PM2.5 SEASONALITY SUMMARY")
    print("=" * 100)

    print()
    print("OVERALL DISTRIBUTION BY MONTH")
    print(
        month_dist[
            [
                "month", "month_name", "n",
                "p50", "p90", "p95", "p99",
                "pct_gt_50", "pct_gt_100"
            ]
        ].to_string(index=False)
    )

    print()
    print("OVERALL DISTRIBUTION BY SEASON")
    print(
        season_dist[
            [
                "season", "n",
                "p50", "p90", "p95", "p99",
                "pct_gt_50", "pct_gt_100"
            ]
        ].to_string(index=False)
    )

    print()
    print("DISTRIBUTION BY SPLIT")
    split_summary = aggregate_distribution(targets, ["split"])
    print(
        split_summary[
            ["split", "n", "p50", "p90", "p95", "p99", "pct_gt_50"]
        ].to_string(index=False)
    )

    print()
    print(f"[info] outputs saved to: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
