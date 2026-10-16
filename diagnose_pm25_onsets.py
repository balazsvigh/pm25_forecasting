#!/usr/bin/env python3
"""
Diagnose whether high-PM2.5 forecast misses were already visible at forecast
issue time or were caused by pollution increases after the forecast was issued.

Works with the same test_predictions.npz files as diagnose_pm25_models.py and
the original processed dataset:

    processed/samples_all_stations.npz
    processed/sample_index.csv

Key idea
--------
For every valid forecast target (sample, horizon H), reconstruct:
  - PM2.5 at forecast issue time from the final X_hist step
  - PM2.5 during the previous 1/3/6 h
  - the observed future PM2.5 path y[0:H]
  - first post-issue threshold crossing
  - increase from issue time to target

Then split true high-PM2.5 events into:
  already_high       issue PM2.5 >= threshold
  near_high          issue PM2.5 >= near_frac * threshold
  low_rising         below near_high, but recent 3 h trend >= rising_delta
  sudden_post_issue  below near_high, not rising, but target >= threshold

The script also distinguishes "post-issue onset" directly:
  target is high AND issue PM2.5 < threshold.
That definition does not depend on the heuristic category thresholds.

Outputs include CSV tables and plots, plus a CSV of the worst high-event misses
that can be inspected individually.

Example
-------
python diagnose_pm25_onsets.py \
  --dataset-dir datasets/europe_previous_runs_context \
  --run xgboost=results/europe_baselines_context_all \
  --run gru_static=results/europe_gru_context_calendar \
  --run tcn_static=results/europe_tcn_context_static \
  --run tcn_none=results/europe_tcn_context_none \
  --out-dir results/pm25_onset_diagnostics
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


DEFAULT_THRESHOLDS = [15, 25, 35, 50]

# Bins for the *actual* PM2.5 change between the 08:00 forecast issue
# and each forecast target hour.
RISE_BIN_EDGES = [-np.inf, 0, 5, 10, 20, 30, 50, np.inf]
RISE_BIN_LABELS = ["<0", "0-5", "5-10", "10-20", "20-30", "30-50", ">=50"]


def log(s):
    print(f"[info] {s}", flush=True)


def safe_div(a, b):
    return float(a / b) if b else np.nan


def parse_run(spec):
    if "=" not in spec:
        raise argparse.ArgumentTypeError("--run must be NAME=PATH")
    name, text = spec.split("=", 1)
    name = name.strip()
    pred_key = None
    if "::" in text:
        text, pred_key = text.rsplit("::", 1)
    if not name:
        raise argparse.ArgumentTypeError("empty run name")
    return name, Path(text), pred_key


def resolve_npz(path):
    return path if path.suffix == ".npz" else path / "test_predictions.npz"


def prediction_keys(z):
    return [k for k in z.files if k.startswith("pred_")]


def choose_prediction_key(z, run_name, explicit=None):
    keys = prediction_keys(z)
    if explicit:
        if explicit not in z.files:
            raise RuntimeError(f"{explicit!r} missing; prediction keys={keys}")
        return explicit
    if len(keys) == 1:
        return keys[0]
    exact = "pred_" + run_name.lower().replace("-", "_")
    if exact in keys:
        return exact
    if "pred_xgboost" in keys:
        return "pred_xgboost"
    raise RuntimeError(
        f"{run_name}: ambiguous prediction keys {keys}; use PATH::pred_key"
    )


def get_mask_key(z, prefix="test"):
    for k in ("y_test_mask", "y_mask_test"):
        if k in z.files:
            return k
    raise RuntimeError("prediction NPZ lacks y_test_mask/y_mask_test")


def load_full_dataset(dataset_dir, pm_idx):
    p = dataset_dir / "processed"
    npz_path = p / "samples_all_stations.npz"
    csv_path = p / "sample_index.csv"
    if not npz_path.exists():
        raise FileNotFoundError(npz_path)
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)

    z = np.load(npz_path, allow_pickle=False)
    needed = ["X_hist", "y", "station_idx", "t0"]
    missing = [k for k in needed if k not in z.files]
    if missing:
        raise RuntimeError(f"{npz_path}: missing {missing}; available={z.files}")

    Xh = z["X_hist"]
    y = z["y"].astype(np.float32)
    station_idx = z["station_idx"].astype(int)
    t0 = pd.to_datetime(z["t0"])

    if Xh.ndim != 3:
        raise RuntimeError(f"X_hist must be [N,T,F], got {Xh.shape}")
    if not (0 <= pm_idx < Xh.shape[2]):
        raise RuntimeError(
            f"--pm25-hist-index {pm_idx} invalid for X_hist shape {Xh.shape}"
        )

    hist_pm = Xh[:, :, pm_idx].astype(np.float32)

    hist_mask = None
    if "X_hist_mask" in z.files:
        hm = z["X_hist_mask"]
        if hm.shape == Xh.shape:
            hist_mask = hm[:, :, pm_idx].astype(bool)
        elif hm.shape == hist_pm.shape:
            hist_mask = hm.astype(bool)

    y_mask = None
    for k in ("y_mask",):
        if k in z.files:
            y_mask = z[k].astype(bool)
            break
    if y_mask is None:
        y_mask = np.isfinite(y)

    index = pd.read_csv(csv_path)
    if len(index) != len(y):
        raise RuntimeError(
            f"sample_index.csv rows={len(index):,}, dataset samples={len(y):,}"
        )

    station_ids = (
        index["station_id"].astype(str).to_numpy()
        if "station_id" in index.columns
        else station_idx.astype(str)
    )

    # Unique lookup by (station_idx, t0). The prediction files retain these.
    keys = pd.DataFrame({
        "station_idx": station_idx,
        "t0_ns": pd.DatetimeIndex(t0).asi8,
        "full_row": np.arange(len(y), dtype=np.int64),
    })
    dup = keys.duplicated(["station_idx", "t0_ns"], keep=False)
    if dup.any():
        raise RuntimeError(
            f"Full dataset has {int(dup.sum())} duplicate (station_idx,t0) rows; "
            "cannot align test predictions safely."
        )
    lookup = {
        (int(s), int(t)): int(r)
        for s, t, r in keys.itertuples(index=False, name=None)
    }

    log(
        f"full dataset: {len(y):,} samples, history={hist_pm.shape[1]} h, "
        f"horizon={y.shape[1]} h"
    )
    return {
        "hist_pm": hist_pm,
        "hist_mask": hist_mask,
        "y": y,
        "y_mask": y_mask,
        "station_idx": station_idx,
        "station_id": station_ids,
        "t0": pd.DatetimeIndex(t0),
        "lookup": lookup,
    }


def align_test_to_full(station_idx_test, t0_test, full):
    rows = np.empty(len(station_idx_test), dtype=np.int64)
    missing = []
    t_ns = pd.DatetimeIndex(t0_test).asi8
    for i, (s, t) in enumerate(zip(station_idx_test, t_ns)):
        r = full["lookup"].get((int(s), int(t)))
        if r is None:
            missing.append((int(s), str(pd.Timestamp(t))))
            rows[i] = -1
        else:
            rows[i] = r
    if missing:
        ex = missing[:5]
        raise RuntimeError(
            f"Could not align {len(missing):,}/{len(rows):,} test samples "
            f"to full dataset by (station_idx,t0). Examples: {ex}"
        )
    return rows


def hist_value(hist, mask, row, hours_back):
    # hours_back=0 -> last history value at/nearest issue time,
    # 1 -> one step earlier, etc.
    j = hist.shape[1] - 1 - hours_back
    if j < 0:
        return np.full(len(row), np.nan, np.float32)
    v = hist[row, j].astype(np.float32)
    good = np.isfinite(v)
    if mask is not None:
        good &= mask[row, j]
    return np.where(good, v, np.nan)


def metric(y, p):
    good = np.isfinite(y) & np.isfinite(p)
    if not good.any():
        return dict(n=0, mae=np.nan, rmse=np.nan, bias=np.nan,
                    underprediction_rate=np.nan)
    e = p[good] - y[good]
    return dict(
        n=int(good.sum()),
        mae=float(np.mean(np.abs(e))),
        rmse=float(np.sqrt(np.mean(e * e))),
        bias=float(np.mean(e)),
        underprediction_rate=float(np.mean(e < 0)),
    )


def classify(issue, d3, threshold, near_frac, rising_delta):
    out = np.full(len(issue), "unknown", dtype=object)
    finite = np.isfinite(issue)
    out[finite & (issue >= threshold)] = "already_high"
    near = finite & (issue < threshold) & (issue >= near_frac * threshold)
    out[near] = "near_high"
    low = finite & (issue < near_frac * threshold)
    rising = low & np.isfinite(d3) & (d3 >= rising_delta)
    out[rising] = "low_rising"
    out[low & ~rising] = "sudden_post_issue"
    return out


def first_crossing_hours(y_rows, y_mask_rows, threshold):
    valid = y_mask_rows & np.isfinite(y_rows)
    cross = valid & (y_rows >= threshold)
    any_cross = cross.any(axis=1)
    first = np.argmax(cross, axis=1) + 1
    return np.where(any_cross, first, np.nan).astype(float)


def make_event_rows(run_name, pred, y_test, pred_mask, station_test, t0_test,
                    full_rows, full, threshold, near_frac, rising_delta):
    rr, hh = np.where(pred_mask & np.isfinite(y_test) & np.isfinite(pred))
    if len(rr) == 0:
        return pd.DataFrame()

    fr = full_rows[rr]
    H = hh + 1
    yt = y_test[rr, hh]
    pp = pred[rr, hh]

    issue = hist_value(full["hist_pm"], full["hist_mask"], fr, 0)
    hm1 = hist_value(full["hist_pm"], full["hist_mask"], fr, 1)
    hm3 = hist_value(full["hist_pm"], full["hist_mask"], fr, 3)
    hm6 = hist_value(full["hist_pm"], full["hist_mask"], fr, 6)
    d1 = issue - hm1
    d3 = issue - hm3
    d6 = issue - hm6

    # Only true high targets are relevant for onset analysis.
    high = np.isfinite(yt) & (yt >= threshold)
    rr, hh, fr, H = rr[high], hh[high], fr[high], H[high]
    yt, pp = yt[high], pp[high]
    issue, d1, d3, d6 = issue[high], d1[high], d3[high], d6[high]
    if len(yt) == 0:
        return pd.DataFrame()

    future = full["y"][fr]
    future_mask = full["y_mask"][fr]
    crossing = first_crossing_hours(future, future_mask, threshold)

    cat = classify(issue, d3, threshold, near_frac, rising_delta)
    post_issue = np.isfinite(issue) & (issue < threshold)
    target_delta = yt - issue
    pred_err = pp - yt
    persistence_err = issue - yt

    decision = pd.DatetimeIndex(t0_test[rr])
    target = decision + pd.to_timedelta(H, unit="h")

    return pd.DataFrame({
        "model": run_name,
        "threshold": float(threshold),
        "station_idx": station_test[rr].astype(int),
        "station_id": full["station_id"][fr],
        "decision_time": decision,
        "decision_hour": decision.hour,
        "horizon_h": H.astype(int),
        "target_time": target,
        "true_pm25": yt,
        "pred_pm25": pp,
        "issue_pm25": issue,
        "delta_issue_to_target": target_delta,
        "rise_bin": pd.cut(
            target_delta,
            bins=RISE_BIN_EDGES,
            labels=RISE_BIN_LABELS,
            right=False,
        ),
        "delta_prev_1h": d1,
        "delta_prev_3h": d3,
        "delta_prev_6h": d6,
        "first_crossing_h": crossing,
        "post_issue_onset": post_issue,
        "origin_category": cat,
        "error": pred_err,
        "abs_error": np.abs(pred_err),
        "persistence_error": persistence_err,
        "persistence_abs_error": np.abs(persistence_err),
        "under_by_5": pred_err <= -5,
        "under_by_10": pred_err <= -10,
        "detected_event": pp >= threshold,
    })


def summarize_groups(df, cols):
    rows = []
    if df.empty:
        return pd.DataFrame()
    grouper = cols[0] if len(cols) == 1 else cols
    for key, g in df.groupby(grouper, observed=True, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        row = dict(zip(cols, key))
        row.update({
            "n_events": len(g),
            "mean_true": g.true_pm25.mean(),
            "mean_issue": g.issue_pm25.mean(),
            "mean_delta_issue_to_target": g.delta_issue_to_target.mean(),
            "mae": g.abs_error.mean(),
            "bias": g.error.mean(),
            "persistence_mae": g.persistence_abs_error.mean(),
            "mae_gain_vs_persistence": g.persistence_abs_error.mean() - g.abs_error.mean(),
            "event_recall": g.detected_event.mean(),
            "under_by_5_rate": g.under_by_5.mean(),
            "under_by_10_rate": g.under_by_10.mean(),
            "post_issue_onset_fraction": g.post_issue_onset.mean(),
            "median_first_crossing_h": g.first_crossing_h.median(),
        })
        rows.append(row)
    return pd.DataFrame(rows)



def build_post_issue_rise_diagnostics(events, focus_hour, out):
    """
    Quantify how forecast difficulty changes with the magnitude of the *observed*
    PM2.5 rise after forecast issue.

    events contains true high-PM2.5 targets only and is repeated once per model.
    Physical tables therefore de-duplicate model copies before aggregation.
    """
    focus = events[events.decision_hour == focus_hour].copy()
    if focus.empty:
        log(f"no events issued at {focus_hour:02d}:00 for rise diagnostics")
        return {}

    # ------------------------------------------------------------------
    # 1. Model performance by actual post-issue rise magnitude
    # ------------------------------------------------------------------
    perf = summarize_groups(
        focus,
        ["model", "threshold", "rise_bin"]
    )

    perf.to_csv(
        out / f"metrics_{focus_hour:02d}h_by_post_issue_rise.csv",
        index=False,
    )

    # ------------------------------------------------------------------
    # 2. Physical event distribution. Remove copies caused by multiple models.
    # ------------------------------------------------------------------
    physical = focus.drop_duplicates(
        ["threshold", "station_idx", "decision_time", "horizon_h"]
    ).copy()

    physical_rows = []
    for (thr, rise_bin), g in physical.groupby(
        ["threshold", "rise_bin"], observed=True, sort=False
    ):
        total_thr = int((physical.threshold == thr).sum())
        physical_rows.append({
            "threshold": float(thr),
            "rise_bin": str(rise_bin),
            "n_targets": len(g),
            "fraction_of_high_targets": safe_div(len(g), total_thr),
            "mean_issue_pm25": g.issue_pm25.mean(),
            "mean_target_pm25": g.true_pm25.mean(),
            "mean_actual_rise": g.delta_issue_to_target.mean(),
            "median_actual_rise": g.delta_issue_to_target.median(),
            "mean_horizon_h": g.horizon_h.mean(),
            "median_horizon_h": g.horizon_h.median(),
            "median_first_crossing_h": g.first_crossing_h.median(),
        })

    physical_rise = pd.DataFrame(physical_rows)
    physical_rise.to_csv(
        out / f"physical_high_events_{focus_hour:02d}h_by_post_issue_rise.csv",
        index=False,
    )

    # ------------------------------------------------------------------
    # 3. Rise magnitude x forecast lead time.
    # This separates, e.g., +20 in 2 h from +20 in 22 h.
    # ------------------------------------------------------------------
    rise_horizon = summarize_groups(
        focus,
        ["model", "threshold", "rise_bin", "horizon_h"]
    )
    rise_horizon.to_csv(
        out / f"metrics_{focus_hour:02d}h_by_rise_and_horizon.csv",
        index=False,
    )

    physical_horizon = (
        physical.groupby(
            ["threshold", "rise_bin", "horizon_h"],
            observed=True,
            as_index=False,
        )
        .agg(
            n_targets=("true_pm25", "size"),
            mean_issue_pm25=("issue_pm25", "mean"),
            mean_target_pm25=("true_pm25", "mean"),
            mean_actual_rise=("delta_issue_to_target", "mean"),
            median_actual_rise=("delta_issue_to_target", "median"),
            median_first_crossing_h=("first_crossing_h", "median"),
        )
    )
    physical_horizon.to_csv(
        out / f"physical_{focus_hour:02d}h_by_rise_and_horizon.csv",
        index=False,
    )

    # ------------------------------------------------------------------
    # 4. Compact severity summary: how often high targets require a rise
    #    of at least 5/10/20/30/50 ug/m3 after issue time.
    # ------------------------------------------------------------------
    severity_rows = []
    for thr, g in physical.groupby("threshold", sort=True):
        delta = g.delta_issue_to_target.to_numpy(float)
        finite = np.isfinite(delta)
        delta = delta[finite]
        if len(delta) == 0:
            continue

        row = {
            "threshold": float(thr),
            "true_targets": len(delta),
            "mean_issue_pm25": g.issue_pm25.mean(),
            "mean_target_pm25": g.true_pm25.mean(),
            "mean_actual_rise": np.mean(delta),
            "median_actual_rise": np.median(delta),
            "p90_actual_rise": np.percentile(delta, 90),
            "p95_actual_rise": np.percentile(delta, 95),
            "max_actual_rise": np.max(delta),
        }
        for d in (5, 10, 20, 30, 50):
            row[f"rise_ge_{d}_fraction"] = float(np.mean(delta >= d))
        severity_rows.append(row)

    severity = pd.DataFrame(severity_rows)
    severity.to_csv(
        out / f"post_issue_rise_severity_{focus_hour:02d}h.csv",
        index=False,
    )

    # ------------------------------------------------------------------
    # 5. Model performance specifically on increasingly severe rises.
    # ------------------------------------------------------------------
    severe_rows = []
    for min_rise in (0, 5, 10, 20, 30, 50):
        q = focus[focus.delta_issue_to_target >= min_rise]
        if q.empty:
            continue

        for (model, thr), g in q.groupby(["model", "threshold"], sort=True):
            severe_rows.append({
                "model": model,
                "threshold": float(thr),
                "min_post_issue_rise": float(min_rise),
                "n_events": len(g),
                "mean_actual_rise": g.delta_issue_to_target.mean(),
                "mean_true": g.true_pm25.mean(),
                "mean_issue": g.issue_pm25.mean(),
                "mae": g.abs_error.mean(),
                "bias": g.error.mean(),
                "persistence_mae": g.persistence_abs_error.mean(),
                "mae_gain_vs_persistence":
                    g.persistence_abs_error.mean() - g.abs_error.mean(),
                "event_recall": g.detected_event.mean(),
                "under_by_5_rate": g.under_by_5.mean(),
                "under_by_10_rate": g.under_by_10.mean(),
            })

    severe_perf = pd.DataFrame(severe_rows)
    severe_perf.to_csv(
        out / f"model_metrics_{focus_hour:02d}h_by_minimum_rise.csv",
        index=False,
    )

    # ------------------------------------------------------------------
    # 6. Plots
    # ------------------------------------------------------------------
    if not perf.empty:
        for thr in sorted(perf.threshold.unique()):
            q = perf[perf.threshold == thr].copy()
            fig, ax = plt.subplots(figsize=(10, 5.5))
            for model, g in q.groupby("model", sort=False):
                g = g.copy()
                g["rise_bin"] = pd.Categorical(
                    g["rise_bin"],
                    categories=RISE_BIN_LABELS,
                    ordered=True,
                )
                g = g.sort_values("rise_bin")
                ax.plot(
                    g["rise_bin"].astype(str),
                    g["mae"],
                    marker="o",
                    label=str(model),
                )
            ax.set_xlabel("Actual PM2.5 change after forecast issue (µg/m³)")
            ax.set_ylabel("MAE (µg/m³)")
            ax.set_title(
                f"Forecast error vs post-{focus_hour:02d}:00 PM2.5 rise "
                f"(true PM2.5 >= {thr:g})"
            )
            ax.grid(True, alpha=.25)
            ax.legend()
            fig.tight_layout()
            fig.savefig(
                out / f"mae_vs_post_issue_rise_{focus_hour:02d}h_thr{thr:g}.png",
                dpi=160,
            )
            plt.close(fig)

    if not severe_perf.empty:
        for thr in sorted(severe_perf.threshold.unique()):
            q = severe_perf[severe_perf.threshold == thr]
            fig, ax = plt.subplots(figsize=(10, 5.5))
            for model, g in q.groupby("model", sort=False):
                g = g.sort_values("min_post_issue_rise")
                ax.plot(
                    g["min_post_issue_rise"],
                    g["mae"],
                    marker="o",
                    label=str(model),
                )
            ax.set_xlabel("Minimum actual post-issue rise (µg/m³)")
            ax.set_ylabel("MAE (µg/m³)")
            ax.set_title(
                f"Error on increasingly severe post-{focus_hour:02d}:00 rises "
                f"(true PM2.5 >= {thr:g})"
            )
            ax.grid(True, alpha=.25)
            ax.legend()
            fig.tight_layout()
            fig.savefig(
                out / f"mae_by_minimum_rise_{focus_hour:02d}h_thr{thr:g}.png",
                dpi=160,
            )
            plt.close(fig)

    return {
        "performance_by_rise": perf,
        "physical_by_rise": physical_rise,
        "performance_by_rise_horizon": rise_horizon,
        "physical_by_rise_horizon": physical_horizon,
        "severity": severity,
        "severe_performance": severe_perf,
    }


def plot_line(df, x, y, group, path, title, ylabel):
    if df.empty or y not in df:
        return
    fig, ax = plt.subplots(figsize=(10, 5.5))
    for name, g in df.groupby(group, sort=False):
        g = g.sort_values(x)
        ax.plot(g[x], g[y], marker="o", label=str(name))
    ax.set_title(title)
    ax.set_xlabel(x.replace("_", " ").title())
    ax.set_ylabel(ylabel)
    ax.grid(True, alpha=.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def plot_category_bars(df, path):
    if df.empty:
        return
    # threshold 25 is a useful default overview if present, else lowest threshold.
    thr = 25.0 if (df.threshold == 25).any() else df.threshold.min()
    q = df[df.threshold == thr].copy()
    if q.empty:
        return
    cats = ["already_high", "near_high", "low_rising", "sudden_post_issue", "unknown"]
    models = list(q.model.unique())
    x = np.arange(len(cats))
    width = .8 / max(1, len(models))
    fig, ax = plt.subplots(figsize=(11, 5.5))
    for i, m in enumerate(models):
        g = q[q.model == m].set_index("origin_category")
        vals = [g.loc[c, "mae"] if c in g.index else np.nan for c in cats]
        ax.bar(x + (i-(len(models)-1)/2)*width, vals, width, label=m)
    ax.set_xticks(x)
    ax.set_xticklabels(cats, rotation=20, ha="right")
    ax.set_ylabel("MAE (µg/m³)")
    ax.set_title(f"High-event MAE by event origin (threshold {thr:g})")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-dir", type=Path, required=True)
    ap.add_argument("--run", action="append", required=True,
                    help="NAME=run_dir or NAME=file.npz, optionally ::pred_key")
    ap.add_argument("--out-dir", type=Path,
                    default=Path("results/pm25_onset_diagnostics"))
    ap.add_argument("--event-thresholds", nargs="+", type=float,
                    default=DEFAULT_THRESHOLDS)
    ap.add_argument("--pm25-hist-index", type=int, default=0,
                    help="PM2.5 feature index in X_hist (default: 0)")
    ap.add_argument("--near-frac", type=float, default=0.75,
                    help="near-high boundary as fraction of event threshold")
    ap.add_argument("--rising-delta-3h", type=float, default=3.0,
                    help="minimum issue-minus-3h PM2.5 change for low_rising")
    ap.add_argument("--focus-decision-hour", type=int, default=8,
                    help="extra tables for forecasts issued at this hour")
    ap.add_argument("--worst-n", type=int, default=500)
    args = ap.parse_args()

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)

    full = load_full_dataset(args.dataset_dir, args.pm25_hist_index)

    all_events = []
    reference = None

    for spec in args.run:
        name, path, explicit = parse_run(spec)
        npz_path = resolve_npz(path)
        if not npz_path.exists():
            raise FileNotFoundError(npz_path)
        z = np.load(npz_path, allow_pickle=False)

        for k in ("y_test", "station_idx_test", "t0_test"):
            if k not in z.files:
                raise RuntimeError(f"{npz_path}: missing {k}")
        mk = get_mask_key(z)
        pk = choose_prediction_key(z, name, explicit)

        y = z["y_test"].astype(np.float32)
        mask = z[mk].astype(bool)
        pred = z[pk].astype(np.float32)
        s = z["station_idx_test"].astype(int)
        t0 = pd.to_datetime(z["t0_test"])

        if y.shape != pred.shape or y.shape != mask.shape:
            raise RuntimeError(
                f"{name}: shape mismatch y={y.shape}, pred={pred.shape}, mask={mask.shape}"
            )

        sig = (y.shape, str(t0.min()), str(t0.max()), int(mask.sum()))
        if reference is None:
            reference = sig
        elif sig != reference:
            log(f"WARNING: {name} test signature differs: {sig}")

        full_rows = align_test_to_full(s, t0, full)
        log(f"{name}: aligned all {len(full_rows):,} test samples; prediction={pk}")

        for thr in args.event_thresholds:
            e = make_event_rows(
                name, pred, y, mask, s, t0, full_rows, full, float(thr),
                args.near_frac, args.rising_delta_3h
            )
            if len(e):
                all_events.append(e)

    if not all_events:
        raise RuntimeError("No true high-PM2.5 events found.")

    events = pd.concat(all_events, ignore_index=True)
    events.to_csv(out / "high_event_cases.csv", index=False)

    by_origin = summarize_groups(events, ["model", "threshold", "origin_category"])
    by_horizon = summarize_groups(events, ["model", "threshold", "horizon_h"])
    by_onset = summarize_groups(events, ["model", "threshold", "post_issue_onset"])
    by_crossing = summarize_groups(events, ["model", "threshold", "first_crossing_h"])

    focus = events[events.decision_hour == args.focus_decision_hour]
    focus_summary = summarize_groups(
        focus, ["model", "threshold", "origin_category"]
    )
    focus_horizon = summarize_groups(
        focus, ["model", "threshold", "horizon_h"]
    )

    by_origin.to_csv(out / "metrics_by_origin_category.csv", index=False)
    by_horizon.to_csv(out / "high_event_metrics_by_horizon.csv", index=False)
    by_onset.to_csv(out / "metrics_post_issue_vs_already_high.csv", index=False)
    by_crossing.to_csv(out / "metrics_by_first_threshold_crossing.csv", index=False)
    focus_summary.to_csv(
        out / f"metrics_decision_hour_{args.focus_decision_hour:02d}_by_origin.csv",
        index=False
    )
    focus_horizon.to_csv(
        out / f"metrics_decision_hour_{args.focus_decision_hour:02d}_by_horizon.csv",
        index=False
    )

    # Avoid repeating the same physical event once per model in onset-rate tables.
    physical = events.drop_duplicates(
        ["threshold", "station_idx", "decision_time", "horizon_h"]
    ).copy()
    onset_fraction = (
        physical.groupby(["threshold", "horizon_h"], as_index=False)
        .agg(
            true_events=("true_pm25", "size"),
            post_issue_onset_fraction=("post_issue_onset", "mean"),
            mean_issue_pm25=("issue_pm25", "mean"),
            mean_delta_issue_to_target=("delta_issue_to_target", "mean"),
            median_first_crossing_h=("first_crossing_h", "median"),
        )
    )
    onset_fraction.to_csv(out / "onset_fraction_by_horizon.csv", index=False)

    focus_physical = physical[
        physical.decision_hour == args.focus_decision_hour
    ].copy()
    focus_onset = (
        focus_physical.groupby(["threshold", "horizon_h"], as_index=False)
        .agg(
            true_events=("true_pm25", "size"),
            post_issue_onset_fraction=("post_issue_onset", "mean"),
            mean_issue_pm25=("issue_pm25", "mean"),
            mean_delta_issue_to_target=("delta_issue_to_target", "mean"),
            median_first_crossing_h=("first_crossing_h", "median"),
        )
    )
    focus_onset.to_csv(
        out / f"onset_fraction_decision_hour_{args.focus_decision_hour:02d}.csv",
        index=False
    )

    # Detailed post-issue rise magnitude diagnostics.
    # Since your current test set is issued entirely at 08:00, this directly
    # quantifies how much pollution actually rose after the model's information
    # cutoff and how forecast error changes with that rise.
    rise_diag = build_post_issue_rise_diagnostics(
        events,
        args.focus_decision_hour,
        out,
    )

    worst = events.sort_values("abs_error", ascending=False).head(args.worst_n)
    worst.to_csv(out / "worst_high_event_misses.csv", index=False)

    # Plots
    # Physical-event onset fraction: one line per threshold.
    plot_line(
        onset_fraction, "horizon_h", "post_issue_onset_fraction", "threshold",
        out / "post_issue_onset_fraction_by_horizon.png",
        "Fraction of high targets that were below threshold at forecast issue",
        "Post-issue onset fraction"
    )
    if not focus_onset.empty:
        plot_line(
            focus_onset, "horizon_h", "post_issue_onset_fraction", "threshold",
            out / f"post_issue_onset_fraction_{args.focus_decision_hour:02d}utc_by_horizon.png",
            f"Post-issue high-PM2.5 onsets for forecasts issued at {args.focus_decision_hour:02d}:00",
            "Post-issue onset fraction"
        )

    plot_category_bars(by_origin, out / "mae_by_event_origin.png")

    # For threshold 25, model MAE and recall over horizon for post-issue onsets.
    thr_plot = 25.0 if (events.threshold == 25).any() else events.threshold.min()
    sudden = events[
        (events.threshold == thr_plot) & events.post_issue_onset
    ]
    sudden_h = summarize_groups(sudden, ["model", "horizon_h"])
    sudden_h.to_csv(out / f"post_issue_onset_metrics_thr{thr_plot:g}.csv", index=False)
    plot_line(
        sudden_h, "horizon_h", "mae", "model",
        out / f"post_issue_onset_mae_thr{thr_plot:g}_by_horizon.png",
        f"MAE on post-issue onsets (true PM2.5 ≥ {thr_plot:g})",
        "MAE (µg/m³)"
    )
    plot_line(
        sudden_h, "horizon_h", "event_recall", "model",
        out / f"post_issue_onset_recall_thr{thr_plot:g}_by_horizon.png",
        f"Event recall on post-issue onsets (threshold {thr_plot:g})",
        "Recall"
    )

    config = {
        "runs": args.run,
        "event_thresholds": args.event_thresholds,
        "pm25_hist_index": args.pm25_hist_index,
        "near_frac": args.near_frac,
        "rising_delta_3h": args.rising_delta_3h,
        "focus_decision_hour": args.focus_decision_hour,
        "post_issue_rise_bins": RISE_BIN_LABELS,
        "post_issue_rise_bin_edges": [
            "-inf", 0, 5, 10, 20, 30, 50, "inf"
        ],
        "category_definition": {
            "already_high": "issue_pm25 >= threshold",
            "near_high": "near_frac*threshold <= issue_pm25 < threshold",
            "low_rising": "issue_pm25 < near_frac*threshold and delta_prev_3h >= rising_delta_3h",
            "sudden_post_issue": "issue_pm25 < near_frac*threshold and not low_rising",
            "post_issue_onset": "issue_pm25 < threshold and target_pm25 >= threshold",
        },
    }
    (out / "onset_diagnostic_config.json").write_text(json.dumps(config, indent=2))

    print("\n" + "=" * 112)
    print("POST-ISSUE ONSET DIAGNOSTIC")
    print("=" * 112)
    overview = summarize_groups(events, ["model", "threshold", "post_issue_onset"])
    cols = [
        "model", "threshold", "post_issue_onset", "n_events", "mae", "bias",
        "persistence_mae", "mae_gain_vs_persistence", "event_recall",
        "under_by_10_rate"
    ]
    print(overview[cols].to_string(
        index=False, float_format=lambda x: f"{x:.4f}"
    ))

    print("\n" + "=" * 112)
    print("PHYSICAL HIGH-EVENT ONSET FRACTION BY THRESHOLD")
    print("=" * 112)
    overall_physical = (
        physical.groupby("threshold", as_index=False)
        .agg(
            true_targets=("true_pm25", "size"),
            post_issue_onset_fraction=("post_issue_onset", "mean"),
            mean_issue_pm25=("issue_pm25", "mean"),
            mean_delta_issue_to_target=("delta_issue_to_target", "mean"),
        )
    )
    print(overall_physical.to_string(
        index=False, float_format=lambda x: f"{x:.4f}"
    ))

    print("\n" + "=" * 112)
    print(f"FORECASTS ISSUED AT {args.focus_decision_hour:02d}:00")
    print("=" * 112)
    if focus_physical.empty:
        print("No matching decision times.")
    else:
        fsum = (
            focus_physical.groupby("threshold", as_index=False)
            .agg(
                true_targets=("true_pm25", "size"),
                post_issue_onset_fraction=("post_issue_onset", "mean"),
                mean_delta_issue_to_target=("delta_issue_to_target", "mean"),
                median_first_crossing_h=("first_crossing_h", "median"),
            )
        )
        print(fsum.to_string(index=False, float_format=lambda x: f"{x:.4f}"))

    if rise_diag:
        severity = rise_diag["severity"]
        physical_rise = rise_diag["physical_by_rise"]
        severe_perf = rise_diag["severe_performance"]

        print("\n" + "=" * 112)
        print(
            f"MAGNITUDE OF POST-{args.focus_decision_hour:02d}:00 PM2.5 RISE "
            "FOR TRUE HIGH TARGETS"
        )
        print("=" * 112)
        if severity.empty:
            print("No matching events.")
        else:
            print(severity.to_string(
                index=False,
                float_format=lambda x: f"{x:.4f}"
            ))

        print("\n" + "=" * 112)
        print(
            f"HIGH EVENTS SPLIT BY POST-{args.focus_decision_hour:02d}:00 "
            "RISE MAGNITUDE"
        )
        print("=" * 112)
        if physical_rise.empty:
            print("No matching events.")
        else:
            cols = [
                "threshold", "rise_bin", "n_targets",
                "fraction_of_high_targets",
                "mean_issue_pm25", "mean_target_pm25",
                "mean_actual_rise", "median_horizon_h",
                "median_first_crossing_h",
            ]
            print(physical_rise[cols].to_string(
                index=False,
                float_format=lambda x: f"{x:.4f}"
            ))

        print("\n" + "=" * 112)
        print("MODEL PERFORMANCE ON INCREASINGLY LARGE POST-ISSUE RISES")
        print("=" * 112)
        if severe_perf.empty:
            print("No matching events.")
        else:
            cols = [
                "model", "threshold", "min_post_issue_rise", "n_events",
                "mean_actual_rise", "mae", "bias", "persistence_mae",
                "mae_gain_vs_persistence", "event_recall",
                "under_by_10_rate",
            ]
            print(severe_perf[cols].to_string(
                index=False,
                float_format=lambda x: f"{x:.4f}"
            ))

    print()
    log(f"saved diagnostics to: {out.resolve()}")


if __name__ == "__main__":
    main()
