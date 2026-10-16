#!/usr/bin/env python3

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


DEFAULT_COUNTRIES = [
    "HU",
    "PL",
    "RO",
    "SI",
    "SK",
    "CZ",
    "DE",
    "AT",
    "HR",
]


def load_country_dataset(root: Path, country: str):
    base = root / f"{country}_previous_runs" / "processed"

    npz_path = base / "samples_all_stations.npz"
    index_path = base / "sample_index.csv"
    stations_path = base / "stations_selected.csv"
    features_path = base / "feature_names.json"

    if not npz_path.exists():
        raise FileNotFoundError(f"Missing: {npz_path}")

    if not index_path.exists():
        raise FileNotFoundError(f"Missing: {index_path}")

    if not stations_path.exists():
        raise FileNotFoundError(f"Missing: {stations_path}")

    d = np.load(npz_path, allow_pickle=False)

    required = [
        "X_hist",
        "X_hist_mask",
        "X_weather_fc",
        "X_weather_fc_mask",
        "y",
        "y_mask",
        "station_idx",
        "t0",
        "target_start",
    ]

    missing = [k for k in required if k not in d.files]
    if missing:
        raise RuntimeError(
            f"{country}: missing NPZ arrays: {missing}; "
            f"available={d.files}"
        )

    sample_index = pd.read_csv(index_path)
    stations = pd.read_csv(stations_path)

    features = None
    if features_path.exists():
        with open(features_path, "r") as f:
            features = json.load(f)

    return {
        "country": country,
        "base": base,
        "npz": d,
        "sample_index": sample_index,
        "stations": stations,
        "features": features,
    }


def check_shapes(ref, cur, country):
    checks = [
        ("X_hist", 1),
        ("X_hist_mask", 1),
        ("X_weather_fc", 1),
        ("X_weather_fc_mask", 1),
        ("y", 1),
        ("y_mask", 1),
    ]

    for key, from_axis in checks:
        a = ref[key].shape[from_axis:]
        b = cur[key].shape[from_axis:]

        if a != b:
            raise RuntimeError(
                f"{country}: incompatible {key} shape: "
                f"{cur[key].shape} vs reference {ref[key].shape}"
            )


