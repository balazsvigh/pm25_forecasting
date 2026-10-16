#!/usr/bin/env python3

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def ensure_dir(p: Path):
    p.mkdir(parents=True, exist_ok=True)


def safe_percentile(x, q):
    x = np.asarray(x)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return np.nan
    return float(np.percentile(x, q))


def distribution_stats(x, name=None):
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]

    if len(x) == 0:
        out = {
            "n": 0,
            "mean": np.nan,
            "std": np.nan,
            "min": np.nan,
            "p01": np.nan,
            "p05": np.nan,
            "p25": np.nan,
            "p50": np.nan,
            "p75": np.nan,
            "p90": np.nan,
            "p95": np.nan,
            "p99": np.nan,
            "p99_5": np.nan,
            "p99_9": np.nan,
            "max": np.nan,
        }
    else:
        out = {
            "n": len(x),
            "mean": float(np.mean(x)),
            "std": float(np.std(x)),
            "min": float(np.min(x)),
            "p01": safe_percentile(x, 1),
            "p05": safe_percentile(x, 5),
            "p25": safe_percentile(x, 25),
            "p50": safe_percentile(x, 50),
            "p75": safe_percentile(x, 75),
            "p90": safe_percentile(x, 90),
            "p95": safe_percentile(x, 95),
            "p99": safe_percentile(x, 99),
            "p99_5": safe_percentile(x, 99.5),
            "p99_9": safe_percentile(x, 99.9),
            "max": float(np.max(x)),
        }

    if name is not None:
        out = {"name": name, **out}

    return out


def load_feature_names(processed: Path):
    p = processed / "feature_names.json"
    if not p.exists():
        return None, None

    meta = json.loads(p.read_text())

    hist = meta.get("history_features")
    fc = meta.get("future_weather_features")

    if hist is None:
        src = meta.get("source_feature_metadata", {})
        hist = src.get("history_features")
        fc = src.get("future_weather_features")

    return hist, fc


def build_split_labels(t0):
    t = pd.to_datetime(t0)

    train_end = pd.Timestamp("2026-03-02 23:59:59")
    val_end = pd.Timestamp("2026-06-01 23:59:59")

    out = np.full(len(t), "test", dtype=object)
    out[t <= train_end] = "train"
    out[(t > train_end) & (t <= val_end)] = "val"

    return out


def longest_constant_run(values, tol=1e-6):
    x = np.asarray(values, dtype=float)

    best = 0
    cur = 0
    prev = np.nan

    for v in x:
        if not np.isfinite(v):
            cur = 0
            prev = np.nan
            continue

        if np.isfinite(prev) and abs(v - prev) <= tol:
            cur += 1
        else:
            cur = 1

        best = max(best, cur)
        prev = v

    return best


