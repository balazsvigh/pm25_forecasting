#!/usr/bin/env python3
"""
Diagnostic report for train_pm25_baselines.py outputs.

Produces:
- PM2.5 percentiles by train/val/test
- counts >50, >100, >200, >500 ug/m3
- largest 50 test PM2.5 targets
- largest 50 persistence errors
- largest 50 XGBoost errors (if present)
- MAE / median absolute error / RMSE by model
- MAE by forecast horizon
- MAE by station
- diagnostic MAE for targets <=100 ug/m3
- CSV tables + plots + a Markdown summary

No target values are imputed.
"""

from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


def info(s): print(f"[info] {s}", flush=True)


def load(args):
    proc = Path(args.dataset_dir) / "processed"
    z = np.load(proc / "samples_all_stations.npz", allow_pickle=False)
    idx = pd.read_csv(proc / "sample_index.csv")
    pred = np.load(Path(args.results_dir) / "test_predictions.npz", allow_pickle=False)

    t0 = pd.to_datetime(z["t0"])
    idx = idx.copy()
    idx["decision_time"] = t0

    return z, idx, pred


def split_masks(idx, train_frac=.70, val_frac=.15):
    times = np.array(sorted(pd.unique(idx["decision_time"])))
    nt = int(np.floor(len(times) * train_frac))
    nv = int(np.floor(len(times) * val_frac))
    if nt + nv >= len(times):
        nv = max(1, len(times) - nt - 1)

    tr = set(times[:nt]); va = set(times[nt:nt+nv]); te = set(times[nt+nv:])
    x = idx["decision_time"].to_numpy()
    return (
        np.array([v in tr for v in x]),
        np.array([v in va for v in x]),
        np.array([v in te for v in x]),
    )


def valid_values(y, mask):
    good = mask.astype(bool) & np.isfinite(y)
    return y[good]


def distribution_table(y, mask, splits):
    rows = []
    qs = [50, 90, 95, 99, 99.5, 99.9, 100]
    for name, rm in splits.items():
        vals = valid_values(y[rm], mask[rm])
        p = np.percentile(vals, qs)
        row = {"split": name, "n": len(vals)}
        for q, v in zip(qs, p):
            row["max" if q == 100 else f"p{q:g}"] = float(v)
        for threshold in [50, 100, 200, 500]:
            row[f"n_gt_{threshold}"] = int((vals > threshold).sum())
            row[f"pct_gt_{threshold}"] = float(100 * (vals > threshold).mean())
        rows.append(row)
    return pd.DataFrame(rows)


def overall_metrics(y, mask, predictions):
    rows = []
    for name, yp in predictions.items():
        good = mask.astype(bool) & np.isfinite(y) & np.isfinite(yp)
        err = yp[good] - y[good]
        ae = np.abs(err)

        # Diagnostic subset only.
        good100 = good & (y <= 100)
        e100 = yp[good100] - y[good100]

        rows.append({
            "model": name,
            "n": int(good.sum()),
            "mae": float(ae.mean()),
            "median_absolute_error": float(np.median(ae)),
            "rmse": float(np.sqrt(np.mean(err**2))),
            "diagnostic_n_target_le_100": int(good100.sum()),
            "diagnostic_mae_target_le_100": float(np.mean(np.abs(e100))) if len(e100) else np.nan,
        })
    return pd.DataFrame(rows).sort_values("mae")


def horizon_metrics(y, mask, predictions):
    rows = []
    for name, yp in predictions.items():
        for h in range(y.shape[1]):
            good = mask[:, h].astype(bool) & np.isfinite(y[:, h]) & np.isfinite(yp[:, h])
            e = yp[good, h] - y[good, h]
            rows.append({
                "model": name,
                "horizon_h": h + 1,
                "n": int(good.sum()),
                "mae": float(np.mean(np.abs(e))) if len(e) else np.nan,
                "median_absolute_error": float(np.median(np.abs(e))) if len(e) else np.nan,
                "rmse": float(np.sqrt(np.mean(e**2))) if len(e) else np.nan,
            })
    return pd.DataFrame(rows)


