#!/usr/bin/env python3

import argparse
from pathlib import Path
import re

import numpy as np
import pandas as pd


def dist_stats(x):
    x = pd.to_numeric(pd.Series(x), errors="coerce").dropna().to_numpy()
    if len(x) == 0:
        return {"n": 0, "mean": np.nan, "std": np.nan, "p50": np.nan,
                "p90": np.nan, "p95": np.nan, "p99": np.nan,
                "p99_9": np.nan, "max": np.nan}
    return {
        "n": len(x),
        "mean": float(np.mean(x)),
        "std": float(np.std(x)),
        "p50": float(np.percentile(x, 50)),
        "p90": float(np.percentile(x, 90)),
        "p95": float(np.percentile(x, 95)),
        "p99": float(np.percentile(x, 99)),
        "p99_9": float(np.percentile(x, 99.9)),
        "max": float(np.max(x)),
    }


def longest_constant_run(x, tol=1e-6):
    vals = np.asarray(x, dtype=float)
    best = cur = 0
    prev = np.nan
    for v in vals:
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


def station_count_from_filename(p: Path) -> int:
    m = re.search(r"_(\d+)stations\.parquet$", p.name)
    return int(m.group(1)) if m else -1


def choose_country_file(cache_dir, country):
    """Select exactly one clean AQ parquet for each country.

    Preference order:
      1) largest station count encoded in filename
      2) newest modification time
      3) largest file size

    This prevents stale cache versions from being loaded twice.
    """
    clean_dir = Path(cache_dir) / "clean"
    files = list(clean_dir.glob(f"aq_{country}_*stations.parquet"))
    if not files:
        raise FileNotFoundError(
            f"No clean AQ parquet found for {country} in {clean_dir}"
        )

    ranked = sorted(
        files,
        key=lambda p: (
            station_count_from_filename(p),
            p.stat().st_mtime,
            p.stat().st_size,
        ),
        reverse=True,
    )
    chosen = ranked[0]

    if len(ranked) > 1:
        print(
            f"[info] {country}: found {len(ranked)} clean AQ cache files; "
            f"using {chosen.name}"
        )
        for other in ranked[1:]:
            print(f"       ignoring alternate/stale cache: {other.name}")

    return chosen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument(
        "--countries", nargs="+",
        default=["HU", "PL", "RO", "SI", "SK", "CZ", "DE", "AT", "HR"],
    )
    ap.add_argument("--out-dir", default="results/europe_clean_aq_qc")
    ap.add_argument("--jump-threshold", type=float, default=50.0)
    ap.add_argument("--constant-run-min-hours", type=int, default=12)
    ap.add_argument("--top-n", type=int, default=200)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_frames = []
    print("[info] loading clean AQ files...")

    for country in args.countries:
        try:
            p = choose_country_file(args.cache_dir, country)
        except FileNotFoundError as exc:
            print(f"[warn] {country}: {exc}")
            continue

        df = pd.read_parquet(p)
        if "timestamp" not in df.columns or "station_id" not in df.columns:
            print(f"[warn] {country}: missing timestamp/station_id")
            continue

        df = df.copy()
        df["country"] = country
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
        df = df.dropna(subset=["station_id", "timestamp"])

        before = len(df)
        df = (
            df.sort_values(["station_id", "timestamp"])
              .drop_duplicates(["station_id", "timestamp"], keep="last")
        )
        removed = before - len(df)
        all_frames.append(df)

        msg = f"[info] {country}: {len(df):,} station-hours from {p.name}"
        if removed:
            msg += f" ({removed:,} duplicate station-hours removed)"
        print(msg)

    if not all_frames:
        raise RuntimeError("No clean AQ data loaded.")

    aq = pd.concat(all_frames, ignore_index=True)

    dup = aq.duplicated(["country", "station_id", "timestamp"], keep=False)
    if dup.any():
        raise RuntimeError(
            f"Unexpected duplicate country/station/timestamp rows after loading: "
            f"{int(dup.sum())}"
        )

    aq = aq.sort_values(["country", "station_id", "timestamp"]).reset_index(drop=True)

    print()
    print(f"[info] total station-hours: {len(aq):,}")
    print(f"[info] stations: {aq[['country','station_id']].drop_duplicates().shape[0]:,}")

    pollutants = ["pm2_5", "pm10", "no2", "o3"]
    rows = []
    for pol in pollutants:
        if pol in aq.columns:
            r = dist_stats(aq[pol])
            r["pollutant"] = pol
            rows.append(r)
    pd.DataFrame(rows).to_csv(out_dir / "pollutant_distribution_overall.csv", index=False)

    country_rows = []
    for country, g in aq.groupby("country"):
        if "pm2_5" not in g.columns:
            continue
        r = dist_stats(g["pm2_5"])
        r["country"] = country
        vals = pd.to_numeric(g["pm2_5"], errors="coerce")
        for thr in [25, 50, 100, 200, 500]:
            r[f"n_gt_{thr}"] = int((vals > thr).sum())
        country_rows.append(r)
    country_stats = pd.DataFrame(country_rows)
    country_stats.to_csv(out_dir / "pm25_distribution_by_country.csv", index=False)

    cols = [c for c in ["country", "station_id", "timestamp", "pm2_5", "pm10", "no2", "o3"] if c in aq.columns]
    largest = (
        aq.dropna(subset=["pm2_5"])
          .sort_values("pm2_5", ascending=False)
          .head(args.top_n)[cols]
    )
    largest.to_csv(out_dir / "largest_pm25_station_hours.csv", index=False)

    jump_rows = []
    for (country, sid), g in aq.groupby(["country", "station_id"], sort=False):
        g = g.sort_values("timestamp").reset_index(drop=True)
        pm = pd.to_numeric(g["pm2_5"], errors="coerce")
        dt = g["timestamp"].diff().dt.total_seconds() / 3600
        diff = pm.diff()
        valid = pm.notna() & pm.shift(1).notna() & (dt == 1)
        idxs = np.where(valid & (diff.abs() >= args.jump_threshold))[0]
        for i in idxs:
            r = {
                "country": country,
                "station_id": sid,
                "timestamp_before": g.loc[i - 1, "timestamp"],
                "timestamp_after": g.loc[i, "timestamp"],
                "pm25_before": pm.iloc[i - 1],
                "pm25_after": pm.iloc[i],
                "signed_jump": diff.iloc[i],
                "absolute_jump": abs(diff.iloc[i]),
            }
            for pol in ["pm10", "no2", "o3"]:
                if pol in g.columns:
                    r[f"{pol}_before"] = g.loc[i - 1, pol]
                    r[f"{pol}_after"] = g.loc[i, pol]
            jump_rows.append(r)

    jumps = pd.DataFrame(jump_rows)
    if not jumps.empty:
        jumps = jumps.sort_values("absolute_jump", ascending=False)
    jumps.to_csv(out_dir / "pm25_hourly_jumps.csv", index=False)

    constant_rows = []
    for (country, sid), g in aq.groupby(["country", "station_id"], sort=False):
        g = g.sort_values("timestamp")
        run = longest_constant_run(pd.to_numeric(g["pm2_5"], errors="coerce"))
        if run >= args.constant_run_min_hours:
            constant_rows.append({
                "country": country,
                "station_id": sid,
                "longest_constant_run_hours": run,
            })

    const = pd.DataFrame(constant_rows)
    if not const.empty:
        const = const.sort_values("longest_constant_run_hours", ascending=False)
    const.to_csv(out_dir / "pm25_constant_runs.csv", index=False)

    if "pm2_5" in aq.columns and "pm10" in aq.columns:
        p25 = pd.to_numeric(aq["pm2_5"], errors="coerce")
        p10 = pd.to_numeric(aq["pm10"], errors="coerce")
        both = p25.notna() & p10.notna()
        q = aq.loc[both, ["country", "station_id", "timestamp", "pm2_5", "pm10"]].copy()
        q["ratio"] = pd.to_numeric(q["pm2_5"], errors="coerce") / pd.to_numeric(q["pm10"], errors="coerce")
        q["difference"] = pd.to_numeric(q["pm2_5"], errors="coerce") - pd.to_numeric(q["pm10"], errors="coerce")
        q["gt_pm10"] = q["pm2_5"] > q["pm10"]
        q["gt_1_5x"] = q["pm2_5"] > 1.5 * q["pm10"]
        q["gt_plus_20"] = q["pm2_5"] > q["pm10"] + 20
        q["qc_violation"] = (q["pm2_5"] >= 50) & q["gt_1_5x"] & q["gt_plus_20"]

        pd.DataFrame([{
            "simultaneous_measurements": len(q),
            "pm25_gt_pm10": int(q["gt_pm10"].sum()),
            "pm25_gt_1_5x_pm10": int(q["gt_1_5x"].sum()),
            "pm25_gt_pm10_plus_20": int(q["gt_plus_20"].sum()),
            "qc_rule_violations": int(q["qc_violation"].sum()),
        }]).to_csv(out_dir / "pm25_pm10_consistency_summary.csv", index=False)

        suspicious = q[q["gt_1_5x"] | q["gt_plus_20"]].sort_values(
            ["difference", "ratio"], ascending=False
        )
        suspicious.head(args.top_n).to_csv(out_dir / "pm25_pm10_suspicious.csv", index=False)

    station_rows = []
    for (country, sid), g in aq.groupby(["country", "station_id"]):
        vals = pd.to_numeric(g["pm2_5"], errors="coerce")
        r = {
            "country": country,
            "station_id": sid,
            "first_timestamp": g["timestamp"].min(),
            "last_timestamp": g["timestamp"].max(),
            "station_hours": len(g),
            "pm25_observed_hours": int(vals.notna().sum()),
        }
        r.update(dist_stats(vals))
        station_rows.append(r)
    pd.DataFrame(station_rows).to_csv(out_dir / "station_pm25_statistics.csv", index=False)

    print()
    print("============================================")
    print("CLEAN AQ TIMESERIES QC")
    print("============================================")
    print()
    print("PM2.5 by country:")
    print(country_stats[["country", "n", "p50", "p90", "p95", "p99", "p99_9", "max", "n_gt_50", "n_gt_100", "n_gt_200", "n_gt_500"]].to_string(index=False))
    print()
    print("Largest PM2.5 values:")
    print(largest.head(20).to_string(index=False))
    if not jumps.empty:
        print()
        print("Largest hourly jumps:")
        print(jumps.head(20).to_string(index=False))
    print()
    print(f"[info] outputs saved to: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