# ---------------------------------------------------------------------
# Main QC
# ---------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--dataset-dir",
        default="datasets/europe_previous_runs",
    )
    ap.add_argument(
        "--out-dir",
        default="results/europe_data_qc",
    )
    ap.add_argument(
        "--top-n",
        type=int,
        default=100,
    )
    ap.add_argument(
        "--jump-threshold",
        type=float,
        default=50.0,
        help="Flag hourly PM2.5 jumps larger than this many ug/m3.",
    )
    ap.add_argument(
        "--constant-run-min-hours",
        type=int,
        default=12,
    )

    args = ap.parse_args()

    dataset_dir = Path(args.dataset_dir)
    processed = dataset_dir / "processed"

    out_dir = Path(args.out_dir)
    ensure_dir(out_dir)

    npz_path = processed / "samples_all_stations.npz"
    index_path = processed / "sample_index.csv"
    stations_path = processed / "stations.csv"

    if not npz_path.exists():
        raise FileNotFoundError(npz_path)

    if not index_path.exists():
        raise FileNotFoundError(index_path)

    if not stations_path.exists():
        raise FileNotFoundError(stations_path)

    print("[info] loading pooled dataset...")

    d = np.load(npz_path, mmap_mode="r")

    X_hist = d["X_hist"]
    X_hist_mask = d["X_hist_mask"]

    X_fc = d["X_weather_fc"]
    X_fc_mask = d["X_weather_fc_mask"]

    y = d["y"]
    y_mask = d["y_mask"]

    t0 = d["t0"]

    sample_index = pd.read_csv(index_path)
    stations = pd.read_csv(stations_path)

    hist_names, fc_names = load_feature_names(processed)

    if hist_names is None:
        hist_names = [
            f"hist_feature_{i}"
            for i in range(X_hist.shape[-1])
        ]

    if fc_names is None:
        fc_names = [
            f"fc_feature_{i}"
            for i in range(X_fc.shape[-1])
        ]

    print(f"[info] samples        : {len(y):,}")
    print(f"[info] stations       : {stations['station_idx_global'].nunique():,}")
    print(f"[info] countries      : {sample_index['country'].nunique():,}")
    print(f"[info] X_hist         : {X_hist.shape}")
    print(f"[info] X_weather_fc   : {X_fc.shape}")
    print(f"[info] y              : {y.shape}")
    print(
        f"[info] observed labels: "
        f"{int(y_mask.sum()):,}/{y_mask.size:,} "
        f"({100*y_mask.mean():.2f}%)"
    )

    # -----------------------------------------------------------------
    # Split labels
    # -----------------------------------------------------------------

    split = build_split_labels(t0)
    sample_index["split"] = split

    # -----------------------------------------------------------------
    # Target distribution overall
    # -----------------------------------------------------------------

    target_observed = y[y_mask > 0]

    overall_dist = pd.DataFrame([
        distribution_stats(target_observed, "pm2_5_target")
    ])

    overall_dist.to_csv(
        out_dir / "pm25_distribution_overall.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Threshold counts
    # -----------------------------------------------------------------

    threshold_rows = []

    for threshold in [25, 50, 100, 200, 500]:
        n = int(np.sum(target_observed > threshold))

        threshold_rows.append({
            "threshold_ug_m3": threshold,
            "count": n,
            "pct": 100 * n / max(1, len(target_observed)),
        })

    pd.DataFrame(threshold_rows).to_csv(
        out_dir / "pm25_threshold_counts.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Distribution by train / val / test
    # -----------------------------------------------------------------

    split_rows = []

    for s in ["train", "val", "test"]:
        mask_samples = split == s

        yy = y[mask_samples]
        mm = y_mask[mask_samples]

        vals = yy[mm > 0]

        row = distribution_stats(vals)
        row["split"] = s

        split_rows.append(row)

    split_dist = pd.DataFrame(split_rows)

    split_dist.to_csv(
        out_dir / "pm25_distribution_by_split.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Distribution by country
    # -----------------------------------------------------------------

    country_rows = []

    for country in sorted(sample_index["country"].unique()):
        mask_samples = (
            sample_index["country"].to_numpy() == country
        )

        yy = y[mask_samples]
        mm = y_mask[mask_samples]

        vals = yy[mm > 0]

        row = distribution_stats(vals)
        row["country"] = country
        row["samples"] = int(mask_samples.sum())
        row["target_observed_pct"] = (
            100 * np.mean(mm)
        )

        country_rows.append(row)

    country_dist = pd.DataFrame(country_rows)

    country_dist.to_csv(
        out_dir / "pm25_distribution_by_country.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Missingness: history features
    # -----------------------------------------------------------------

    hist_missing_rows = []

    for j, name in enumerate(hist_names):
        observed = X_hist_mask[:, :, j]

        hist_missing_rows.append({
            "feature": name,
            "observed_fraction": float(observed.mean()),
            "missing_fraction": float(1.0 - observed.mean()),
        })

    pd.DataFrame(hist_missing_rows).to_csv(
        out_dir / "history_feature_missingness.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Missingness: forecast weather
    # -----------------------------------------------------------------

    fc_missing_rows = []

    for j, name in enumerate(fc_names):
        observed = X_fc_mask[:, :, j]

        fc_missing_rows.append({
            "feature": name,
            "observed_fraction": float(observed.mean()),
            "missing_fraction": float(1.0 - observed.mean()),
        })

    pd.DataFrame(fc_missing_rows).to_csv(
        out_dir / "forecast_feature_missingness.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Missingness by country
    # -----------------------------------------------------------------

    country_missing_rows = []

    countries_arr = sample_index["country"].to_numpy()

    for country in sorted(sample_index["country"].unique()):
        m = countries_arr == country

        row = {
            "country": country,
            "samples": int(m.sum()),
            "history_missing_fraction": float(
                1.0 - X_hist_mask[m].mean()
            ),
            "forecast_missing_fraction": float(
                1.0 - X_fc_mask[m].mean()
            ),
            "target_missing_fraction": float(
                1.0 - y_mask[m].mean()
            ),
        }

        country_missing_rows.append(row)

    pd.DataFrame(country_missing_rows).to_csv(
        out_dir / "missingness_by_country.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Top target values with metadata
    # -----------------------------------------------------------------

    print("[info] finding largest PM2.5 target values...")

    rows = []

    n_samples, horizon = y.shape

    for i in range(n_samples):
        valid_h = np.where(y_mask[i] > 0)[0]

        for h in valid_h:
            rows.append((
                float(y[i, h]),
                i,
                h,
            ))

    rows.sort(reverse=True, key=lambda z: z[0])
    rows = rows[:args.top_n]

    top_values = []

    for value, sample_i, h in rows:
        r = sample_index.iloc[sample_i]

        decision = pd.Timestamp(r["decision_time_utc"])

        target_time = (
            decision
            + pd.Timedelta(hours=int(h) + 1)
        )

        top_values.append({
            "sample_i": sample_i,
            "country": r["country"],
            "station_id": r["station_id"],
            "decision_time_utc": decision,
            "horizon_h": int(h) + 1,
            "target_time_utc": target_time,
            "pm2_5": value,
        })

    top_values = pd.DataFrame(top_values)

    top_values.to_csv(
        out_dir / "largest_pm25_targets.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Per-station coverage
    # -----------------------------------------------------------------

    station_rows = []

    for (country, sid), g in sample_index.groupby(
        ["country", "station_id"]
    ):
        idx = g.index.to_numpy()

        mm = y_mask[idx]
        yy = y[idx]

        vals = yy[mm > 0]

        row = {
            "country": country,
            "station_id": sid,
            "samples": len(idx),
            "target_label_coverage": float(mm.mean()),
        }

        row.update(
            {
                f"pm25_{k}": v
                for k, v in distribution_stats(vals).items()
                if k not in ["n"]
            }
        )

        row["pm25_n"] = len(vals)

        station_rows.append(row)

    station_stats = pd.DataFrame(station_rows)

    station_stats.to_csv(
        out_dir / "station_pm25_statistics.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # History PM2.5 jump detection
    # -----------------------------------------------------------------

    try:
        pm25_hist_idx = hist_names.index("pm2_5")
    except ValueError:
        pm25_hist_idx = None

    jump_rows = []
    constant_rows = []

    if pm25_hist_idx is not None:
        print("[info] checking PM2.5 history jumps / constant runs...")

        for i in range(len(X_hist)):
            values = X_hist[i, :, pm25_hist_idx]
            mask = X_hist_mask[i, :, pm25_hist_idx] > 0

            x = np.where(mask, values, np.nan)

            diffs = np.diff(x)

            finite = np.isfinite(diffs)

            if finite.any():
                max_jump = float(
                    np.nanmax(np.abs(diffs))
                )

                if max_jump >= args.jump_threshold:
                    h = int(
                        np.nanargmax(np.abs(diffs))
                    )

                    r = sample_index.iloc[i]

                    jump_rows.append({
                        "sample_i": i,
                        "country": r["country"],
                        "station_id": r["station_id"],
                        "decision_time_utc": r["decision_time_utc"],
                        "history_step": h,
                        "value_before": x[h],
                        "value_after": x[h + 1],
                        "absolute_jump": abs(
                            x[h + 1] - x[h]
                        ),
                    })

            longest = longest_constant_run(x)

            if longest >= args.constant_run_min_hours:
                r = sample_index.iloc[i]

                constant_rows.append({
                    "sample_i": i,
                    "country": r["country"],
                    "station_id": r["station_id"],
                    "decision_time_utc": r["decision_time_utc"],
                    "longest_constant_run_hours": longest,
                })

    pd.DataFrame(jump_rows).sort_values(
        "absolute_jump",
        ascending=False,
    ).to_csv(
        out_dir / "suspicious_pm25_jumps.csv",
        index=False,
    )

    pd.DataFrame(constant_rows).sort_values(
        "longest_constant_run_hours",
        ascending=False,
    ).to_csv(
        out_dir / "suspicious_constant_pm25_runs.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # PM2.5 vs PM10 consistency in history
    # -----------------------------------------------------------------

    cross_rows = []

    if (
        "pm2_5" in hist_names
        and "pm10" in hist_names
    ):
        p25_i = hist_names.index("pm2_5")
        p10_i = hist_names.index("pm10")

        p25 = X_hist[:, :, p25_i]
        p10 = X_hist[:, :, p10_i]

        m25 = X_hist_mask[:, :, p25_i] > 0
        m10 = X_hist_mask[:, :, p10_i] > 0

        both = m25 & m10

        valid_p25 = p25[both]
        valid_p10 = p10[both]

        cross_rows = [{
            "simultaneous_measurements": int(len(valid_p25)),
            "pm25_gt_pm10": int(
                np.sum(valid_p25 > valid_p10)
            ),
            "pm25_gt_1_5x_pm10": int(
                np.sum(valid_p25 > 1.5 * valid_p10)
            ),
            "pm25_gt_pm10_plus_20": int(
                np.sum(valid_p25 > valid_p10 + 20)
            ),
            "current_qc_rule_violation": int(
                np.sum(
                    (valid_p25 >= 50)
                    & (valid_p25 > 1.5 * valid_p10)
                    & (valid_p25 > valid_p10 + 20)
                )
            ),
        }]

    pd.DataFrame(cross_rows).to_csv(
        out_dir / "pm25_pm10_consistency.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Weather feature ranges
    # -----------------------------------------------------------------

    weather_rows = []

    for j, name in enumerate(fc_names):
        x = X_fc[:, :, j]
        m = X_fc_mask[:, :, j] > 0

        vals = x[m]

        row = distribution_stats(vals)
        row["feature"] = name

        weather_rows.append(row)

    pd.DataFrame(weather_rows).to_csv(
        out_dir / "forecast_weather_statistics.csv",
        index=False,
    )

    # -----------------------------------------------------------------
    # Simple summary
    # -----------------------------------------------------------------

    print()
    print("============================================================")
    print("EUROPE PM2.5 DATA QC SUMMARY")
    print("============================================================")

    print()
    print("Overall PM2.5 target distribution:")
    print(overall_dist.to_string(index=False))

    print()
    print("PM2.5 distribution by country:")
    print(
        country_dist[
            [
                "country",
                "samples",
                "p50",
                "p90",
                "p95",
                "p99",
                "p99_9",
                "max",
                "target_observed_pct",
            ]
        ].to_string(index=False)
    )

    print()
    print("Target threshold counts:")
    print(
        pd.DataFrame(threshold_rows).to_string(index=False)
    )

    if cross_rows:
        print()
        print("PM2.5 / PM10 consistency:")
        print(
            pd.DataFrame(cross_rows).to_string(index=False)
        )

    print()
    print("Largest PM2.5 targets:")
    print(
        top_values.head(20).to_string(index=False)
    )

    print()
    print("[info] QC outputs saved to:")
    print(out_dir.resolve())


if __name__ == "__main__":
    main()