def station_metrics(y, mask, predictions, station_labels):
    rows = []
    for model, yp in predictions.items():
        for sid in sorted(pd.unique(station_labels)):
            r = station_labels == sid
            good = mask[r].astype(bool) & np.isfinite(y[r]) & np.isfinite(yp[r])
            e = yp[r][good] - y[r][good]
            rows.append({
                "model": model,
                "station_id": sid,
                "n": int(good.sum()),
                "mae": float(np.mean(np.abs(e))) if len(e) else np.nan,
                "median_absolute_error": float(np.median(np.abs(e))) if len(e) else np.nan,
                "rmse": float(np.sqrt(np.mean(e**2))) if len(e) else np.nan,
            })
    return pd.DataFrame(rows)


def target_rows(yte, mte, test_idx):
    records = []
    for i in range(len(yte)):
        sid = str(test_idx.iloc[i].get("station_id", ""))
        decision = pd.Timestamp(test_idx.iloc[i]["decision_time"])
        for h in range(yte.shape[1]):
            if not bool(mte[i, h]) or not np.isfinite(yte[i, h]):
                continue
            target_time = decision + pd.Timedelta(hours=h + 1)
            records.append({
                "sample_i": i,
                "station_id": sid,
                "decision_time_utc": decision,
                "horizon_h": h + 1,
                "target_time_utc": target_time,
                "actual_pm2_5": float(yte[i, h]),
            })
    return pd.DataFrame(records)


def largest_errors(base, predictions, model, n=50):
    if model not in predictions:
        return pd.DataFrame()
    yp = predictions[model]
    rows = base.copy()
    rows["predicted_pm2_5"] = [
        float(yp[int(i), int(h)-1])
        for i, h in zip(rows["sample_i"], rows["horizon_h"])
    ]
    rows["error"] = rows["predicted_pm2_5"] - rows["actual_pm2_5"]
    rows["absolute_error"] = rows["error"].abs()
    rows = rows[np.isfinite(rows["predicted_pm2_5"])]
    return rows.nlargest(n, "absolute_error").reset_index(drop=True)


def plot_horizon(df, out):
    fig, ax = plt.subplots(figsize=(9, 5))
    for model, g in df.groupby("model"):
        g = g.sort_values("horizon_h")
        ax.plot(g["horizon_h"], g["mae"], marker="o", markersize=3, label=model)
    ax.set_xlabel("Forecast horizon [h]")
    ax.set_ylabel("MAE [µg/m³]")
    ax.set_title("Test MAE by forecast horizon")
    ax.set_xticks(range(1, 25))
    ax.grid(True, alpha=.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=170)
    plt.close(fig)


def plot_station(df, out):
    pivot = df.pivot(index="station_id", columns="model", values="mae")
    ax = pivot.plot(kind="bar", figsize=(12, 6))
    ax.set_ylabel("MAE [µg/m³]")
    ax.set_title("Test MAE by station")
    ax.grid(True, axis="y", alpha=.25)
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    plt.savefig(out, dpi=170)
    plt.close()


def plot_distribution(y, mask, splits, out):
    fig, ax = plt.subplots(figsize=(9, 5))
    for name, rm in splits.items():
        vals = valid_values(y[rm], mask[rm])
        # ECDF-style percentile curve focuses on distribution while preserving outliers.
        q = np.linspace(0, 100, 1001)
        pv = np.percentile(vals, q)
        ax.plot(q, pv, label=name)
    ax.set_xlabel("Percentile")
    ax.set_ylabel("PM2.5 [µg/m³]")
    ax.set_title("PM2.5 target distribution by chronological split")
    ax.set_yscale("symlog", linthresh=20)
    ax.grid(True, alpha=.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=170)
    plt.close(fig)


