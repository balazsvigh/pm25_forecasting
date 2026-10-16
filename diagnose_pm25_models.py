#!/usr/bin/env python3
"""
Diagnostic evaluator for PM2.5 forecasting runs.

Reads one or more test_predictions.npz files from baseline / GRU / TCN runs and
produces diagnostics that are much more informative than one global MAE:

- global MAE/RMSE/MedianAE/bias
- metrics by true PM2.5 concentration bin
- metrics by forecast horizon
- metrics by month and season
- metrics by station
- high-PM2.5 event detection metrics at configurable thresholds
- underprediction diagnostics for elevated / extreme observations
- model comparison tables
- plots for concentration bins, horizons, months, and event recall

Examples
--------
python diagnose_pm25_models.py \
  --dataset-dir datasets/europe_previous_runs_context \
  --run xgboost=results/europe_baselines_context_all \
  --run gru_static=results/europe_gru_context_static \
  --run tcn_static=results/europe_tcn_context_static \
  --run tcn_none=results/europe_tcn_context_none \
  --out-dir results/pm25_model_diagnostics

A run can also point directly to test_predictions.npz:
  --run tcn_none=results/europe_tcn_context_none/test_predictions.npz
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


DEFAULT_BINS = [0, 5, 10, 15, 25, 35, 50, 75, 100, np.inf]
DEFAULT_THRESHOLDS = [15, 25, 35, 50]


def log(s: str):
    print(f"[info] {s}", flush=True)


def parse_run(spec: str):
    if "=" not in spec:
        raise argparse.ArgumentTypeError("--run must be NAME=PATH")
    name, path = spec.split("=", 1)
    name = name.strip()
    if not name:
        raise argparse.ArgumentTypeError("run name cannot be empty")
    return name, Path(path)


def resolve_npz(path: Path) -> Path:
    return path if path.suffix == ".npz" else path / "test_predictions.npz"


def metric_dict(y, p):
    good = np.isfinite(y) & np.isfinite(p)
    y = y[good]
    p = p[good]
    if len(y) == 0:
        return {
            "n": 0, "mae": np.nan, "rmse": np.nan,
            "median_ae": np.nan, "bias": np.nan,
            "mean_true": np.nan, "mean_pred": np.nan,
            "underprediction_rate": np.nan,
        }
    e = p - y
    ae = np.abs(e)
    return {
        "n": int(len(y)),
        "mae": float(np.mean(ae)),
        "rmse": float(np.sqrt(np.mean(e * e))),
        "median_ae": float(np.median(ae)),
        "bias": float(np.mean(e)),
        "mean_true": float(np.mean(y)),
        "mean_pred": float(np.mean(p)),
        "underprediction_rate": float(np.mean(p < y)),
    }


def safe_div(a, b):
    return float(a / b) if b else np.nan


def event_metrics(y, p, threshold):
    good = np.isfinite(y) & np.isfinite(p)
    y = y[good]
    p = p[good]
    yt = y >= threshold
    pt = p >= threshold

    tp = int(np.sum(yt & pt))
    fn = int(np.sum(yt & ~pt))
    fp = int(np.sum(~yt & pt))
    tn = int(np.sum(~yt & ~pt))

    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    specificity = safe_div(tn, tn + fp)
    f1 = (
        2 * precision * recall / (precision + recall)
        if np.isfinite(precision) and np.isfinite(recall) and precision + recall
        else np.nan
    )

    elevated = yt
    if elevated.any():
        err = p[elevated] - y[elevated]
        mae_high = float(np.mean(np.abs(err)))
        bias_high = float(np.mean(err))
        severe_under_5 = float(np.mean(err <= -5))
        severe_under_10 = float(np.mean(err <= -10))
    else:
        mae_high = bias_high = severe_under_5 = severe_under_10 = np.nan

    return {
        "threshold": float(threshold),
        "n": int(len(y)),
        "true_events": int(yt.sum()),
        "pred_events": int(pt.sum()),
        "event_prevalence": float(np.mean(yt)) if len(yt) else np.nan,
        "tp": tp, "fn": fn, "fp": fp, "tn": tn,
        "precision": precision,
        "recall": recall,
        "specificity": specificity,
        "f1": f1,
        "mae_when_true_high": mae_high,
        "bias_when_true_high": bias_high,
        "under_by_5_rate_when_true_high": severe_under_5,
        "under_by_10_rate_when_true_high": severe_under_10,
    }


def prediction_keys(z):
    return [k for k in z.files if k.startswith("pred_")]


def choose_prediction_key(z, run_name, explicit_key=None):
    keys = prediction_keys(z)
    if explicit_key:
        if explicit_key not in z.files:
            raise RuntimeError(f"{explicit_key!r} missing; prediction keys={keys}")
        return explicit_key

    # Neural runs normally contain exactly one prediction array.
    if len(keys) == 1:
        return keys[0]

    # Baseline file can contain several. Prefer a key matching run name, then xgboost.
    normalized = run_name.lower().replace("-", "_")
    exact = f"pred_{normalized}"
    if exact in keys:
        return exact
    if "pred_xgboost" in keys:
        return "pred_xgboost"

    raise RuntimeError(
        f"Run {run_name!r} has multiple prediction arrays {keys}. "
        f"Use NAME=PATH::pred_key, e.g. xgb=...::pred_xgboost"
    )


def parse_run_extended(spec):
    name, path = parse_run(spec)
    pred_key = None
    text = str(path)
    if "::" in text:
        p, pred_key = text.rsplit("::", 1)
        path = Path(p)
    return name, path, pred_key


def station_mapping(dataset_dir: Path | None):
    if dataset_dir is None:
        return {}

    p = dataset_dir / "processed"
    npz = p / "samples_all_stations.npz"
    csv = p / "sample_index.csv"
    if not npz.exists() or not csv.exists():
        log("dataset station mapping unavailable; station_idx will be used")
        return {}

    z = np.load(npz, allow_pickle=False)
    if "station_idx" not in z.files:
        return {}
    idx = pd.read_csv(csv)
    if "station_id" not in idx.columns or len(idx) != len(z["station_idx"]):
        return {}

    tmp = pd.DataFrame({
        "station_idx": z["station_idx"].astype(int),
        "station_id": idx["station_id"].astype(str),
    }).drop_duplicates()

    # Only accept unambiguous mappings.
    counts = tmp.groupby("station_idx")["station_id"].nunique()
    good_ids = set(counts[counts == 1].index)
    tmp = tmp[tmp["station_idx"].isin(good_ids)]
    return dict(zip(tmp["station_idx"], tmp["station_id"]))


def season_name(month):
    if month in (12, 1, 2):
        return "DJF"
    if month in (3, 4, 5):
        return "MAM"
    if month in (6, 7, 8):
        return "JJA"
    return "SON"


def bin_labels(edges):
    labels = []
    for a, b in zip(edges[:-1], edges[1:]):
        if np.isinf(b):
            labels.append(f">={a:g}")
        else:
            labels.append(f"{a:g}-{b:g}")
    return labels


def grouped_metrics(frame, group_cols):
    rows = []
    grouper = group_cols[0] if len(group_cols) == 1 else group_cols
    for key, g in frame.groupby(grouper, observed=True, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        row = {c: v for c, v in zip(group_cols, key)}
        row.update(metric_dict(g["y"].to_numpy(), g["pred"].to_numpy()))
        rows.append(row)
    return pd.DataFrame(rows)


def save_line_plot(df, x, y, group, path, title, ylabel):
    if df.empty:
        return
    fig, ax = plt.subplots(figsize=(9, 5))
    for name, g in df.groupby(group, sort=False):
        g = g.sort_values(x)
        ax.plot(g[x], g[y], marker="o", label=str(name))
    ax.set_title(title)
    ax.set_xlabel(x.replace("_", " ").title())
    ax.set_ylabel(ylabel)
    ax.grid(True, alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def save_categorical_plot(df, x, y, group, path, title, ylabel):
    if df.empty:
        return
    cats = list(dict.fromkeys(df[x].astype(str).tolist()))
    models = list(dict.fromkeys(df[group].astype(str).tolist()))
    xpos = np.arange(len(cats))
    width = 0.8 / max(1, len(models))

    fig, ax = plt.subplots(figsize=(max(9, len(cats) * 1.0), 5))
    for i, model in enumerate(models):
        g = df[df[group].astype(str) == model].copy()
        vals = []
        for c in cats:
            q = g[g[x].astype(str) == c]
            vals.append(float(q[y].iloc[0]) if len(q) else np.nan)
        ax.bar(xpos + (i - (len(models)-1)/2) * width, vals, width, label=model)

    ax.set_xticks(xpos)
    ax.set_xticklabels(cats, rotation=35, ha="right")
    ax.set_title(title)
    ax.set_xlabel(x.replace("_", " ").title())
    ax.set_ylabel(ylabel)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="append", required=True,
                    help="NAME=run_dir, NAME=file.npz, optionally ::pred_key")
    ap.add_argument("--dataset-dir", type=Path, default=None,
                    help="Used only to map station_idx to station_id.")
    ap.add_argument("--out-dir", type=Path,
                    default=Path("results/pm25_model_diagnostics"))
    ap.add_argument("--bins", nargs="+", type=float,
                    default=DEFAULT_BINS[:-1],
                    help="Finite concentration bin edges; +inf is appended.")
    ap.add_argument("--event-thresholds", nargs="+", type=float,
                    default=DEFAULT_THRESHOLDS)
    ap.add_argument("--min-bin-n", type=int, default=1)
    args = ap.parse_args()

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)

    edges = sorted(set(float(x) for x in args.bins))
    if not edges:
        edges = DEFAULT_BINS[:-1]
    if edges[0] > 0:
        edges = [0.0] + edges
    edges = edges + [np.inf]
    labels_bins = bin_labels(edges)

    sid_map = station_mapping(args.dataset_dir)

    global_rows = []
    bin_rows = []
    horizon_rows = []
    month_rows = []
    season_rows = []
    station_rows = []
    event_rows = []
    high_horizon_rows = []

    reference = None

    for spec in args.run:
        run_name, path, explicit_key = parse_run_extended(spec)
        npz_path = resolve_npz(path)
        if not npz_path.exists():
            raise FileNotFoundError(npz_path)

        z = np.load(npz_path, allow_pickle=False)
        for required in ("y_test", "station_idx_test", "t0_test"):
            if required not in z.files:
                raise RuntimeError(f"{npz_path}: missing {required}")

        mask_key = "y_test_mask" if "y_test_mask" in z.files else "y_mask_test"
        if mask_key not in z.files:
            raise RuntimeError(f"{npz_path}: missing y_test_mask/y_mask_test")

        pred_key = choose_prediction_key(z, run_name, explicit_key)

        y = z["y_test"].astype(np.float32)
        mask = z[mask_key].astype(bool)
        pred = z[pred_key].astype(np.float32)
        station_idx = z["station_idx_test"].astype(int)
        t0 = pd.to_datetime(z["t0_test"])

        if y.shape != pred.shape or y.shape != mask.shape:
            raise RuntimeError(
                f"{run_name}: shape mismatch y={y.shape}, pred={pred.shape}, mask={mask.shape}"
            )
        if len(station_idx) != y.shape[0] or len(t0) != y.shape[0]:
            raise RuntimeError(f"{run_name}: sample metadata length mismatch")

        # Guard against accidentally comparing different test sets.
        signature = (
            y.shape,
            str(t0.min()), str(t0.max()),
            int(mask.sum()),
        )
        if reference is None:
            reference = signature
        elif signature != reference:
            log(f"WARNING: {run_name} test-set signature differs from first run: {signature}")

        good = mask & np.isfinite(y) & np.isfinite(pred)
        rr, hh = np.where(good)

        true_flat = y[rr, hh]
        pred_flat = pred[rr, hh]
        horizon = hh + 1
        decision = pd.DatetimeIndex(t0[rr])
        target_time = decision + pd.to_timedelta(horizon, unit="h")
        sidx = station_idx[rr]
        station = np.array([sid_map.get(int(x), str(int(x))) for x in sidx], dtype=object)

        frame = pd.DataFrame({
            "y": true_flat,
            "pred": pred_flat,
            "horizon_h": horizon,
            "decision_time": decision,
            "target_time": target_time,
            "month": target_time.month,
            "season": [season_name(m) for m in target_time.month],
            "station_id": station,
        })

        frame["true_bin"] = pd.cut(
            frame["y"],
            bins=edges,
            labels=labels_bins,
            right=False,
            include_lowest=True,
        )

        gm = metric_dict(frame["y"].to_numpy(), frame["pred"].to_numpy())
        global_rows.append({"model": run_name, "prediction_key": pred_key, **gm})

        b = grouped_metrics(frame, ["true_bin"])
        if len(b):
            b.insert(0, "model", run_name)
            b = b[b["n"] >= args.min_bin_n]
            bin_rows.append(b)

        h = grouped_metrics(frame, ["horizon_h"])
        if len(h):
            h.insert(0, "model", run_name)
            horizon_rows.append(h)

        mo = grouped_metrics(frame, ["month"])
        if len(mo):
            mo.insert(0, "model", run_name)
            month_rows.append(mo)

        se = grouped_metrics(frame, ["season"])
        if len(se):
            se.insert(0, "model", run_name)
            season_rows.append(se)

        st = grouped_metrics(frame, ["station_id"])
        if len(st):
            st.insert(0, "model", run_name)
            station_rows.append(st)

        for threshold in args.event_thresholds:
            em = event_metrics(
                frame["y"].to_numpy(),
                frame["pred"].to_numpy(),
                threshold,
            )
            event_rows.append({"model": run_name, **em})

            high = frame[frame["y"] >= threshold]
            hhdf = grouped_metrics(high, ["horizon_h"])
            if len(hhdf):
                hhdf.insert(0, "threshold", threshold)
                hhdf.insert(0, "model", run_name)
                high_horizon_rows.append(hhdf)

        log(
            f"{run_name}: {pred_key}, labels={len(frame):,}, "
            f"MAE={gm['mae']:.4f}, RMSE={gm['rmse']:.4f}, bias={gm['bias']:+.4f}"
        )

    global_df = pd.DataFrame(global_rows)
    bins_df = pd.concat(bin_rows, ignore_index=True) if bin_rows else pd.DataFrame()
    horizons_df = pd.concat(horizon_rows, ignore_index=True) if horizon_rows else pd.DataFrame()
    months_df = pd.concat(month_rows, ignore_index=True) if month_rows else pd.DataFrame()
    seasons_df = pd.concat(season_rows, ignore_index=True) if season_rows else pd.DataFrame()
    stations_df = pd.concat(station_rows, ignore_index=True) if station_rows else pd.DataFrame()
    events_df = pd.DataFrame(event_rows)
    high_horizons_df = (
        pd.concat(high_horizon_rows, ignore_index=True)
        if high_horizon_rows else pd.DataFrame()
    )

    global_df.to_csv(out / "global_metrics.csv", index=False)
    bins_df.to_csv(out / "metrics_by_true_concentration.csv", index=False)
    horizons_df.to_csv(out / "metrics_by_horizon.csv", index=False)
    months_df.to_csv(out / "metrics_by_month.csv", index=False)
    seasons_df.to_csv(out / "metrics_by_season.csv", index=False)
    stations_df.to_csv(out / "metrics_by_station.csv", index=False)
    events_df.to_csv(out / "event_metrics.csv", index=False)
    high_horizons_df.to_csv(out / "high_pm25_metrics_by_horizon.csv", index=False)

    save_categorical_plot(
        bins_df, "true_bin", "mae", "model",
        out / "mae_by_true_concentration.png",
        "MAE by true PM2.5 concentration", "MAE (µg/m³)"
    )
    save_line_plot(
        horizons_df, "horizon_h", "mae", "model",
        out / "mae_by_horizon.png",
        "MAE by forecast horizon", "MAE (µg/m³)"
    )
    save_line_plot(
        months_df, "month", "mae", "model",
        out / "mae_by_month.png",
        "MAE by target month", "MAE (µg/m³)"
    )
    save_line_plot(
        events_df, "threshold", "recall", "model",
        out / "event_recall_by_threshold.png",
        "High-PM2.5 event recall", "Recall"
    )
    save_line_plot(
        events_df, "threshold", "bias_when_true_high", "model",
        out / "high_pm25_bias_by_threshold.png",
        "Bias when true PM2.5 exceeds threshold", "Bias (µg/m³)"
    )

    summary = {
        "runs": [x for x in args.run],
        "concentration_bins": [
            [float(a), None if np.isinf(b) else float(b)]
            for a, b in zip(edges[:-1], edges[1:])
        ],
        "event_thresholds": args.event_thresholds,
        "station_mapping_entries": len(sid_map),
    }
    (out / "diagnostic_config.json").write_text(json.dumps(summary, indent=2))

    print()
    print("=" * 100)
    print("GLOBAL TEST METRICS")
    print("=" * 100)
    cols = ["model", "mae", "rmse", "median_ae", "bias", "underprediction_rate", "n"]
    print(global_df[cols].sort_values("mae").to_string(index=False, float_format=lambda x: f"{x:.4f}"))

    print()
    print("=" * 100)
    print("HIGH-PM2.5 EVENT DIAGNOSTICS")
    print("=" * 100)
    cols = [
        "model", "threshold", "true_events", "precision", "recall", "f1",
        "mae_when_true_high", "bias_when_true_high",
        "under_by_5_rate_when_true_high", "under_by_10_rate_when_true_high",
    ]
    print(events_df[cols].to_string(index=False, float_format=lambda x: f"{x:.4f}"))

    print()
    log(f"diagnostics saved to: {out.resolve()}")


if __name__ == "__main__":
    main()
