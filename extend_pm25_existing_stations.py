#!/usr/bin/env python3
"""
Extend the existing country PM2.5 datasets back to 2022 while keeping the SAME
station IDs that were selected in the current 2025-2026 datasets.

This is an orchestration wrapper around pm25_previous_runs_pipeline_qc_v4.py.
It does not select a new top-N station set. For each country it reads:

    <source dataset>/processed/stations_selected.csv

and passes every station explicitly via repeated --station-id arguments.

By default it rebuilds an extended dataset for:

    2022-01-01 ... 2026-09-01

This is safer than trying to append prebuilt tensors, because the pipeline needs
the extra history/forecast hours around boundaries and should rebuild daily
samples consistently.

Example
-------
python extend_pm25_existing_stations.py \
    --pipeline pm25_previous_runs_pipeline_qc_v4.py \
    --countries HU PL RO SI SK CZ DE AT HR

Default source dataset names:
    datasets/HU_previous_runs
    datasets/PL_previous_runs
    ...
If a source is not found, lowercase country naming is also tried.

Default output:
    datasets_2022_2026/HU_previous_runs
    datasets_2022_2026/PL_previous_runs
    ...

Useful safer first step:
    --stage collect-aq

Then inspect historical coverage before downloading weather:
    --stage collect-weather
    --stage build

You can also run everything:
    --stage all
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd


DEFAULT_COUNTRIES = ["HU", "PL", "RO", "SI", "SK", "CZ", "DE", "AT", "HR"]


def log(msg: str):
    print(f"[info] {msg}", flush=True)


def warn(msg: str):
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def resolve_source_dataset(root: Path, country: str) -> Path:
    candidates = [
        root / f"{country}_previous_runs",
        root / f"{country.lower()}_previous_runs",
    ]

    for p in candidates:
        if (p / "processed" / "stations_selected.csv").exists():
            return p

    raise FileNotFoundError(
        f"Could not find stations_selected.csv for {country}. Tried:\n"
        + "\n".join(f"  {p / 'processed' / 'stations_selected.csv'}"
                    for p in candidates)
    )


def read_station_ids(dataset_dir: Path) -> list[str]:
    p = dataset_dir / "processed" / "stations_selected.csv"
    df = pd.read_csv(p)

    if "station_id" not in df.columns:
        raise RuntimeError(f"{p} has no station_id column")

    ids = (
        df["station_id"]
        .dropna()
        .astype(str)
        .drop_duplicates()
        .tolist()
    )

    if not ids:
        raise RuntimeError(f"No station IDs found in {p}")

    return ids


def build_command(args, country: str, station_ids: list[str], out_dir: Path):
    cmd = [
        sys.executable,
        str(args.pipeline),
        args.stage,
        "--country", country,
        "--start", args.start,
        "--end", args.end,
        "--cache-dir", str(args.cache_dir),
        "--dataset-dir", str(out_dir),
        "--eea-workers", str(args.eea_workers),
        "--era5-batch-size", str(args.era5_batch_size),
        "--era5-batch-pause", str(args.era5_batch_pause),
        "--previous-day", str(args.previous_day),
        "--previous-runs-chunk-days", str(args.previous_runs_chunk_days),
        "--short-gap-interp-hours", str(args.short_gap_interp_hours),
        "--history-hours", str(args.history_hours),
        "--horizon-hours", str(args.horizon_hours),
        "--decision-hour", str(args.decision_hour),
    ]

    if args.forecast_model:
        cmd += ["--forecast-model", args.forecast_model]

    for sid in station_ids:
        cmd += ["--station-id", sid]

    return cmd


def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--pipeline",
        type=Path,
        default=Path("pm25_previous_runs_pipeline_qc_v4.py"),
        help="Path to the existing collection/build pipeline.",
    )
    ap.add_argument(
        "--countries",
        nargs="+",
        default=DEFAULT_COUNTRIES,
    )
    ap.add_argument(
        "--source-root",
        type=Path,
        default=Path("datasets"),
        help="Root containing the current <CC>_previous_runs datasets.",
    )
    ap.add_argument(
        "--out-root",
        type=Path,
        default=Path("datasets_2022_2026"),
        help="Root for the extended per-country datasets.",
    )
    ap.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("cache"),
        help="Reuse the existing cache so already-downloaded files are reused.",
    )

    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2026-09-01")

    ap.add_argument(
        "--stage",
        choices=["collect-aq", "collect-weather", "build", "all"],
        default="all",
    )

    ap.add_argument("--eea-workers", type=int, default=4)
    ap.add_argument("--era5-batch-size", type=int, default=5)
    ap.add_argument("--era5-batch-pause", type=float, default=10.0)

    ap.add_argument("--previous-day", type=int, default=1)
    ap.add_argument("--previous-runs-chunk-days", type=int, default=120)
    ap.add_argument("--forecast-model", default="best_match")

    ap.add_argument("--short-gap-interp-hours", type=int, default=2)
    ap.add_argument("--history-hours", type=int, default=48)
    ap.add_argument("--horizon-hours", type=int, default=24)
    ap.add_argument("--decision-hour", type=int, default=8)

    ap.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue to the next country if one country fails.",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Print commands without running them.",
    )

    args = ap.parse_args()

    if not args.pipeline.exists():
        raise FileNotFoundError(args.pipeline)

    args.out_root.mkdir(parents=True, exist_ok=True)

    summary = []

    for country_raw in args.countries:
        country = country_raw.upper()

        print()
        print("=" * 88)
        print(f"{country}: EXTENDING SAME STATIONS TO {args.start} ... {args.end}")
        print("=" * 88)

        try:
            src = resolve_source_dataset(args.source_root, country)
            station_ids = read_station_ids(src)

            out_dir = args.out_root / f"{country}_previous_runs"

            log(f"source dataset : {src}")
            log(f"output dataset : {out_dir}")
            log(f"stations reused: {len(station_ids)}")
            print("       " + " ".join(station_ids))

            cmd = build_command(
                args,
                country=country,
                station_ids=station_ids,
                out_dir=out_dir,
            )

            if args.dry_run:
                print()
                print(" ".join(str(x) for x in cmd))
                summary.append((country, len(station_ids), "DRY-RUN"))
                continue

            rc = subprocess.run(cmd).returncode

            if rc != 0:
                raise RuntimeError(
                    f"{country} pipeline exited with status {rc}"
                )

            # Verify what collect-aq actually retained if that stage ran.
            selected_path = out_dir / "processed" / "stations_selected.csv"
            retained = None

            if selected_path.exists():
                selected = pd.read_csv(selected_path)
                if "station_id" in selected.columns:
                    retained_ids = set(
                        selected["station_id"].dropna().astype(str)
                    )
                    retained = len(retained_ids)

                    missing = [
                        sid for sid in station_ids
                        if sid not in retained_ids
                    ]

                    if missing:
                        warn(
                            f"{country}: {len(missing)} requested existing "
                            f"stations were not retained:\n  "
                            + " ".join(missing)
                        )

            summary.append(
                (country, len(station_ids), retained, "OK")
            )

        except Exception as exc:
            warn(f"{country} failed: {exc}")
            summary.append((country, None, None, f"FAILED: {exc}"))

            if not args.continue_on_error:
                raise

    print()
    print("=" * 88)
    print("SUMMARY")
    print("=" * 88)

    for row in summary:
        print(row)


if __name__ == "__main__":
    main()