def markdown_report(out, dist, overall, topvals, perr, xerr):
    def md(df, n=None):
        x = df.head(n) if n else df
        return x.to_markdown(index=False)

    text = f"""# PM2.5 Forecast Diagnostics

## Target distribution

{md(dist)}

The threshold counts and percentages above are descriptive diagnostics. No observations were removed from the official metrics.

## Test model metrics

{md(overall)}

`diagnostic_mae_target_le_100` is intentionally **not** the official score. It is included only to show how much extreme target values affect MAE.

## Largest test PM2.5 targets

{md(topvals, 20)}

## Largest persistence errors

{md(perr, 20)}
"""
    if len(xerr):
        text += f"""
## Largest XGBoost errors

{md(xerr, 20)}
"""
    text += """
## Additional files

- `pm25_distribution_by_split.csv`
- `largest_50_test_pm25.csv`
- `largest_50_persistence_errors.csv`
- `largest_50_xgboost_errors.csv` (when XGBoost predictions exist)
- `metrics_overall_robust.csv`
- `metrics_by_horizon_diagnostic.csv`
- `metrics_by_station_diagnostic.csv`
- `mae_by_horizon.png`
- `mae_by_station.png`
- `pm25_distribution.png`
"""
    (out / "diagnostic_report.md").write_text(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-dir", default="datasets/hu_previous_runs")
    ap.add_argument("--results-dir", default="results/baselines")
    ap.add_argument("--out-dir", default="results/diagnostics")
    ap.add_argument("--train-frac", type=float, default=.70)
    ap.add_argument("--val-frac", type=float, default=.15)
    args = ap.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    z, idx, p = load(args)
    y = z["y"].astype(np.float32)
    ym = z["y_mask"].astype(np.float32)

    tr, va, te = split_masks(idx, args.train_frac, args.val_frac)
    splits = {"train": tr, "val": va, "test": te}

    # Verify test order agrees with the saved predictions.
    yte = p["y_test"].astype(np.float32)
    mte = p["y_test_mask"].astype(np.float32)
    if yte.shape != y[te].shape or not np.allclose(yte, y[te], equal_nan=True):
        raise RuntimeError(
            "Saved test predictions do not match the current dataset/split. "
            "Re-run train_pm25_baselines.py first."
        )

    predictions = {}
    for key in p.files:
        if key.startswith("pred_"):
            predictions[key[len("pred_"):]] = p[key].astype(np.float32)

    info("models: " + ", ".join(sorted(predictions)))

    dist = distribution_table(y, ym, splits)
    dist.to_csv(out / "pm25_distribution_by_split.csv", index=False)

    overall = overall_metrics(yte, mte, predictions)
    overall.to_csv(out / "metrics_overall_robust.csv", index=False)

    hdf = horizon_metrics(yte, mte, predictions)
    hdf.to_csv(out / "metrics_by_horizon_diagnostic.csv", index=False)

    test_idx = idx.loc[te].reset_index(drop=True)
    if "station_id" in test_idx.columns:
        station_labels = test_idx["station_id"].astype(str).to_numpy()
    else:
        station_labels = p["station_idx_test"].astype(str)

    sdf = station_metrics(yte, mte, predictions, station_labels)
    sdf.to_csv(out / "metrics_by_station_diagnostic.csv", index=False)

    base = target_rows(yte, mte, test_idx)
    topvals = base.nlargest(50, "actual_pm2_5").reset_index(drop=True)
    topvals.to_csv(out / "largest_50_test_pm25.csv", index=False)

    perr = largest_errors(base, predictions, "persistence", 50)
    perr.to_csv(out / "largest_50_persistence_errors.csv", index=False)

    xerr = largest_errors(base, predictions, "xgboost", 50)
    if len(xerr):
        xerr.to_csv(out / "largest_50_xgboost_errors.csv", index=False)

    plot_horizon(hdf, out / "mae_by_horizon.png")
    plot_station(sdf, out / "mae_by_station.png")
    plot_distribution(y, ym, splits, out / "pm25_distribution.png")

    markdown_report(out, dist, overall, topvals, perr, xerr)

    print("\nPM2.5 DISTRIBUTION")
    print(dist.to_string(index=False))
    print("\nTEST METRICS")
    print(overall.to_string(index=False))
    print("\nTOP 10 TEST PM2.5 VALUES")
    print(topvals.head(10).to_string(index=False))
    print("\nTOP 10 PERSISTENCE ERRORS")
    print(perr.head(10).to_string(index=False))
    if len(xerr):
        print("\nTOP 10 XGBOOST ERRORS")
        print(xerr.head(10).to_string(index=False))

    info(f"diagnostics saved to: {out.resolve()}")


if __name__ == "__main__":
    main()
