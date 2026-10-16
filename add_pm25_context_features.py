#!/usr/bin/env python3
"""
Add calendar + station/location context to an existing pooled PM2.5 dataset.

Input layout
------------
<dataset-dir>/processed/
    samples_all_stations.npz
    sample_index.csv
    stations.csv
    feature_names.json              (optional)

Output layout
-------------
<out-dir>/processed/
    samples_all_stations.npz        original arrays + context arrays
    sample_index.csv                copied
    stations.csv                    copied
    feature_names.json              copied/extended
    context_feature_names.json
    context_metadata.json

New arrays
----------
X_static_context:
    shape (N, F_static)
    Per-sample station/location context:
      - latitude
      - longitude
      - country one-hot
      - station_type one-hot
      - area_type one-hot

X_calendar_fc:
    shape (N, 24, F_calendar)
    Context for the TARGET timestamp of each forecast horizon:
      - hour sin/cos
      - day-of-week sin/cos
      - day-of-week one-hot (Mon..Sun)
      - weekend flag
      - Sunday flag
      - month sin/cos
      - month one-hot
      - day-of-year sin/cos

Why target-time calendar?
-------------------------
For a +1 ... +24 h forecast, the relevant weekday/hour/month may change inside
the forecast horizon. Therefore calendar features are generated separately for
each target hour, not only once at the decision time.

No target values are used to construct these features, so the script does not
introduce target leakage.

Example
-------
python add_pm25_context_features.py \
    --dataset-dir datasets/europe_previous_runs \
    --out-dir datasets/europe_previous_runs_context
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def canonicalize_text(x):
    if pd.isna(x):
        return "unknown"

    s = str(x).strip()

    if not s or s.lower() in {"nan", "none", "null"}:
        return "unknown"

    # Make names stable/safe for feature labels.
    s = (
        s.lower()
        .replace('"', "")
        .replace("'", "")
        .replace("/", "_")
        .replace("\\", "_")
        .replace("-", "_")
        .replace(" ", "_")
    )

    while "__" in s:
        s = s.replace("__", "_")

    return s.strip("_") or "unknown"


def find_first_column(df: pd.DataFrame, candidates):
    lower = {c.lower(): c for c in df.columns}

    for wanted in candidates:
        if wanted.lower() in lower:
            return lower[wanted.lower()]

    return None


def one_hot(values, categories):
    cat_to_i = {c: i for i, c in enumerate(categories)}

    out = np.zeros((len(values), len(categories)), dtype=np.float32)

    for row_i, v in enumerate(values):
        j = cat_to_i.get(v)
        if j is not None:
            out[row_i, j] = 1.0

    return out


def copy_if_exists(src: Path, dst: Path):
    if src.exists():
        shutil.copy2(src, dst)


def build_station_lookup(sample_index: pd.DataFrame, stations: pd.DataFrame):
    """
    Attach station metadata to every sample robustly.

    Preferred join:
      station_idx_global

    Fallback:
      country + station_id

    Final fallback:
      station_id
    """

    # Avoid duplicate column collisions from sample_index.
    metadata_cols = list(stations.columns)

    if (
        "station_idx_global" in sample_index.columns
        and "station_idx_global" in stations.columns
    ):
        st = stations.drop_duplicates("station_idx_global", keep="last")

        merged = sample_index[["station_idx_global"]].merge(
            st,
            on="station_idx_global",
            how="left",
            validate="many_to_one",
        )
        return merged

    if all(c in sample_index.columns for c in ["country", "station_id"]) and \
       all(c in stations.columns for c in ["country", "station_id"]):

        st = stations.drop_duplicates(
            ["country", "station_id"],
            keep="last",
        )

        merged = sample_index[["country", "station_id"]].merge(
            st,
            on=["country", "station_id"],
            how="left",
            validate="many_to_one",
        )
        return merged

    if "station_id" in sample_index.columns and "station_id" in stations.columns:
        # Only safe if station_id is globally unique.
        if stations["station_id"].duplicated().any():
            dup = (
                stations.loc[
                    stations["station_id"].duplicated(keep=False),
                    "station_id",
                ]
                .astype(str)
                .unique()
            )
            raise RuntimeError(
                "station_idx_global unavailable and station_id is not globally "
                f"unique. Example duplicates: {dup[:10].tolist()}"
            )

        st = stations.drop_duplicates("station_id", keep="last")

        merged = sample_index[["station_id"]].merge(
            st,
            on="station_id",
            how="left",
            validate="many_to_one",
        )
        return merged

    raise RuntimeError(
        "Could not join station metadata. Need either station_idx_global, "
        "country+station_id, or globally unique station_id."
    )


# ---------------------------------------------------------------------
# Static context
# ---------------------------------------------------------------------

def build_static_context(sample_index, stations):
    meta = build_station_lookup(sample_index, stations)

    lat_col = find_first_column(
        meta,
        ["lat", "latitude", "station_lat", "station_latitude"],
    )
    lon_col = find_first_column(
        meta,
        ["lon", "longitude", "station_lon", "station_longitude"],
    )
    country_col = find_first_column(meta, ["country", "country_code"])
    station_type_col = find_first_column(
        meta,
        ["station_type", "Air Quality Station Type", "AirQualityStationType"],
    )
    area_type_col = find_first_column(
        meta,
        ["area_type", "Air Quality Station Area", "AirQualityStationArea"],
    )

    if lat_col is None or lon_col is None:
        raise RuntimeError(
            "Could not find latitude/longitude columns in stations.csv. "
            f"Available columns: {list(stations.columns)}"
        )

    lat = pd.to_numeric(meta[lat_col], errors="coerce")
    lon = pd.to_numeric(meta[lon_col], errors="coerce")

    if lat.isna().any() or lon.isna().any():
        print(
            f"[warn] missing station coordinates: "
            f"lat={lat.isna().sum():,}, lon={lon.isna().sum():,}; "
            "filling missing values with training-neutral global medians"
        )

    lat_fill = float(lat.median()) if lat.notna().any() else 0.0
    lon_fill = float(lon.median()) if lon.notna().any() else 0.0

    lat_arr = lat.fillna(lat_fill).to_numpy(dtype=np.float32)
    lon_arr = lon.fillna(lon_fill).to_numpy(dtype=np.float32)

    blocks = [
        lat_arr[:, None],
        lon_arr[:, None],
    ]
    names = ["latitude", "longitude"]

    category_metadata = {}

    categorical_defs = [
        ("country", country_col),
        ("station_type", station_type_col),
        ("area_type", area_type_col),
    ]

    for feature_group, col in categorical_defs:
        if col is None:
            print(
                f"[warn] no {feature_group} column found; "
                f"adding only {feature_group}=unknown"
            )
            vals = np.array(["unknown"] * len(meta), dtype=object)
        else:
            vals = np.array(
                [canonicalize_text(x) for x in meta[col]],
                dtype=object,
            )

        categories = sorted(set(vals.tolist()))

        # Always make unknown a possible category so later unseen metadata
        # can be represented safely if this encoder is reused.
        if "unknown" not in categories:
            categories.append("unknown")
            categories = sorted(categories)

        oh = one_hot(vals, categories)

        blocks.append(oh)
        names.extend(
            [f"{feature_group}__{c}" for c in categories]
        )

        category_metadata[feature_group] = categories

    X_static = np.concatenate(blocks, axis=1).astype(
        np.float32,
        copy=False,
    )

    metadata = {
        "latitude_column": lat_col,
        "longitude_column": lon_col,
        "country_column": country_col,
        "station_type_column": station_type_col,
        "area_type_column": area_type_col,
        "coordinate_fill": {
            "latitude": lat_fill,
            "longitude": lon_fill,
        },
        "categories": category_metadata,
    }

    return X_static, names, metadata


# ---------------------------------------------------------------------
# Forecast-calendar context
# ---------------------------------------------------------------------

def build_calendar_context(decision_times, horizon=24):
    decision = pd.to_datetime(decision_times, utc=True)

    n = len(decision)

    # We create the tensor in blocks and concatenate at the end.
    feature_blocks = []
    names = []

    # Shape: N x H
    hours_ahead = np.arange(1, horizon + 1, dtype=np.int16)

    # pandas broadcasting via numpy datetime64 ns.
    decision_np = decision.to_numpy(dtype="datetime64[ns]")
    target_np = (
        decision_np[:, None]
        + hours_ahead[None, :].astype("timedelta64[h]")
    )

    flat_target = pd.DatetimeIndex(
        target_np.reshape(-1)
    ).tz_localize("UTC")

    hour = flat_target.hour.to_numpy().reshape(n, horizon)
    dow = flat_target.dayofweek.to_numpy().reshape(n, horizon)  # Mon=0
    month = flat_target.month.to_numpy().reshape(n, horizon)
    doy = flat_target.dayofyear.to_numpy().reshape(n, horizon)

    two_pi = 2.0 * np.pi

    # Hour of day.
    hour_sin = np.sin(two_pi * hour / 24.0).astype(np.float32)
    hour_cos = np.cos(two_pi * hour / 24.0).astype(np.float32)

    feature_blocks += [hour_sin[..., None], hour_cos[..., None]]
    names += ["hour_sin", "hour_cos"]

    # Day of week cyclic.
    dow_sin = np.sin(two_pi * dow / 7.0).astype(np.float32)
    dow_cos = np.cos(two_pi * dow / 7.0).astype(np.float32)

    feature_blocks += [dow_sin[..., None], dow_cos[..., None]]
    names += ["dow_sin", "dow_cos"]

    # Day-of-week one-hot is useful because Sunday can have a specific
    # traffic/emission regime that a smooth cyclic representation need
    # not capture perfectly.
    dow_labels = [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]

    for k, label in enumerate(dow_labels):
        block = (dow == k).astype(np.float32)[..., None]
        feature_blocks.append(block)
        names.append(f"dow__{label}")

    weekend = (dow >= 5).astype(np.float32)
    sunday = (dow == 6).astype(np.float32)

    feature_blocks += [weekend[..., None], sunday[..., None]]
    names += ["is_weekend", "is_sunday"]

    # Month cyclic.
    # Use month-1 so January=0 and December is cyclically adjacent to January.
    month0 = month - 1
    month_sin = np.sin(two_pi * month0 / 12.0).astype(np.float32)
    month_cos = np.cos(two_pi * month0 / 12.0).astype(np.float32)

    feature_blocks += [month_sin[..., None], month_cos[..., None]]
    names += ["month_sin", "month_cos"]

    # Month one-hot.
    month_labels = [
        "jan", "feb", "mar", "apr", "may", "jun",
        "jul", "aug", "sep", "oct", "nov", "dec",
    ]

    for k, label in enumerate(month_labels, start=1):
        block = (month == k).astype(np.float32)[..., None]
        feature_blocks.append(block)
        names.append(f"month__{label}")

    # Day-of-year cyclic captures smooth annual seasonality.
    # 365.25 avoids a hard assumption about leap-year length.
    doy0 = doy - 1
    doy_sin = np.sin(two_pi * doy0 / 365.25).astype(np.float32)
    doy_cos = np.cos(two_pi * doy0 / 365.25).astype(np.float32)

    feature_blocks += [doy_sin[..., None], doy_cos[..., None]]
    names += ["doy_sin", "doy_cos"]

    X_calendar = np.concatenate(
        feature_blocks,
        axis=2,
    ).astype(np.float32, copy=False)

    return X_calendar, names


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--dataset-dir",
        required=True,
        help="Existing pooled dataset, e.g. datasets/europe_previous_runs",
    )
    ap.add_argument(
        "--out-dir",
        required=True,
        help="Output dataset directory",
    )

    args = ap.parse_args()

    src = Path(args.dataset_dir)
    src_p = src / "processed"

    out = Path(args.out_dir)
    out_p = out / "processed"
    out_p.mkdir(parents=True, exist_ok=True)

    npz_path = src_p / "samples_all_stations.npz"
    index_path = src_p / "sample_index.csv"
    stations_path = src_p / "stations.csv"

    if not npz_path.exists():
        raise FileNotFoundError(npz_path)
    if not index_path.exists():
        raise FileNotFoundError(index_path)
    if not stations_path.exists():
        raise FileNotFoundError(stations_path)

    print("[info] loading dataset...")

    d = np.load(npz_path, allow_pickle=False)
    sample_index = pd.read_csv(index_path)
    stations = pd.read_csv(stations_path)

    n = len(sample_index)

    if "y" not in d.files:
        raise RuntimeError("NPZ has no y array")

    if d["y"].shape[0] != n:
        raise RuntimeError(
            f"sample_index rows={n:,} but NPZ samples={d['y'].shape[0]:,}"
        )

    # -------------------------------------------------------------
    # Decision timestamps
    # -------------------------------------------------------------

    if "decision_time_utc" in sample_index.columns:
        decision_times = pd.to_datetime(
            sample_index["decision_time_utc"],
            utc=True,
        )
    elif "t0" in d.files:
        decision_times = pd.to_datetime(
            d["t0"],
            utc=True,
        )
    else:
        raise RuntimeError(
            "Need decision_time_utc in sample_index.csv or t0 in NPZ."
        )

    horizon = int(d["y"].shape[1])

    # -------------------------------------------------------------
    # Static metadata
    # -------------------------------------------------------------

    print("[info] building static station/location context...")

    X_static, static_names, static_meta = build_static_context(
        sample_index,
        stations,
    )

    # -------------------------------------------------------------
    # Calendar
    # -------------------------------------------------------------

    print("[info] building target-time calendar context...")

    X_calendar, calendar_names = build_calendar_context(
        decision_times,
        horizon=horizon,
    )

    # -------------------------------------------------------------
    # Validate
    # -------------------------------------------------------------

    if X_static.shape[0] != n:
        raise RuntimeError("Static context sample count mismatch")

    if X_calendar.shape[:2] != (n, horizon):
        raise RuntimeError("Calendar context shape mismatch")

    if not np.isfinite(X_static).all():
        raise RuntimeError("Non-finite value in X_static_context")

    if not np.isfinite(X_calendar).all():
        raise RuntimeError("Non-finite value in X_calendar_fc")

    # -------------------------------------------------------------
    # Save NPZ: preserve every existing array exactly and append
    # context arrays.
    # -------------------------------------------------------------

    print("[info] writing augmented NPZ...")

    arrays = {k: d[k] for k in d.files}
    arrays["X_static_context"] = X_static
    arrays["X_calendar_fc"] = X_calendar

    np.savez_compressed(
        out_p / "samples_all_stations.npz",
        **arrays,
    )

    # -------------------------------------------------------------
    # Copy/extend metadata files
    # -------------------------------------------------------------

    shutil.copy2(index_path, out_p / "sample_index.csv")
    shutil.copy2(stations_path, out_p / "stations.csv")

    feature_names_path = src_p / "feature_names.json"

    if feature_names_path.exists():
        try:
            feature_meta = json.loads(
                feature_names_path.read_text()
            )
        except Exception:
            feature_meta = {}

        feature_meta["static_context_features"] = static_names
        feature_meta["calendar_forecast_features"] = calendar_names

        (out_p / "feature_names.json").write_text(
            json.dumps(feature_meta, indent=2)
        )

    # Preserve multicountry metadata if present.
    copy_if_exists(
        src_p / "multicountry_metadata.json",
        out_p / "multicountry_metadata.json",
    )

    context_feature_names = {
        "X_static_context": static_names,
        "X_calendar_fc": calendar_names,
    }

    (out_p / "context_feature_names.json").write_text(
        json.dumps(context_feature_names, indent=2)
    )

    context_metadata = {
        "source_dataset": str(src.resolve()),
        "n_samples": n,
        "forecast_horizon": horizon,
        "X_static_context_shape": list(X_static.shape),
        "X_calendar_fc_shape": list(X_calendar.shape),
        "static_metadata": static_meta,
        "calendar_definition": {
            "timestamp_basis": "target_time = decision_time + horizon_h",
            "day_of_week_convention": "Monday=0 ... Sunday=6",
            "weekend": "Saturday or Sunday",
            "seasonality": "month sin/cos + month one-hot + day-of-year sin/cos",
            "target_leakage": False,
        },
    }

    (out_p / "context_metadata.json").write_text(
        json.dumps(context_metadata, indent=2)
    )

    # -------------------------------------------------------------
    # Report
    # -------------------------------------------------------------

    print()
    print("=" * 80)
    print("CONTEXT-AUGMENTED DATASET")
    print("=" * 80)
    print(f"samples              : {n:,}")
    print(f"forecast horizon     : {horizon}")
    print(f"X_static_context     : {X_static.shape}")
    print(f"X_calendar_fc        : {X_calendar.shape}")
    print()
    print(f"static features ({len(static_names)}):")
    for name in static_names:
        print(f"  {name}")
    print()
    print(f"calendar features ({len(calendar_names)}):")
    for name in calendar_names:
        print(f"  {name}")
    print()
    print(f"[info] saved to: {out_p.resolve()}")


if __name__ == "__main__":
    main()
