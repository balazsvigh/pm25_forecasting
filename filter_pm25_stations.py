#!/usr/bin/env python3
"""
Filter selected PM2.5 stations out of an existing dataset.

By default this script excludes the stations previously identified as having
a single exact PM2.5 value occur in >3% of valid observations.

It works with BOTH:
  - the original pooled dataset
  - the context-augmented dataset

Every NPZ array whose first dimension equals N samples is filtered consistently.
Metadata files are copied, and sample_index.csv / stations.csv are filtered when
possible.

Examples
--------
Filter the context dataset:

python filter_pm25_stations.py \
    --dataset-dir datasets/europe_previous_runs_context \
    --out-dir datasets/europe_previous_runs_context_filtered

Filter the original dataset:

python filter_pm25_stations.py \
    --dataset-dir datasets/europe_previous_runs \
    --out-dir datasets/europe_previous_runs_filtered

Use your own station list:

python filter_pm25_stations.py \
    --dataset-dir datasets/europe_previous_runs_context \
    --out-dir datasets/europe_previous_runs_context_filtered \
    --exclude-file my_stations.txt

The exclusion file may contain one station_id per line, optionally with country:
    DESN091
    PL0150A
    DE,DEBW076
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd


# Stations from the >3% exact-mode-frequency list discussed earlier.
DEFAULT_EXCLUDE = {
    "DESN091",
    "PL0150A",
    "CZ0JZNZ",
    "CZ0BHOD",
    "CZ0JJIZ",
    "AT31413",
    "AT30301",
    "AT32301",
    "CZ0TKAO",
    "CZ0ALIB",
    "DEBW076",
    "CZ0ALEG",
    "DEBW004",
    "DEBW059",
    "DEBW033",
    "DEBW112",
    "DEBW010",
    "DEBW029",
    "DEBW084",
    "DEBW122",
    "PL0841A",
    "DEBW056",
    "DEBW023",
    "DEBW005",
    "DEBW024",
    "DEBW098",
    "DEBW080",
    "DEBW147",
    "DEBW015",
    "DEBW081",
    "DEBW019",
    "DEBW073",
    "DEBW136",
}


def read_exclude_file(path: Path):
    station_ids = set()
    country_station_pairs = set()

    for raw in path.read_text().splitlines():
        line = raw.strip()

        if not line or line.startswith("#"):
            continue

        # Accept comma-separated country,station_id.
        if "," in line:
            parts = [x.strip() for x in line.split(",") if x.strip()]
            if len(parts) >= 2:
                country_station_pairs.add((parts[0], parts[1]))
                station_ids.add(parts[1])
                continue

        # Accept whitespace-separated country station_id.
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) <= 3:
            country_station_pairs.add((parts[0], parts[1]))
            station_ids.add(parts[1])
        else:
            station_ids.add(parts[-1])

    return station_ids, country_station_pairs


def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--dataset-dir",
        required=True,
        help="Input dataset directory",
    )
    ap.add_argument(
        "--out-dir",
        required=True,
        help="Filtered output dataset directory",
    )
    ap.add_argument(
        "--exclude-file",
        default=None,
        help=(
            "Optional custom exclusion list. If omitted, the built-in >3%% "
            "station list is used."
        ),
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be removed without writing output.",
    )

    args = ap.parse_args()

    src = Path(args.dataset_dir)
    src_p = src / "processed"

    out = Path(args.out_dir)
    out_p = out / "processed"

    npz_path = src_p / "samples_all_stations.npz"
    idx_path = src_p / "sample_index.csv"

    if not npz_path.exists():
        raise FileNotFoundError(npz_path)
    if not idx_path.exists():
        raise FileNotFoundError(idx_path)

    idx = pd.read_csv(idx_path)
    z = np.load(npz_path, allow_pickle=False)

    n = len(idx)

    if "y" not in z.files:
        raise RuntimeError("NPZ has no y array")

    if z["y"].shape[0] != n:
        raise RuntimeError(
            f"sample_index.csv has {n:,} rows but NPZ has "
            f"{z['y'].shape[0]:,} samples"
        )

    if "station_id" not in idx.columns:
        raise RuntimeError(
            "sample_index.csv must contain station_id to filter by station."
        )

    if args.exclude_file:
        exclude_ids, exclude_pairs = read_exclude_file(
            Path(args.exclude_file)
        )
        source_desc = str(args.exclude_file)
    else:
        exclude_ids = set(DEFAULT_EXCLUDE)
        exclude_pairs = set()
        source_desc = "built-in >3% exact-mode station list"

    # Station IDs are already globally distinctive in this pooled dataset.
    # If country is available and explicit country/station pairs were supplied,
    # those pairs are also honored.
    remove = idx["station_id"].astype(str).isin(exclude_ids).to_numpy()

    if exclude_pairs and "country" in idx.columns:
        pair_remove = np.array(
            [
                (str(c), str(s)) in exclude_pairs
                for c, s in zip(idx["country"], idx["station_id"])
            ],
            dtype=bool,
        )
        remove |= pair_remove

    keep = ~remove

    removed_samples = int(remove.sum())
    kept_samples = int(keep.sum())

    removed_station_rows = (
        idx.loc[remove, ["country", "station_id"]]
        if "country" in idx.columns
        else idx.loc[remove, ["station_id"]]
    ).drop_duplicates()

    kept_station_rows = (
        idx.loc[keep, ["country", "station_id"]]
        if "country" in idx.columns
        else idx.loc[keep, ["station_id"]]
    ).drop_duplicates()

    print()
    print("=" * 80)
    print("PM2.5 STATION FILTER")
    print("=" * 80)
    print(f"input dataset       : {src}")
    print(f"exclusion source    : {source_desc}")
    print(f"input samples       : {n:,}")
    print(f"removed samples     : {removed_samples:,}")
    print(f"kept samples        : {kept_samples:,}")
    print(
        f"removed sample pct  : "
        f"{100.0 * removed_samples / max(1, n):.2f}%"
    )
    print(f"input stations      : {idx['station_id'].nunique():,}")
    print(f"removed stations    : {removed_station_rows['station_id'].nunique():,}")
    print(f"remaining stations  : {kept_station_rows['station_id'].nunique():,}")

    print()
    print("Stations actually present and removed:")
    if len(removed_station_rows):
        print(removed_station_rows.to_string(index=False))
    else:
        print("  none")

    not_present = sorted(
        exclude_ids - set(idx["station_id"].astype(str).unique())
    )

    if not_present:
        print()
        print("Requested exclusions not present in this dataset:")
        for sid in not_present:
            print(f"  {sid}")

    if args.dry_run:
        print()
        print("[info] dry run only; no files written")
        return

    out_p.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Filter NPZ arrays.
    #
    # Any array whose first dimension equals N is sample-aligned and gets
    # filtered. Other arrays are preserved unchanged.
    # ------------------------------------------------------------------

    out_arrays = {}

    for key in z.files:
        arr = z[key]

        if arr.ndim >= 1 and arr.shape[0] == n:
            out_arrays[key] = arr[keep]
            print(
                f"[info] filtered {key}: "
                f"{arr.shape} -> {out_arrays[key].shape}"
            )
        else:
            out_arrays[key] = arr
            print(
                f"[info] preserved {key}: {arr.shape}"
            )

    np.savez_compressed(
        out_p / "samples_all_stations.npz",
        **out_arrays,
    )

    # Filter sample index.
    idx_out = idx.loc[keep].reset_index(drop=True)
    idx_out.to_csv(out_p / "sample_index.csv", index=False)

    # Filter station metadata files if present.
    for stations_name in [
        "stations.csv",
        "stations_selected.csv",
    ]:
        p = src_p / stations_name

        if not p.exists():
            continue

        st = pd.read_csv(p)

        if "station_id" in st.columns:
            st = st[
                ~st["station_id"].astype(str).isin(exclude_ids)
            ].reset_index(drop=True)

        st.to_csv(out_p / stations_name, index=False)

    # Copy metadata files that do not need row filtering.
    for name in [
        "feature_names.json",
        "context_feature_names.json",
        "context_metadata.json",
        "multicountry_metadata.json",
    ]:
        p = src_p / name
        if p.exists():
            shutil.copy2(p, out_p / name)

    # Write exact exclusion record for reproducibility.
    removed_station_rows.to_csv(
        out_p / "excluded_stations.csv",
        index=False,
    )

    filter_meta = {
        "source_dataset": str(src.resolve()),
        "exclusion_source": source_desc,
        "requested_exclude_station_ids": sorted(exclude_ids),
        "input_samples": n,
        "removed_samples": removed_samples,
        "kept_samples": kept_samples,
        "input_station_count": int(idx["station_id"].nunique()),
        "removed_station_count": int(
            removed_station_rows["station_id"].nunique()
        ),
        "remaining_station_count": int(
            kept_station_rows["station_id"].nunique()
        ),
    }

    (out_p / "station_filter_metadata.json").write_text(
        json.dumps(filter_meta, indent=2)
    )

    print()
    print(f"[info] saved filtered dataset to: {out_p.resolve()}")


if __name__ == "__main__":
    main()
