#!/usr/bin/env python3
"""
GFS-based PM2.5 forecasting dataset builder
===========================================

This script replaces the Open-Meteo ECMWF Single Runs stage with archived
NOAA GFS 0.25-degree forecast runs.

Forecasting setup
-----------------
For every GFS model cycle (by default 00, 06, 12, 18 UTC):

    previous 48 h AQ + weather history
  + GFS forecast f001 ... f024
    ---------------------------------
  -> measured PM2.5 for the same next 24 hours

So each station can contribute up to 4 supervised samples per day.

This script assumes the existing PM2.5 pipeline has already produced:

    <dataset-dir>/processed/stations_selected.csv
    <dataset-dir>/processed/aq_manifest.json
    <dataset-dir>/processed/era5_manifest.json

Typical workflow
----------------
1) Keep the existing EEA + ERA5 collection:

    python pm25_pipeline.py collect-aq ...
    python pm25_pipeline.py collect-weather ...

   You may stop collect-weather once ERA5 is done; GFS replaces ECMWF here.

2) Collect GFS forecasts:

    python gfs_pm25_pipeline.py collect-gfs \
        --start 2025-01-03 \
        --end 2026-09-01 \
        --cache-dir cache \
        --dataset-dir datasets/hu_full \
        --workers 12

3) Build ML samples:

    python gfs_pm25_pipeline.py build \
        --start 2025-01-03 \
        --end 2026-09-01 \
        --cache-dir cache \
        --dataset-dir datasets/hu_full

4) Or run both stages:

    python gfs_pm25_pipeline.py all ...

Data source
-----------
Herbie locates archived GFS 0.25° GRIB2 files from public NODD sources such as
AWS and downloads only the GRIB messages matching the requested variables.

Required GFS fields:
  - TMP at 2 m
  - RH at 2 m
  - PRMSL at mean sea level
  - UGRD at 10 m
  - VGRD at 10 m
  - APCP at surface

Notes
-----
- Forecast hours f001..f024 are used.
- Four cycles/day are used by default: 00, 06, 12, 18 UTC.
- The model initialization time itself is treated as the forecast origin.
  This is appropriate for this course benchmark; it does not attempt to model
  real operational publication latency.
- GRIB subsets and extracted run tables are cached.
- Wind is kept as u/v components directly from GFS.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from tqdm import tqdm


HIST_FEATURES = [
    "pm2_5",
    "pm10",
    "no2",
    "o3",
    "temperature_2m",
    "relative_humidity_2m",
    "pressure_msl",
    "precipitation",
    "wind_u_10m",
    "wind_v_10m",
]

FC_FEATURES = [
    "temperature_2m_fc",
    "relative_humidity_2m_fc",
    "pressure_msl_fc",
    "precipitation_fc",
    "wind_u_10m_fc",
    "wind_v_10m_fc",
]

# One subset download per forecast hour, containing all required messages.
# The patterns are intentionally broad enough to tolerate minor inventory
# wording differences between GFS versions.
GFS_SEARCH_BASE = (
    r":(?:"
    r"TMP:2 m|"
    r"RH:2 m|"
    r"UGRD:10 m|"
    r"VGRD:10 m|"
    r"PRMSL:mean sea level|"
    r"APCP:surface"
    r")"
)


def log(msg: str) -> None:
    print(f"[info] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def safe_station_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s))


def load_selected(dataset_dir: Path) -> pd.DataFrame:
    p = dataset_dir / "processed" / "stations_selected.csv"
    if not p.exists():
        raise RuntimeError(f"{p} not found. Run the AQ collection first.")
    x = pd.read_csv(p)
    required = {"station_id", "lat", "lon", "station_idx"}
    missing = required - set(x.columns)
    if missing:
        raise RuntimeError(f"{p} is missing columns: {sorted(missing)}")
    x["station_id"] = x["station_id"].astype(str)
    return x


# =============================================================================
# GRIB helpers
# =============================================================================

def _import_weather_libs():
    try:
        from herbie import Herbie
    except ImportError as exc:
        raise RuntimeError(
            "Missing Herbie. Install requirements_gfs_pm25.txt first."
        ) from exc

    try:
        import cfgrib
    except ImportError as exc:
        raise RuntimeError(
            "Missing cfgrib/eccodes. Install requirements_gfs_pm25.txt first."
        ) from exc

    return Herbie, cfgrib


def _normalize_short_name(da) -> str:
    vals = [
        str(getattr(da, "name", "") or ""),
        str(da.attrs.get("GRIB_shortName", "") or ""),
        str(da.attrs.get("short_name", "") or ""),
    ]
    return " ".join(vals).lower()


def _type_of_level(da) -> str:
    return str(da.attrs.get("GRIB_typeOfLevel", "") or "").lower()


def _level(da):
    x = da.attrs.get("GRIB_level", da.attrs.get("level", None))
    try:
        return float(x)
    except Exception:
        return None


def _step_range(da) -> str:
    return str(da.attrs.get("GRIB_stepRange", "") or "")


def _parse_step_range(s: str):
    """
    Return (start, end) forecast hours where possible.
    Examples: '1', '0-1', '17-18'.
    """
    s = str(s).strip()
    m = re.fullmatch(r"(\d+)-(\d+)", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.fullmatch(r"(\d+)", s)
    if m:
        v = int(m.group(1))
        return v, v
    return None


def _iter_dataarrays(datasets):
    for ds in datasets:
        for name in ds.data_vars:
            yield ds[name]


def _score_field(da, kind: str, fhr: int) -> float:
    short = _normalize_short_name(da)
    levtype = _type_of_level(da)
    level = _level(da)

    if kind == "t2m":
        ok = any(k in short for k in ["t2m", "2t", "tmp"])
        if not ok:
            return -1e9
        score = 10
        if "heightaboveground" in levtype and level == 2:
            score += 20
        if "2 m" in str(da.attrs).lower():
            score += 5
        return score

    if kind == "rh2m":
        ok = any(k in short for k in ["r2", "rh"])
        if not ok:
            return -1e9
        score = 10
        if "heightaboveground" in levtype and level == 2:
            score += 20
        return score

    if kind == "u10":
        ok = any(k in short for k in ["u10", "10u", "ugrd"])
        if not ok:
            return -1e9
        score = 10
        if "heightaboveground" in levtype and level == 10:
            score += 20
        return score

    if kind == "v10":
        ok = any(k in short for k in ["v10", "10v", "vgrd"])
        if not ok:
            return -1e9
        score = 10
        if "heightaboveground" in levtype and level == 10:
            score += 20
        return score

    if kind == "prmsl":
        ok = any(k in short for k in ["prmsl", "msl"])
        if not ok:
            return -1e9
        score = 10
        if "meansea" in levtype.replace("_", ""):
            score += 20
        return score

    if kind == "apcp":
        ok = any(k in short for k in ["apcp", "tp"])
        if not ok:
            return -1e9

        # Prefer the shortest accumulation interval ending exactly at fhr;
        # in the early GFS horizon this should normally be a 1-hour APCP.
        sr = _parse_step_range(_step_range(da))
        if sr is None:
            return 5
        a, b = sr
        if b != fhr:
            return -1e6
        width = b - a
        if width == 1:
            return 100
        return 50 - width

    return -1e9


def _pick_field(datasets, kind: str, fhr: int):
    candidates = list(_iter_dataarrays(datasets))
    if not candidates:
        raise RuntimeError("No GRIB fields found.")

    scored = [(float(_score_field(da, kind, fhr)), da) for da in candidates]
    scored.sort(key=lambda x: x[0], reverse=True)

    if scored[0][0] < 0:
        details = [
            (
                getattr(da, "name", None),
                da.attrs.get("GRIB_shortName"),
                da.attrs.get("GRIB_typeOfLevel"),
                da.attrs.get("GRIB_level"),
                da.attrs.get("GRIB_stepRange"),
            )
            for da in candidates
        ]
        raise RuntimeError(
            f"Could not identify GFS field {kind}; available={details}"
        )

    return scored[0][1]


def _nearest_value(da, lat: float, lon: float) -> float:
    """
    Extract nearest GFS grid value. GFS is a regular lat/lon grid, but this
    helper tolerates common coordinate naming variants.
    """
    lat_names = [n for n in ["latitude", "lat"] if n in da.coords]
    lon_names = [n for n in ["longitude", "lon"] if n in da.coords]

    if not lat_names or not lon_names:
        raise RuntimeError(
            f"Cannot find latitude/longitude coordinates in {list(da.coords)}"
        )

    lat_name = lat_names[0]
    lon_name = lon_names[0]

    lon_coord = da[lon_name]
    lon_target = float(lon)

    try:
        lon_min = float(lon_coord.min())
        lon_max = float(lon_coord.max())
        if lon_min >= 0 and lon_target < 0:
            lon_target %= 360.0
        elif lon_max <= 180 and lon_target > 180:
            lon_target = ((lon_target + 180) % 360) - 180
    except Exception:
        pass

    point = da.sel(
        {lat_name: float(lat), lon_name: lon_target},
        method="nearest",
    )
    return float(np.asarray(point.values).squeeze())


def _open_subset_grib(path: Path):
    _, cfgrib = _import_weather_libs()
    # indexpath="" prevents creation of thousands of .idx sidecar files.
    return cfgrib.open_datasets(str(path), backend_kwargs={"indexpath": ""})


def _download_subset(run_time, fhr: int, save_dir: Path):
    Herbie, _ = _import_weather_libs()

    # Herbie searches its known public GFS archives (AWS/NODD and fallbacks)
    # and uses the GRIB index to download only matching messages.
    # Herbie internally compares the requested datetime with naive UTC
    # datetimes. Pandas timestamps in this pipeline are timezone-aware UTC,
    # so pass Herbie a timezone-naive UTC datetime.
    herbie_time = run_time.tz_convert("UTC").tz_localize(None).to_pydatetime()

    H = Herbie(
        herbie_time,
        model="gfs",
        product="pgrb2.0p25",
        fxx=int(fhr),
        save_dir=str(save_dir),
    )

    path = H.download(
        search=GFS_SEARCH_BASE,
        overwrite=False,
    )

    if isinstance(path, (list, tuple)):
        if len(path) != 1:
            raise RuntimeError(f"Unexpected Herbie download result: {path}")
        path = path[0]

    return Path(path)


def _extract_forecast_hour(run_time, fhr: int, selected, grib_cache: Path):
    path = _download_subset(run_time, fhr, grib_cache)

    datasets = _open_subset_grib(path)
    try:
        t2m = _pick_field(datasets, "t2m", fhr)
        rh2m = _pick_field(datasets, "rh2m", fhr)
        u10 = _pick_field(datasets, "u10", fhr)
        v10 = _pick_field(datasets, "v10", fhr)
        prmsl = _pick_field(datasets, "prmsl", fhr)
        apcp = _pick_field(datasets, "apcp", fhr)

        rows = []
        valid_time = run_time + pd.Timedelta(hours=fhr)

        for _, st in selected.iterrows():
            lat = float(st["lat"])
            lon = float(st["lon"])

            temp = _nearest_value(t2m, lat, lon)
            rh = _nearest_value(rh2m, lat, lon)
            uu = _nearest_value(u10, lat, lon)
            vv = _nearest_value(v10, lat, lon)
            p = _nearest_value(prmsl, lat, lon)
            rain = _nearest_value(apcp, lat, lon)

            # GFS GRIB convention is normally K and Pa.
            if temp > 150:
                temp -= 273.15
            if p > 2000:
                p /= 100.0

            rows.append({
                "station_id": str(st["station_id"]),
                "run_time": run_time,
                "timestamp": valid_time,
                "forecast_hour": int(fhr),
                "temperature_2m_fc": np.float32(temp),
                "relative_humidity_2m_fc": np.float32(rh),
                "pressure_msl_fc": np.float32(p),
                "precipitation_fc": np.float32(rain),
                "wind_u_10m_fc": np.float32(uu),
                "wind_v_10m_fc": np.float32(vv),
            })

        return pd.DataFrame(rows)
    finally:
        # Explicit close is useful when processing tens of thousands of GRIBs.
        for ds in datasets:
            try:
                ds.close()
            except Exception:
                pass


# =============================================================================
# GFS collection
# =============================================================================

def _run_cache_path(run_cache: Path, run_time: pd.Timestamp) -> Path:
    return run_cache / f"{run_time.strftime('%Y%m%d_%H')}.parquet"


def _collect_one_run(
    run_time: pd.Timestamp,
    selected: pd.DataFrame,
    grib_cache: Path,
    run_cache: Path,
    keep_grib: bool,
):
    out = _run_cache_path(run_cache, run_time)
    if out.exists() and out.stat().st_size > 0:
        return run_time, out, True

    chunks = []
    for fhr in range(1, 25):
        chunks.append(
            _extract_forecast_hour(
                run_time=run_time,
                fhr=fhr,
                selected=selected,
                grib_cache=grib_cache,
            )
        )

    df = pd.concat(chunks, ignore_index=True)
    expected = len(selected) * 24
    if len(df) != expected:
        raise RuntimeError(
            f"{run_time}: got {len(df)} rows, expected {expected}."
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".parquet.part")
    df.to_parquet(tmp, index=False)
    tmp.replace(out)

    if not keep_grib:
        # Herbie organizes downloaded GRIB subsets below save_dir. We do not
        # delete the whole directory here because another worker may be using it.
        # Users may safely remove --cache-dir/gfs_grib after collection.
        pass

    return run_time, out, False


def collect_gfs(args):
    dataset = Path(args.dataset_dir)
    cache = Path(args.cache_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    selected = load_selected(dataset)

    start = pd.Timestamp(args.start, tz="UTC").floor("D")
    end = pd.Timestamp(args.end, tz="UTC").floor("D")

    cycles = sorted(set(int(x) for x in args.cycles))
    for h in cycles:
        if h not in (0, 6, 12, 18):
            raise ValueError("GFS cycles must be chosen from 0, 6, 12, 18.")

    days = pd.date_range(start, end, freq="D", tz="UTC")
    runs = [
        day + pd.Timedelta(hours=h)
        for day in days
        for h in cycles
    ]

    grib_cache = cache / "gfs_grib"
    run_cache = cache / "gfs_runs" / args.country
    grib_cache.mkdir(parents=True, exist_ok=True)
    run_cache.mkdir(parents=True, exist_ok=True)

    log(
        f"GFS runs: {len(runs):,} "
        f"({len(days)} days × {len(cycles)} cycles/day)"
    )
    log(
        f"Stations per run: {len(selected)}; "
        f"forecast hours/run: 24"
    )

    paths = []
    cached_count = 0
    failed = []

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futures = {
            ex.submit(
                _collect_one_run,
                rt,
                selected,
                grib_cache,
                run_cache,
                args.keep_grib,
            ): rt
            for rt in runs
        }

        for fut in tqdm(
            as_completed(futures),
            total=len(futures),
            desc="GFS runs",
        ):
            rt = futures[fut]
            try:
                _, path, cached = fut.result()
                paths.append(path)
                cached_count += int(cached)
            except Exception as exc:
                failed.append((rt, str(exc)))
                warn(f"GFS run failed {rt}: {exc}")

    log(f"GFS run tables available: {len(paths):,}/{len(runs):,}")
    log(f"Reused from cache: {cached_count:,}")
    if failed:
        warn(f"Failed GFS runs: {len(failed)}")
        pd.DataFrame(failed, columns=["run_time", "error"]).to_csv(
            processed / "gfs_failed_runs.csv",
            index=False,
        )

    if not paths:
        raise RuntimeError("No GFS run tables were collected.")

    # Merge per-run caches into one compact forecast file per station.
    by_station = {sid: [] for sid in selected["station_id"].astype(str)}

    for p in tqdm(sorted(paths), desc="Merge GFS cache"):
        x = pd.read_parquet(p)
        x["station_id"] = x["station_id"].astype(str)
        for sid, g in x.groupby("station_id"):
            if sid in by_station:
                by_station[sid].append(g)

    fc_dir = cache / "clean" / "gfs_forecast"
    fc_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}

    for sid, chunks in by_station.items():
        if not chunks:
            warn(f"No GFS forecasts for station {sid}")
            continue

        df = (
            pd.concat(chunks, ignore_index=True)
            .drop_duplicates(["run_time", "timestamp"], keep="last")
            .sort_values(["run_time", "timestamp"])
            .reset_index(drop=True)
        )

        p = fc_dir / (
            f"{safe_station_id(sid)}_{start.date()}_{end.date()}_"
            f"cycles{'-'.join(f'{h:02d}' for h in cycles)}.parquet"
        )
        df.to_parquet(p, index=False)
        manifest[sid] = str(p.resolve())

    (processed / "gfs_manifest.json").write_text(
        json.dumps(manifest, indent=2)
    )

    metadata = {
        "source": "NOAA GFS 0.25 degree archive via Herbie/public NODD sources",
        "cycles_utc": cycles,
        "forecast_hours": list(range(1, 25)),
        "stations": len(selected),
        "start": str(start.date()),
        "end": str(end.date()),
    }
    (processed / "gfs_collection.json").write_text(
        json.dumps(metadata, indent=2)
    )

    log(f"GFS manifest: {processed / 'gfs_manifest.json'}")


# =============================================================================
# Build 4x/day samples from existing AQ + ERA5 + GFS forecast caches
# =============================================================================

def regularize(aq_station, wh, start, end):
    idx = pd.date_range(start.floor("h"), end.floor("h"), freq="h", tz="UTC")

    aq = (
        aq_station.drop_duplicates("timestamp")
        .set_index("timestamp")
        .reindex(idx)
    )
    wh = (
        wh.drop_duplicates("timestamp")
        .set_index("timestamp")
        .reindex(idx)
    )

    out = aq[["pm2_5", "pm10", "no2", "o3"]].join(
        wh[[
            "temperature_2m",
            "relative_humidity_2m",
            "pressure_msl",
            "precipitation",
            "wind_u_10m",
            "wind_v_10m",
        ]],
        how="left",
    )
    out.index.name = "timestamp"
    return out


def make_gfs_samples_for_station(
    sid,
    hourly,
    forecasts,
    history_hours,
    horizon,
    max_hist_missing_frac,
):
    Xh, Xf, ys = [], [], []
    run_times, target_starts, rows = [], [], []

    forecasts = forecasts.copy()
    forecasts["run_time"] = pd.to_datetime(forecasts["run_time"], utc=True)
    forecasts["timestamp"] = pd.to_datetime(forecasts["timestamp"], utc=True)

    for run_time, run in forecasts.groupby("run_time", sort=True):
        hist_times = pd.date_range(
            run_time - pd.Timedelta(hours=history_hours - 1),
            run_time,
            freq="h",
            tz="UTC",
        )
        target_times = pd.date_range(
            run_time + pd.Timedelta(hours=1),
            run_time + pd.Timedelta(hours=horizon),
            freq="h",
            tz="UTC",
        )

        if (
            hist_times[0] < hourly.index.min()
            or target_times[-1] > hourly.index.max()
        ):
            continue

        hist = hourly.reindex(hist_times).reindex(columns=HIST_FEATURES)
        y = hourly.reindex(target_times)["pm2_5"]

        miss = float(np.isnan(hist.to_numpy(np.float32)).mean())
        if miss > max_hist_missing_frac or y.isna().any():
            continue

        hist_filled = hist.interpolate(limit_direction="both").ffill().bfill()
        if hist_filled.isna().any().any():
            continue

        run = (
            run.drop_duplicates("timestamp")
            .set_index("timestamp")
            .sort_index()
        )
        fc = run.reindex(target_times).reindex(columns=FC_FEATURES)
        if fc.isna().any().any():
            continue

        Xh.append(hist_filled.to_numpy(np.float32))
        Xf.append(fc.to_numpy(np.float32))
        ys.append(y.to_numpy(np.float32))
        run_times.append(np.datetime64(run_time.tz_localize(None)))
        target_starts.append(np.datetime64(target_times[0].tz_localize(None)))

        rows.append({
            "station_id": sid,
            "forecast_origin_utc": run_time.isoformat(),
            "gfs_cycle_utc": int(run_time.hour),
            "target_start_utc": target_times[0].isoformat(),
            "target_end_utc": target_times[-1].isoformat(),
            "hist_missing_fraction_before_impute": miss,
        })

    return Xh, Xf, ys, run_times, target_starts, rows


def build_dataset(args):
    cache = Path(args.cache_dir)
    dataset = Path(args.dataset_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    selected = load_selected(dataset)

    aq_manifest_path = processed / "aq_manifest.json"
    era5_manifest_path = processed / "era5_manifest.json"
    gfs_manifest_path = processed / "gfs_manifest.json"

    for p in [aq_manifest_path, era5_manifest_path, gfs_manifest_path]:
        if not p.exists():
            raise RuntimeError(f"Missing {p}")

    aq_manifest = json.loads(aq_manifest_path.read_text())
    era5_manifest = json.loads(era5_manifest_path.read_text())
    gfs_manifest = json.loads(gfs_manifest_path.read_text())

    aq_all = pd.read_parquet(aq_manifest["aq_clean_file"])
    aq_all["timestamp"] = pd.to_datetime(aq_all["timestamp"], utc=True)

    start = pd.Timestamp(args.start, tz="UTC").floor("D")
    end = pd.Timestamp(args.end, tz="UTC").floor("D") + pd.Timedelta(hours=23)

    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 26)

    Xh_all, Xf_all, y_all = [], [], []
    station_idx_all, run_time_all, target_start_all = [], [], []
    index_rows = []

    sid_to_idx = dict(zip(
        selected["station_id"].astype(str),
        selected["station_idx"].astype(int),
    ))

    for sid in selected["station_id"].astype(str):
        if sid not in gfs_manifest:
            warn(f"No GFS manifest entry for {sid}")
            continue
        if sid not in era5_manifest:
            warn(f"No ERA5 manifest entry for {sid}")
            continue

        aq_s = aq_all[aq_all["station_id"].astype(str) == sid].copy()

        wh = pd.read_parquet(era5_manifest[sid])
        wh["timestamp"] = pd.to_datetime(wh["timestamp"], utc=True)

        hourly = regularize(aq_s, wh, data_start, data_end)

        fc = pd.read_parquet(gfs_manifest[sid])
        fc["run_time"] = pd.to_datetime(fc["run_time"], utc=True)
        fc["timestamp"] = pd.to_datetime(fc["timestamp"], utc=True)

        # Restrict forecast origins to requested experiment interval.
        fc = fc[
            (fc["run_time"] >= start)
            & (fc["run_time"] <= end)
        ].copy()

        Xh, Xf, ys, rts, tstarts, rows = make_gfs_samples_for_station(
            sid=sid,
            hourly=hourly,
            forecasts=fc,
            history_hours=args.history_hours,
            horizon=args.horizon_hours,
            max_hist_missing_frac=args.max_hist_missing_frac,
        )

        if not Xh:
            warn(f"No valid samples for station {sid}")
            continue

        Xh_all.extend(Xh)
        Xf_all.extend(Xf)
        y_all.extend(ys)
        run_time_all.extend(rts)
        target_start_all.extend(tstarts)
        station_idx_all.extend([sid_to_idx[sid]] * len(Xh))
        index_rows.extend(rows)

        log(f"{sid}: {len(Xh):,} valid GFS-origin samples")

    if not Xh_all:
        raise RuntimeError("No valid samples produced.")

    X_hist = np.stack(Xh_all)
    X_weather_fc = np.stack(Xf_all)
    y = np.stack(y_all)
    station_idx = np.asarray(station_idx_all, np.int32)
    run_time = np.asarray(run_time_all)
    target_start = np.asarray(target_start_all)

    out_npz = processed / "samples_gfs_all_stations.npz"
    np.savez_compressed(
        out_npz,
        X_hist=X_hist,
        X_weather_fc=X_weather_fc,
        y=y,
        station_idx=station_idx,
        run_time=run_time,
        target_start=target_start,
    )

    pd.DataFrame(index_rows).to_csv(
        processed / "sample_index_gfs.csv",
        index=False,
    )

    meta = {
        "history_features": HIST_FEATURES,
        "future_weather_features": FC_FEATURES,
        "history_hours": args.history_hours,
        "horizon_hours": args.horizon_hours,
        "forecast_origins": "GFS 00/06/12/18 UTC cycles",
        "forecast_hours": "f001..f024",
        "sample_frequency": "up to four samples per day per station",
        "target": "next 24 hourly measured PM2.5 values",
        "weather_forecast_source": "NOAA GFS 0.25 degree archived forecasts",
        "weather_history_source": "Open-Meteo ERA5 cache from existing pipeline",
        "aq_source": "EEA cache from existing pipeline",
    }
    (processed / "feature_names_gfs.json").write_text(
        json.dumps(meta, indent=2)
    )

    log(f"X_hist       : {X_hist.shape}")
    log(f"X_weather_fc : {X_weather_fc.shape}")
    log(f"y            : {y.shape}")
    log(f"stations     : {len(set(station_idx.tolist()))}")
    log(f"saved        : {out_npz.resolve()}")


# =============================================================================
# CLI
# =============================================================================

def add_common(p):
    p.add_argument("--country", default="HU")
    p.add_argument("--start", default="2025-01-03")
    p.add_argument("--end", default="2026-09-01")
    p.add_argument("--cache-dir", default="cache")
    p.add_argument("--dataset-dir", default="datasets/hu_full")
    p.add_argument("--history-hours", type=int, default=48)
    p.add_argument("--horizon-hours", type=int, default=24)
    p.add_argument("--max-hist-missing-frac", type=float, default=0.10)


def parse_args():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("collect-gfs")
    add_common(c)
    c.add_argument(
        "--cycles",
        type=int,
        nargs="+",
        default=[0, 6, 12, 18],
        help="GFS initialization hours, default: 0 6 12 18",
    )
    c.add_argument(
        "--workers",
        type=int,
        default=12,
        help="Parallel GFS run workers. Start around 8-12.",
    )
    c.add_argument(
        "--keep-grib",
        action="store_true",
        help="Keep Herbie GRIB subset cache after extraction.",
    )

    b = sub.add_parser("build")
    add_common(b)

    a = sub.add_parser("all")
    add_common(a)
    a.add_argument("--cycles", type=int, nargs="+", default=[0, 6, 12, 18])
    a.add_argument("--workers", type=int, default=12)
    a.add_argument("--keep-grib", action="store_true")

    return p.parse_args()


def main():
    args = parse_args()

    if args.command == "collect-gfs":
        collect_gfs(args)
    elif args.command == "build":
        build_dataset(args)
    elif args.command == "all":
        collect_gfs(args)
        build_dataset(args)


if __name__ == "__main__":
    main()
