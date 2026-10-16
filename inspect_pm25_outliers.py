#!/usr/bin/env python3
"""
Inspect suspicious PM2.5 outliers in the EEA-based forecasting dataset.

What it does
------------
1. Reads the clean AQ cache referenced by:
       <dataset-dir>/processed/aq_manifest.json

2. Finds all station-hour PM2.5 observations above --threshold
   (default 100 ug/m3).

3. For each suspicious observation:
   - prints/saves a local time window around the station
   - marks whether the value is part of a consecutive extreme episode
   - compares other selected stations at the same timestamp
   - identifies whether the value appears directly in the clean EEA hourly data

4. Optionally inspects the raw cached EEA parquet files:
   - raw Value
   - Unit
   - Validity
   - Verification
   - Start / End
   - Samplingpoint
   - Pollutant
   - DataCapture / ResultTime where available

5. Saves:
   outliers.csv
   outlier_windows.csv
   neighboring_stations_same_time.csv
   raw_eea_matches.csv
   episode_summary.csv
   qc_summary.md

Important
---------
This script does NOT delete or modify any data. It is purely diagnostic.

Typical use
-----------
python inspect_pm25_outliers.py \
    --dataset-dir datasets/hu_previous_runs \
    --cache-dir cache \
    --country HU \
    --threshold 100 \
    --window-hours 24 \
    --out-dir results/outlier_qc
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def log(msg: str):
    print(f"[info] {msg}", flush=True)


def warn(msg: str):
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def normalize_samplingpoint_id(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    s = str(x).strip().rstrip("/")
    return s.split("/")[-1]


def normalize_name(s: str) -> str:
    s = str(s).strip().lower().replace("µ", "u").replace("μ", "u")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def find_col(df: pd.DataFrame, candidates, required=True):
    norm = {normalize_name(c): c for c in df.columns}
    for cand in candidates:
        k = normalize_name(cand)
        if k in norm:
            return norm[k]
    for cand in candidates:
        k = normalize_name(cand)
        for nk, real in norm.items():
            if k and (k in nk or nk in k):
                return real
    if required:
        raise KeyError(
            f"Missing one of {candidates}; columns={list(df.columns)}"
        )
    return None


def load_clean_aq(dataset_dir: Path):
    processed = dataset_dir / "processed"
    manifest_path = processed / "aq_manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"Missing {manifest_path}")

    manifest = json.loads(manifest_path.read_text())
    clean_file = Path(manifest["aq_clean_file"])
    if not clean_file.exists():
        raise RuntimeError(f"Clean AQ cache does not exist: {clean_file}")

    aq = pd.read_parquet(clean_file)
    aq["station_id"] = aq["station_id"].astype(str)
    aq["timestamp"] = pd.to_datetime(aq["timestamp"], utc=True, errors="coerce")
    return processed, aq, clean_file


def load_selected(dataset_dir: Path):
    p = dataset_dir / "processed" / "stations_selected.csv"
    if not p.exists():
        raise RuntimeError(f"Missing {p}")
    x = pd.read_csv(p)
    x["station_id"] = x["station_id"].astype(str)
    return x


def assign_episode_ids(outliers: pd.DataFrame, gap_hours=2):
    """
    Group nearby extreme points from the same station into episodes.
    """
    x = outliers.sort_values(["station_id", "timestamp"]).copy()
    episode_ids = []
    episode_counter = 0

    for sid, g in x.groupby("station_id", sort=False):
        prev = None
        for idx, row in g.iterrows():
            ts = row["timestamp"]
            if prev is None or (ts - prev) > pd.Timedelta(hours=gap_hours):
                episode_counter += 1
            episode_ids.append((idx, episode_counter))
            prev = ts

    ep = pd.Series(
        {idx: ep_id for idx, ep_id in episode_ids},
        name="episode_id",
    )
    x["episode_id"] = ep
    return x.sort_index()


def build_outlier_windows(aq, outliers, window_hours):
    rows = []

    for _, o in outliers.iterrows():
        sid = o["station_id"]
        ts = o["timestamp"]

        g = aq[
            (aq["station_id"] == sid)
            & (aq["timestamp"] >= ts - pd.Timedelta(hours=window_hours))
            & (aq["timestamp"] <= ts + pd.Timedelta(hours=window_hours))
        ].copy()

        for _, r in g.iterrows():
            rows.append({
                "outlier_station_id": sid,
                "outlier_timestamp": ts,
                "outlier_pm2_5": float(o["pm2_5"]),
                "episode_id": int(o["episode_id"]),
                "relative_hour": int(
                    round((r["timestamp"] - ts).total_seconds() / 3600.0)
                ),
                "timestamp": r["timestamp"],
                "pm2_5": r.get("pm2_5", np.nan),
                "pm10": r.get("pm10", np.nan),
                "no2": r.get("no2", np.nan),
                "o3": r.get("o3", np.nan),
            })

    return pd.DataFrame(rows)


def build_neighbor_table(aq, outliers, selected):
    selected_ids = set(selected["station_id"].astype(str))
    aq_sel = aq[aq["station_id"].isin(selected_ids)].copy()

    rows = []
    for _, o in outliers.iterrows():
        ts = o["timestamp"]
        same = aq_sel[aq_sel["timestamp"] == ts].copy()

        for _, r in same.iterrows():
            rows.append({
                "outlier_station_id": o["station_id"],
                "outlier_timestamp": ts,
                "outlier_pm2_5": float(o["pm2_5"]),
                "episode_id": int(o["episode_id"]),
                "neighbor_station_id": r["station_id"],
                "neighbor_pm2_5": r.get("pm2_5", np.nan),
                "neighbor_pm10": r.get("pm10", np.nan),
                "neighbor_no2": r.get("no2", np.nan),
                "neighbor_o3": r.get("o3", np.nan),
            })

    return pd.DataFrame(rows)


def raw_parquet_files(cache_dir: Path, country: str):
    root = cache_dir / "eea" / "parquet" / country
    if not root.exists():
        return []
    return sorted(root.glob("*.parquet"))


def inspect_raw_eea(cache_dir, country, outliers):
    files = raw_parquet_files(cache_dir, country)
    if not files:
        warn(
            f"No raw EEA parquet files found under "
            f"{cache_dir / 'eea' / 'parquet' / country}"
        )
        return pd.DataFrame()

    wanted_times = set(pd.to_datetime(outliers["timestamp"], utc=True))
    wanted_stations = set(outliers["station_id"].astype(str))

    chunks = []

    for p in files:
        try:
            df = pd.read_parquet(p)
        except Exception as exc:
            warn(f"Skipping unreadable raw parquet {p.name}: {exc}")
            continue

        if df.empty:
            continue

        sp_col = find_col(df, ["Samplingpoint"], required=False)
        pol_col = find_col(df, ["Pollutant"], required=False)
        val_col = find_col(df, ["Value"], required=False)
        st_col = find_col(df, ["Start"], required=False)
        en_col = find_col(df, ["End"], required=False)

        if (
            sp_col is None
            or pol_col is None
            or val_col is None
            or (st_col is None and en_col is None)
        ):
            continue

        t_col = en_col or st_col

        x = pd.DataFrame({
            "source_file": p.name,
            "samplingpoint": df[sp_col].map(normalize_samplingpoint_id),
            "pollutant": pd.to_numeric(df[pol_col], errors="coerce"),
            "timestamp": pd.to_datetime(df[t_col], utc=True, errors="coerce"),
            "raw_value": pd.to_numeric(df[val_col], errors="coerce"),
        })

        # Optional metadata fields.
        for out_name, candidates in {
            "unit": ["Unit"],
            "validity": ["Validity"],
            "verification": ["Verification"],
            "result_time": ["ResultTime"],
            "data_capture": ["DataCapture"],
            "start": ["Start"],
            "end": ["End"],
        }.items():
            c = find_col(df, candidates, required=False)
            if c is not None:
                x[out_name] = df[c].values

        # EEA PM2.5 pollutant code = 6001.
        x = x[
            (x["pollutant"] == 6001)
            & (x["timestamp"].isin(wanted_times))
        ].copy()

        if not x.empty:
            chunks.append(x)

    if not chunks:
        return pd.DataFrame()

    raw = pd.concat(chunks, ignore_index=True)

    # Map raw samplingpoint -> station_id using selected station code embedded in
    # IDs where possible. This is only for easier inspection.
    def infer_station_id(sp):
        s = str(sp)
        m = re.search(r"SPO-(HU\d{4}[A-Z])", s)
        return m.group(1) if m else None

    raw["station_id_inferred"] = raw["samplingpoint"].map(infer_station_id)

    # Keep only suspicious selected stations if identifiable.
    raw = raw[
        raw["station_id_inferred"].isna()
        | raw["station_id_inferred"].isin(wanted_stations)
    ].copy()

    # Match outlier value/timestamp where possible.
    out_key = outliers[
        ["station_id", "timestamp", "pm2_5", "episode_id"]
    ].rename(columns={"pm2_5": "clean_pm2_5"})

    raw = raw.merge(
        out_key,
        left_on=["station_id_inferred", "timestamp"],
        right_on=["station_id", "timestamp"],
        how="left",
    )

    return raw.sort_values(
        ["timestamp", "station_id_inferred", "samplingpoint"]
    ).reset_index(drop=True)


def summarize_episodes(outliers):
    rows = []
    for ep_id, g in outliers.groupby("episode_id"):
        rows.append({
            "episode_id": int(ep_id),
            "station_id": str(g["station_id"].iloc[0]),
            "start": g["timestamp"].min(),
            "end": g["timestamp"].max(),
            "n_extreme_points": int(len(g)),
            "max_pm2_5": float(g["pm2_5"].max()),
            "median_pm2_5": float(g["pm2_5"].median()),
            "min_pm2_5": float(g["pm2_5"].min()),
        })
    return pd.DataFrame(rows).sort_values(
        ["max_pm2_5", "n_extreme_points"], ascending=False
    )


def make_markdown_summary(
    out_dir,
    threshold,
    aq,
    outliers,
    episodes,
    raw,
    neighbor,
):
    lines = []
    lines.append("# PM2.5 Outlier QC Summary")
    lines.append("")
    lines.append(f"- Threshold: **>{threshold:g} µg/m³**")
    lines.append(f"- Clean AQ rows: **{len(aq):,}**")
    lines.append(f"- Suspicious PM2.5 rows: **{len(outliers):,}**")
    lines.append(f"- Extreme episodes: **{len(episodes):,}**")
    lines.append("")

    if len(outliers):
        lines.append("## Highest clean AQ values")
        lines.append("")
        cols = ["station_id", "timestamp", "pm2_5", "episode_id"]
        lines.append(outliers.nlargest(20, "pm2_5")[cols].to_string(index=False))
        lines.append("")

    if len(episodes):
        lines.append("## Episode summary")
        lines.append("")
        lines.append(episodes.head(20).to_string(index=False))
        lines.append("")

    if len(raw):
        lines.append("## Raw EEA status counts")
        lines.append("")
        if "validity" in raw.columns:
            lines.append("Validity:")
            lines.append(raw["validity"].value_counts(dropna=False).to_string())
            lines.append("")
        if "verification" in raw.columns:
            lines.append("Verification:")
            lines.append(raw["verification"].value_counts(dropna=False).to_string())
            lines.append("")
        if "unit" in raw.columns:
            lines.append("Unit:")
            lines.append(raw["unit"].value_counts(dropna=False).to_string())
            lines.append("")

    lines.append("## Files")
    lines.append("")
    for name in [
        "outliers.csv",
        "outlier_windows.csv",
        "neighboring_stations_same_time.csv",
        "raw_eea_matches.csv",
        "episode_summary.csv",
    ]:
        lines.append(f"- `{name}`")

    (out_dir / "qc_summary.md").write_text("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dataset-dir",
        default="datasets/hu_previous_runs",
    )
    ap.add_argument(
        "--cache-dir",
        default="cache",
    )
    ap.add_argument(
        "--country",
        default="HU",
    )
    ap.add_argument(
        "--threshold",
        type=float,
        default=100.0,
    )
    ap.add_argument(
        "--window-hours",
        type=int,
        default=24,
    )
    ap.add_argument(
        "--episode-gap-hours",
        type=int,
        default=2,
        help=(
            "Two threshold exceedances from the same station are considered "
            "one episode if separated by at most this many hours."
        ),
    )
    ap.add_argument(
        "--out-dir",
        default="results/outlier_qc",
    )
    args = ap.parse_args()

    dataset_dir = Path(args.dataset_dir)
    cache_dir = Path(args.cache_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    processed, aq, clean_file = load_clean_aq(dataset_dir)
    selected = load_selected(dataset_dir)

    log(f"clean AQ source: {clean_file}")
    log(f"clean AQ rows  : {len(aq):,}")

    outliers = aq[
        aq["pm2_5"].notna()
        & (aq["pm2_5"] > args.threshold)
    ].copy()

    if outliers.empty:
        log(f"No PM2.5 values above {args.threshold:g}.")
        return

    outliers = assign_episode_ids(
        outliers,
        gap_hours=args.episode_gap_hours,
    )

    outliers = outliers.sort_values(
        ["pm2_5"], ascending=False
    ).reset_index(drop=True)

    episodes = summarize_episodes(outliers)
    windows = build_outlier_windows(
        aq,
        outliers,
        window_hours=args.window_hours,
    )
    neighbors = build_neighbor_table(
        aq,
        outliers,
        selected,
    )
    raw = inspect_raw_eea(
        cache_dir,
        args.country,
        outliers,
    )

    outliers.to_csv(out_dir / "outliers.csv", index=False)
    windows.to_csv(out_dir / "outlier_windows.csv", index=False)
    neighbors.to_csv(
        out_dir / "neighboring_stations_same_time.csv",
        index=False,
    )
    raw.to_csv(out_dir / "raw_eea_matches.csv", index=False)
    episodes.to_csv(out_dir / "episode_summary.csv", index=False)

    make_markdown_summary(
        out_dir,
        args.threshold,
        aq,
        outliers,
        episodes,
        raw,
        neighbors,
    )

    print()
    print("TOP 30 CLEAN-AQ OUTLIERS")
    print(
        outliers[
            ["station_id", "timestamp", "pm2_5", "episode_id"]
        ].head(30).to_string(index=False)
    )

    print()
    print("TOP EPISODES")
    print(episodes.head(20).to_string(index=False))

    if len(raw):
        print()
        print("RAW EEA MATCHES FOR TOP VALUES")
        show_cols = [
            c for c in [
                "station_id_inferred",
                "timestamp",
                "raw_value",
                "clean_pm2_5",
                "unit",
                "validity",
                "verification",
                "samplingpoint",
                "source_file",
            ]
            if c in raw.columns
        ]
        print(
            raw.sort_values("raw_value", ascending=False)[show_cols]
            .head(40)
            .to_string(index=False)
        )

        if "validity" in raw.columns:
            print()
            print("RAW VALIDITY COUNTS")
            print(raw["validity"].value_counts(dropna=False).to_string())

        if "verification" in raw.columns:
            print()
            print("RAW VERIFICATION COUNTS")
            print(raw["verification"].value_counts(dropna=False).to_string())

    print()
    log(f"QC output saved to: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
