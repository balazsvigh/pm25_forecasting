#!/usr/bin/env python3
"""
Extend the EXISTING selected PM2.5 stations back to 2022.

Why this wrapper is different from the old version
--------------------------------------------------
The EEA Parquet URL service can return incomplete dataset=2/E1a results when a
very long date interval is requested. Therefore this wrapper does NOT call
collect-aq once for 2022-2026.

Instead it:

  1. reads the exact station IDs from the existing dataset;
  2. runs `collect-aq` in configurable month-sized chunks;
  3. keeps the same --station-id list in every chunk;
  4. merges the resulting clean AQ parquet files;
  5. writes one consolidated aq_manifest.json + stations_selected.csv;
  6. optionally runs collect-weather and build once over the FULL interval.

This fixes the "short history hidden inside a long request" problem for
countries where yearly E1a queries work.

Important
---------
This wrapper cannot manufacture data that the EEA API truly does not return.
For example, if HU dataset=2 PM2.5 is zero even for individual yearly queries,
HU still needs a separate historical-data fallback in the underlying pipeline.
The wrapper will make that visible in the yearly coverage report instead of
silently pretending the extension succeeded.

Default interval:
    2022-01-01 ... 2026-09-01

Default countries:
    HU PL RO SI SK CZ DE AT HR

Recommended first run:
    python extend_pm25_existing_stations.py --stage collect-aq

Low-RAM Germany example:
    python extend_pm25_existing_stations.py \
        --countries DE \
        --stage collect-aq \
        --aq-chunk-months 3 \
        --eea-workers 1

If Germany still runs out of memory, retry with:
    --aq-chunk-months 1

Then inspect:
    datasets_2022_2026/_reports/yearly_pm25_coverage.csv

After AQ is satisfactory:
    python extend_pm25_existing_stations.py --stage collect-weather
    python extend_pm25_existing_stations.py --stage build

Or:
    python extend_pm25_existing_stations.py --stage all
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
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

    tried = "\n".join(
        f"  {p / 'processed' / 'stations_selected.csv'}"
        for p in candidates
    )
    raise FileNotFoundError(
        f"Could not find stations_selected.csv for {country}. Tried:\n{tried}"
    )


def read_selected(dataset_dir: Path) -> pd.DataFrame:
    p = dataset_dir / "processed" / "stations_selected.csv"
    df = pd.read_csv(p)

    if "station_id" not in df.columns:
        raise RuntimeError(f"{p} has no station_id column")

    df = df.dropna(subset=["station_id"]).copy()
    df["station_id"] = df["station_id"].astype(str)
    df = df.drop_duplicates("station_id", keep="first").reset_index(drop=True)

    if df.empty:
        raise RuntimeError(f"No station IDs found in {p}")

    # Keep/recreate a stable station_idx because the downstream pipeline uses it.
    if "station_idx" not in df.columns:
        df["station_idx"] = np.arange(len(df), dtype=int)

    return df


def station_args(station_ids: list[str]) -> list[str]:
    out = []
    for sid in station_ids:
        out += ["--station-id", sid]
    return out


def common_pipeline_args(args, country: str, dataset_dir: Path,
                         start: str, end: str) -> list[str]:
    cmd = [
        sys.executable,
        str(args.pipeline),
        "--country", country,
        "--start", start,
        "--end", end,
        "--cache-dir", str(args.cache_dir),
        "--dataset-dir", str(dataset_dir),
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

    return cmd


def run_cmd(cmd: list[str], dry_run: bool = False):
    if dry_run:
        print(" ".join(str(x) for x in cmd))
        return

    rc = subprocess.run(cmd).returncode
    if rc != 0:
        raise RuntimeError(f"command exited with status {rc}: {' '.join(cmd)}")


def time_chunks(start: str, end: str, chunk_months: int = 12):
    """
    Return non-overlapping prediction-date chunks.

    Examples:
      chunk_months=12:
        2022-01-01..2022-12-31
        2023-01-01..2023-12-31
        ...

      chunk_months=3:
        2022-01-01..2022-03-31
        2022-04-01..2022-06-30
        ...

      chunk_months=1:
        calendar-month chunks

    The underlying AQ pipeline adds its own history/horizon padding around each
    chunk, and merge_clean_aq() deduplicates those padded overlaps afterward.
    """
    if int(chunk_months) < 1:
        raise ValueError("--aq-chunk-months must be >= 1")

    s = pd.Timestamp(start)
    e = pd.Timestamp(end)

    if e < s:
        raise ValueError("--end must be >= --start")

    chunks = []
    cur = s
    months = int(chunk_months)

    while cur <= e:
        # End on the day before the same day `months` later.  Starting from
        # calendar boundaries (the normal case here) gives clean month/quarter/
        # year chunks.
        next_start = cur + pd.DateOffset(months=months)
        chunk_end = min(next_start - pd.Timedelta(days=1), e)

        chunks.append(
            (cur.date().isoformat(), chunk_end.date().isoformat())
        )
        cur = chunk_end + pd.Timedelta(days=1)

    return chunks


def find_chunk_clean_file(chunk_dataset: Path) -> Path:
    manifest_path = chunk_dataset / "processed" / "aq_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"{manifest_path} not found after collect-aq"
        )

    manifest = json.loads(manifest_path.read_text())
    p = Path(manifest["aq_clean_file"])

    if not p.exists():
        raise FileNotFoundError(
            f"AQ manifest points to missing parquet: {p}"
        )

    return p


def first_non_null(series: pd.Series):
    x = series.dropna()
    return x.iloc[0] if len(x) else np.nan


def merge_clean_aq(
    country: str,
    chunk_files: list[Path],
    station_ids: list[str],
    cache_dir: Path,
    start: str,
    end: str,
    history_hours: int,
    horizon_hours: int,
) -> Path:
    """
    Merge yearly clean-AQ outputs.

    Yearly AQ runs have intentional padding around their boundaries because the
    underlying pipeline asks for history+horizon context. Thus a few timestamps
    can occur in two neighboring chunk files.

    We combine duplicates station_id+timestamp column-wise using first non-null.
    """
    frames = []

    for p in chunk_files:
        log(f"{country}: loading AQ chunk {p}")
        df = pd.read_parquet(p)

        if "station_id" not in df.columns or "timestamp" not in df.columns:
            raise RuntimeError(
                f"{p} must contain station_id and timestamp; "
                f"columns={list(df.columns)}"
            )

        df = df[df["station_id"].astype(str).isin(station_ids)].copy()
        df["station_id"] = df["station_id"].astype(str)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        frames.append(df)

    if not frames:
        raise RuntimeError(f"{country}: no AQ chunk data to merge")

    merged = pd.concat(frames, ignore_index=True)
    del frames

    merged = merged.sort_values(
        ["station_id", "timestamp"]
    ).reset_index(drop=True)

    # Most overlap rows should be byte-for-byte equivalent. groupby.first()
    # is useful here because for each column it chooses the first non-null value,
    # so one chunk cannot erase a covariate available in its neighbor.
    value_cols = [
        c for c in merged.columns
        if c not in {"station_id", "timestamp"}
    ]

    if merged.duplicated(["station_id", "timestamp"]).any():
        before = len(merged)
        merged = (
            merged
            .groupby(
                ["station_id", "timestamp"],
                as_index=False,
                sort=False,
            )[value_cols]
            .first()
        )
        log(
            f"{country}: merged duplicate boundary rows: "
            f"{before:,} -> {len(merged):,}"
        )

    data_start = (
        pd.Timestamp(start, tz="UTC")
        - pd.Timedelta(hours=history_hours + 2)
    )
    data_end = (
        pd.Timestamp(end, tz="UTC")
        + pd.Timedelta(hours=23 + horizon_hours + 2)
    )

    merged = merged[
        (merged["timestamp"] >= data_start)
        & (merged["timestamp"] <= data_end)
    ].copy()

    clean_dir = cache_dir / "clean"
    clean_dir.mkdir(parents=True, exist_ok=True)

    out = clean_dir / (
        f"aq_{country}_{data_start.date()}_{data_end.date()}_"
        f"{len(station_ids)}stations_merged_yearly.parquet"
    )

    merged.to_parquet(out, index=False)
    log(f"{country}: consolidated clean AQ: {out}")
    return out


def make_yearly_coverage(
    country: str,
    clean_file: Path,
    station_ids: list[str],
    start: str,
    end: str,
) -> pd.DataFrame:
    df = pd.read_parquet(
        clean_file,
        columns=["station_id", "timestamp", "pm2_5"],
    )
    df["station_id"] = df["station_id"].astype(str)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    start_ts = pd.Timestamp(start, tz="UTC")
    end_ts = pd.Timestamp(end, tz="UTC") + pd.Timedelta(hours=23)

    df = df[
        (df["timestamp"] >= start_ts)
        & (df["timestamp"] <= end_ts)
    ].copy()

    rows = []

    for year in range(start_ts.year, end_ts.year + 1):
        ys = max(start_ts, pd.Timestamp(f"{year}-01-01", tz="UTC"))
        ye = min(
            end_ts,
            pd.Timestamp(f"{year}-12-31 23:00:00", tz="UTC"),
        )
        expected = int((ye - ys).total_seconds() // 3600) + 1

        dy = df[
            (df["timestamp"] >= ys)
            & (df["timestamp"] <= ye)
        ]

        for sid in station_ids:
            x = dy[dy["station_id"] == sid]
            n = int(pd.to_numeric(
                x["pm2_5"], errors="coerce"
            ).notna().sum())

            rows.append({
                "country": country,
                "station_id": sid,
                "year": year,
                "pm25_hours": n,
                "expected_hours": expected,
                "coverage_pct": 100.0 * n / max(1, expected),
            })

    return pd.DataFrame(rows)


def write_consolidated_aq_metadata(
    out_dir: Path,
    source_selected: pd.DataFrame,
    clean_file: Path,
    country: str,
    start: str,
    end: str,
    history_hours: int,
    horizon_hours: int,
    chunk_files: list[Path],
):
    processed = out_dir / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    # The downstream weather/build stages only require this file to define the
    # exact station set + coordinates/index. Keep the original selected rows so
    # we do not accidentally change the station population during extension.
    source_selected.to_csv(
        processed / "stations_selected.csv",
        index=False,
    )

    data_start = (
        pd.Timestamp(start, tz="UTC")
        - pd.Timedelta(hours=history_hours + 2)
    )
    data_end = (
        pd.Timestamp(end, tz="UTC")
        + pd.Timedelta(hours=23 + horizon_hours + 2)
    )

    manifest = {
        "aq_clean_file": str(clean_file.resolve()),
        "start": start,
        "end": end,
        "data_start": data_start.isoformat(),
        "data_end": data_end.isoformat(),
        "country": country,
        "construction": (
            "Merged from calendar-year collect-aq runs to avoid incomplete "
            "EEA E1a URL responses on long multi-year requests."
        ),
        "chunk_clean_files": [str(p.resolve()) for p in chunk_files],
        "station_count": int(len(source_selected)),
    }

    (processed / "aq_manifest.json").write_text(
        json.dumps(manifest, indent=2)
    )


def collect_aq_chunked_for_country(
    args,
    country: str,
    source_selected: pd.DataFrame,
    out_dir: Path,
):
    station_ids = source_selected["station_id"].astype(str).tolist()
    chunks = time_chunks(args.start, args.end, args.aq_chunk_months)

    chunk_root = (
        args.out_root
        / "_aq_chunks"
        / country
    )
    chunk_root.mkdir(parents=True, exist_ok=True)

    chunk_files = []

    for chunk_start, chunk_end in chunks:
        chunk_name = f"{chunk_start}_{chunk_end}"
        chunk_dataset = chunk_root / chunk_name

        print()
        log(
            f"{country}: collect-aq chunk "
            f"{chunk_start} .. {chunk_end} "
            f"(chunk_months={args.aq_chunk_months})"
        )

        cmd = [
            sys.executable,
            str(args.pipeline),
            "collect-aq",
            *common_pipeline_args(
                args,
                country,
                chunk_dataset,
                chunk_start,
                chunk_end,
            )[2:],  # remove duplicated python + pipeline path
            *station_args(station_ids),
        ]

        if args.dry_run:
            print(" ".join(str(x) for x in cmd))
            continue

        run_cmd(cmd)

        clean = find_chunk_clean_file(chunk_dataset)
        chunk_files.append(clean)

    if args.dry_run:
        return None, None

    clean_file = merge_clean_aq(
        country=country,
        chunk_files=chunk_files,
        station_ids=station_ids,
        cache_dir=args.cache_dir,
        start=args.start,
        end=args.end,
        history_hours=args.history_hours,
        horizon_hours=args.horizon_hours,
    )

    write_consolidated_aq_metadata(
        out_dir=out_dir,
        source_selected=source_selected,
        clean_file=clean_file,
        country=country,
        start=args.start,
        end=args.end,
        history_hours=args.history_hours,
        horizon_hours=args.horizon_hours,
        chunk_files=chunk_files,
    )

    coverage = make_yearly_coverage(
        country=country,
        clean_file=clean_file,
        station_ids=station_ids,
        start=args.start,
        end=args.end,
    )

    return clean_file, coverage


def run_full_stage(
    args,
    stage: str,
    country: str,
    station_ids: list[str],
    out_dir: Path,
):
    cmd = [
        sys.executable,
        str(args.pipeline),
        stage,
        *common_pipeline_args(
            args,
            country,
            out_dir,
            args.start,
            args.end,
        )[2:],
        *station_args(station_ids),
    ]

    run_cmd(cmd, dry_run=args.dry_run)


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
        help="Root containing current <CC>_previous_runs datasets.",
    )
    ap.add_argument(
        "--out-root",
        type=Path,
        default=Path("datasets_2022_2026"),
        help="Root for extended per-country datasets.",
    )
    ap.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("cache"),
        help="Reuse existing EEA/weather caches.",
    )

    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2026-09-01")

    ap.add_argument(
        "--aq-chunk-months",
        type=int,
        default=12,
        help=(
            "Size of collect-aq time chunks in calendar months. "
            "Default: 12 (yearly). Use 3 for Germany on low-RAM systems; "
            "use 1 if quarterly chunks still run out of memory."
        ),
    )

    ap.add_argument(
        "--stage",
        choices=["collect-aq", "collect-weather", "build", "all"],
        default="collect-aq",
        help=(
            "collect-aq uses configurable month-sized chunks and consolidates them. "
            "collect-weather/build operate on the consolidated full interval. "
            "all performs all three."
        ),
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
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
    )
    ap.add_argument(
        "--delete-aq-chunk-datasets",
        action="store_true",
        help=(
            "After successful consolidation, remove temporary "
            "<out-root>/_aq_chunks/<country>. Cached EEA parquet files are NOT "
            "removed."
        ),
    )

    args = ap.parse_args()

    if args.aq_chunk_months < 1:
        ap.error("--aq-chunk-months must be >= 1")

    if not args.pipeline.exists():
        raise FileNotFoundError(args.pipeline)

    args.out_root.mkdir(parents=True, exist_ok=True)
    report_dir = args.out_root / "_reports"
    report_dir.mkdir(parents=True, exist_ok=True)

    all_coverage = []
    summary = []

    for country_raw in args.countries:
        country = country_raw.upper()

        print()
        print("=" * 96)
        print(
            f"{country}: SAME STATIONS, "
            f"{args.start} .. {args.end}, stage={args.stage}, "
            f"aq_chunk_months={args.aq_chunk_months}"
        )
        print("=" * 96)

        try:
            src = resolve_source_dataset(args.source_root, country)
            source_selected = read_selected(src)
            station_ids = source_selected["station_id"].astype(str).tolist()

            out_dir = args.out_root / f"{country}_previous_runs"
            (out_dir / "processed").mkdir(parents=True, exist_ok=True)

            log(f"source dataset : {src}")
            log(f"output dataset : {out_dir}")
            log(f"stations reused: {len(station_ids)}")
            print("       " + " ".join(station_ids))

            if args.stage in {"collect-aq", "all"}:
                clean_file, coverage = collect_aq_chunked_for_country(
                    args,
                    country,
                    source_selected,
                    out_dir,
                )

                if coverage is not None:
                    all_coverage.append(coverage)

                    cov_out = (
                        report_dir
                        / f"{country}_yearly_pm25_coverage.csv"
                    )
                    coverage.to_csv(cov_out, index=False)

                    country_summary = (
                        coverage
                        .groupby("year", as_index=False)
                        .agg(
                            stations=("station_id", "nunique"),
                            median_coverage_pct=("coverage_pct", "median"),
                            min_coverage_pct=("coverage_pct", "min"),
                            max_coverage_pct=("coverage_pct", "max"),
                        )
                    )

                    print()
                    print(f"{country} YEARLY PM2.5 COVERAGE")
                    print(country_summary.to_string(index=False))

                if (
                    args.delete_aq_chunk_datasets
                    and not args.dry_run
                ):
                    chunk_country = (
                        args.out_root / "_aq_chunks" / country
                    )
                    if chunk_country.exists():
                        shutil.rmtree(chunk_country)
                        log(
                            f"removed temporary chunk datasets: "
                            f"{chunk_country}"
                        )

            # For weather/build-only runs, the consolidated AQ output must
            # already exist from a previous collect-aq run.
            if args.stage in {"collect-weather", "build"}:
                required = out_dir / "processed" / "stations_selected.csv"
                if not required.exists():
                    raise RuntimeError(
                        f"{required} does not exist. Run --stage collect-aq "
                        "for this country first."
                    )

            if args.stage in {"collect-weather", "all"}:
                run_full_stage(
                    args,
                    "collect-weather",
                    country,
                    station_ids,
                    out_dir,
                )

            if args.stage in {"build", "all"}:
                run_full_stage(
                    args,
                    "build",
                    country,
                    station_ids,
                    out_dir,
                )

            summary.append(
                (country, len(station_ids), "OK")
            )

        except Exception as exc:
            warn(f"{country} failed: {exc}")
            summary.append(
                (country, None, f"FAILED: {exc}")
            )

            if not args.continue_on_error:
                raise

    if all_coverage:
        coverage_all = pd.concat(
            all_coverage,
            ignore_index=True,
        )
        p = report_dir / "yearly_pm25_coverage.csv"
        coverage_all.to_csv(p, index=False)
        log(f"combined yearly coverage report: {p}")

    print()
    print("=" * 96)
    print("SUMMARY")
    print("=" * 96)
    for row in summary:
        print(row)


if __name__ == "__main__":
    main()