def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--datasets-dir",
        default="datasets",
    )
    ap.add_argument(
        "--out-dir",
        default="datasets/europe_previous_runs",
    )
    ap.add_argument(
        "--countries",
        nargs="+",
        default=DEFAULT_COUNTRIES,
    )

    args = ap.parse_args()

    root = Path(args.datasets_dir)
    out = Path(args.out_dir)
    processed_out = out / "processed"
    processed_out.mkdir(parents=True, exist_ok=True)

    countries = [c.upper() for c in args.countries]

    print("[info] countries:", ", ".join(countries))

    loaded = []

    for country in countries:
        try:
            x = load_country_dataset(root, country)
            loaded.append(x)

            d = x["npz"]

            print(
                f"[info] {country}: "
                f"samples={len(d['y']):,}, "
                f"stations={x['stations']['station_id'].nunique():,}, "
                f"target_labels={int(d['y_mask'].sum()):,}"
            )

        except FileNotFoundError as exc:
            print(f"[warn] {country}: {exc}")

    if not loaded:
        raise RuntimeError("No country datasets found.")

    # ---------------------------------------------------------
    # Validate tensor compatibility
    # ---------------------------------------------------------

    ref = loaded[0]["npz"]

    for x in loaded[1:]:
        check_shapes(ref, x["npz"], x["country"])

    # ---------------------------------------------------------
    # Combined outputs
    # ---------------------------------------------------------

    X_hist_all = []
    X_hist_mask_all = []
    X_weather_fc_all = []
    X_weather_fc_mask_all = []
    y_all = []
    y_mask_all = []
    t0_all = []
    target_start_all = []

    station_idx_global_all = []
    country_idx_all = []

    station_tables = []
    sample_index_tables = []

    global_station_offset = 0

    country_to_idx = {
        c: i for i, c in enumerate([x["country"] for x in loaded])
    }

    # ---------------------------------------------------------
    # Merge country by country
    # ---------------------------------------------------------

    for x in loaded:
        country = x["country"]
        d = x["npz"]
        stations = x["stations"].copy()
        sample_index = x["sample_index"].copy()

        n_samples = len(d["y"])

        local_station_idx = d["station_idx"].astype(np.int64)

        # Map local station index -> global station index.
        unique_local = sorted(np.unique(local_station_idx).tolist())

        local_to_global = {
            local_idx: global_station_offset + i
            for i, local_idx in enumerate(unique_local)
        }

        global_station_idx = np.array(
            [local_to_global[int(i)] for i in local_station_idx],
            dtype=np.int32,
        )

        # -----------------------------------------------------
        # Station metadata table
        # -----------------------------------------------------

        if "station_idx" not in stations.columns:
            raise RuntimeError(
                f"{country}: stations_selected.csv has no station_idx column"
            )

        stations["country"] = country
        stations["country_idx"] = country_to_idx[country]
        stations["station_idx_local"] = stations["station_idx"].astype(int)

        stations["station_idx_global"] = stations[
            "station_idx_local"
        ].map(local_to_global)

        if stations["station_idx_global"].isna().any():
            bad = stations[
                stations["station_idx_global"].isna()
            ]["station_idx_local"].tolist()

            raise RuntimeError(
                f"{country}: station mapping failed for local indices {bad}"
            )

        stations["station_idx_global"] = (
            stations["station_idx_global"].astype(int)
        )

        station_tables.append(stations)

        # -----------------------------------------------------
        # Sample index metadata
        # -----------------------------------------------------

        if len(sample_index) != n_samples:
            raise RuntimeError(
                f"{country}: sample_index rows={len(sample_index)} "
                f"but NPZ samples={n_samples}"
            )

        sample_index["country"] = country
        sample_index["country_idx"] = country_to_idx[country]
        sample_index["station_idx_global"] = global_station_idx

        sample_index_tables.append(sample_index)

        # -----------------------------------------------------
        # tensors
        # -----------------------------------------------------

        X_hist_all.append(d["X_hist"])
        X_hist_mask_all.append(d["X_hist_mask"])

        X_weather_fc_all.append(d["X_weather_fc"])
        X_weather_fc_mask_all.append(d["X_weather_fc_mask"])

        y_all.append(d["y"])
        y_mask_all.append(d["y_mask"])

        t0_all.append(d["t0"])
        target_start_all.append(d["target_start"])

        station_idx_global_all.append(global_station_idx)

        country_idx_all.append(
            np.full(
                n_samples,
                country_to_idx[country],
                dtype=np.int16,
            )
        )

        global_station_offset += len(unique_local)

    # ---------------------------------------------------------
    # Concatenate
    # ---------------------------------------------------------

    X_hist = np.concatenate(X_hist_all, axis=0)
    X_hist_mask = np.concatenate(X_hist_mask_all, axis=0)

    X_weather_fc = np.concatenate(X_weather_fc_all, axis=0)
    X_weather_fc_mask = np.concatenate(
        X_weather_fc_mask_all,
        axis=0,
    )

    y = np.concatenate(y_all, axis=0)
    y_mask = np.concatenate(y_mask_all, axis=0)

    station_idx_global = np.concatenate(
        station_idx_global_all,
        axis=0,
    )

    country_idx = np.concatenate(country_idx_all, axis=0)

    t0 = np.concatenate(t0_all, axis=0)
    target_start = np.concatenate(target_start_all, axis=0)

    stations_out = pd.concat(
        station_tables,
        ignore_index=True,
    )

    sample_index_out = pd.concat(
        sample_index_tables,
        ignore_index=True,
    )

    # ---------------------------------------------------------
    # Sort globally by decision time
    # ---------------------------------------------------------

    order = np.argsort(t0)

    X_hist = X_hist[order]
    X_hist_mask = X_hist_mask[order]

    X_weather_fc = X_weather_fc[order]
    X_weather_fc_mask = X_weather_fc_mask[order]

    y = y[order]
    y_mask = y_mask[order]

    station_idx_global = station_idx_global[order]
    country_idx = country_idx[order]

    t0 = t0[order]
    target_start = target_start[order]

    sample_index_out = (
        sample_index_out.iloc[order]
        .reset_index(drop=True)
    )

    # ---------------------------------------------------------
    # Save
    # ---------------------------------------------------------

    np.savez_compressed(
        processed_out / "samples_all_stations.npz",
        X_hist=X_hist,
        X_hist_mask=X_hist_mask,
        X_weather_fc=X_weather_fc,
        X_weather_fc_mask=X_weather_fc_mask,
        y=y,
        y_mask=y_mask,
        station_idx=station_idx_global,
        station_idx_global=station_idx_global,
        country_idx=country_idx,
        t0=t0,
        target_start=target_start,
    )

    stations_out.to_csv(
        processed_out / "stations.csv",
        index=False,
    )

    sample_index_out.to_csv(
        processed_out / "sample_index.csv",
        index=False,
    )

    # ---------------------------------------------------------
    # Feature metadata
    # ---------------------------------------------------------

    ref_features = loaded[0]["features"]

    metadata = {
        "countries": [x["country"] for x in loaded],
        "country_to_idx": country_to_idx,
        "n_countries": len(loaded),
        "n_stations": int(stations_out["station_idx_global"].nunique()),
        "n_samples": int(len(y)),
        "observed_target_labels": int(y_mask.sum()),
        "source_datasets": {
            x["country"]: str(x["base"])
            for x in loaded
        },
    }

    if ref_features is not None:
        metadata["source_feature_metadata"] = ref_features

    with open(
        processed_out / "multicountry_metadata.json",
        "w",
    ) as f:
        json.dump(metadata, f, indent=2)

    # Keep feature_names.json available so existing model scripts
    # can continue using the usual path.
    if ref_features is not None:
        ref_features = dict(ref_features)

        ref_features["multicountry"] = True
        ref_features["countries"] = metadata["countries"]
        ref_features["n_countries"] = metadata["n_countries"]
        ref_features["n_stations"] = metadata["n_stations"]

        with open(
            processed_out / "feature_names.json",
            "w",
        ) as f:
            json.dump(ref_features, f, indent=2)

    # ---------------------------------------------------------
    # Report
    # ---------------------------------------------------------

    print()
    print("MULTICOUNTRY DATASET")
    print(f"countries          : {len(loaded)}")
    print(f"stations           : {stations_out['station_idx_global'].nunique():,}")
    print(f"samples            : {len(y):,}")
    print(f"target labels      : {int(y_mask.sum()):,}")
    print(f"X_hist             : {X_hist.shape}")
    print(f"X_hist_mask        : {X_hist_mask.shape}")
    print(f"X_weather_fc       : {X_weather_fc.shape}")
    print(f"X_weather_fc_mask  : {X_weather_fc_mask.shape}")
    print(f"y                  : {y.shape}")
    print(f"y_mask             : {y_mask.shape}")

    print()
    print("SAMPLES BY COUNTRY")

    summary = (
        sample_index_out
        .groupby("country")
        .size()
        .sort_values(ascending=False)
    )

    print(summary.to_string())

    print()
    print(f"[info] saved to: {processed_out.resolve()}")


if __name__ == "__main__":
    main()