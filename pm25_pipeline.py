#!/usr/bin/env python3
"""
Cached + parallel PM2.5 forecasting data pipeline
=================================================

Forecasting task
----------------
Every day at 08:00 UTC:

    previous 48 h AQ history
  + previous 48 h weather history
  + next 24 h hourly weather forecast from one ECMWF 00 UTC run
    -----------------------------------------------------------
  -> next 24 h measured PM2.5

Design goals
------------
- Shared cache independent of dataset output folder.
- Stage the pipeline so changing ML settings never redownloads raw data.
- Download PM2.5 for all stations first -> rank stations -> only then fetch
  PM10/NO2/O3 for selected stations.
- Parallel EEA parquet downloads.
- Parallel ERA5 station downloads.
- Parallel ECMWF Single Runs across DAYS while still batching ALL selected
  stations into each daily request.
- Resume safely from cache.

Commands
--------
1) Full pipeline:
    python pm25_pipeline.py all ...

2) Or staged:
    python pm25_pipeline.py collect-aq ...
    python pm25_pipeline.py collect-weather ...
    python pm25_pipeline.py build ...

Typical run
-----------
python pm25_pipeline.py all \
    --country HU \
    --start 2025-01-03 \
    --end 2026-09-01 \
    --top-stations 15 \
    --cache-dir cache \
    --dataset-dir datasets/hu_full \
    --eea-workers 8 \
    --era5-workers 4 \
    --ecmwf-workers 4

Notes
-----
- ECMWF worker parallelism is configurable. Start with 4. If Open-Meteo starts
  returning 429/rate-limit errors, reduce it to 2 or 1.
- Every ECMWF request already contains ALL selected station coordinates.
- EEA raw parquet URLs point to whole time-series files; local date filtering
  happens after download.
- Current Hungary UTD files observed in 2026 begin at 2025-01-01.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import random
import threading
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd
import requests
from tqdm import tqdm


# =============================================================================
# Endpoints / constants
# =============================================================================

EEA_API = "https://eeadmz1-downloads-api-appservice.azurewebsites.net"
EEA_METADATA_URL = (
    "https://discomap.eea.europa.eu/App/AQViewer/download"
    "?fqn=Airquality_Dissem.b2g.measurements&f=csv"
)

OM_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OM_SINGLE_RUN_URL = "https://single-runs-api.open-meteo.com/v1/forecast"

AQ_REQUESTED = ["PM2.5", "PM10", "NO2", "O3"]

# EEA pollutant codes used in filenames / parquet rows.
EEA_CODE_TO_SPECIES = {
    6001: "pm2_5",
    5: "pm10",
    8: "no2",
    7: "o3",
}

SPECIES_TO_EEA_CODES = {
    "pm2_5": {6001},
    "pm10": {5},
    "no2": {8},
    "o3": {7},
}

WEATHER_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "pressure_msl",
    "precipitation",
    "wind_speed_10m",
    "wind_direction_10m",
]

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


# =============================================================================
# Helpers
# =============================================================================

def log(msg: str) -> None:
    print(f"[info] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def normalize_name(s: str) -> str:
    s = str(s).strip().lower().replace("µ", "u").replace("μ", "u")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def find_col(df: pd.DataFrame, candidates: Iterable[str], required=True) -> Optional[str]:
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
        raise KeyError(f"Missing {list(candidates)}; columns={list(df.columns)}")
    return None


def normalize_samplingpoint_id(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    s = str(x).strip().rstrip("/")
    return s.split("/")[-1]


def request_with_retry(method, url, retries=6, timeout=180, **kwargs):
    """
    Retry transient failures. Do NOT retry deterministic 4xx responses except 429.
    """
    last = None
    for i in range(retries):
        try:
            r = requests.request(method, url, timeout=timeout, **kwargs)
            if 400 <= r.status_code < 500 and r.status_code != 429:
                body = r.text[:1000]
                raise RuntimeError(
                    f"{method} {url} -> HTTP {r.status_code}; body={body}"
                )
            r.raise_for_status()
            return r
        except RuntimeError:
            raise
        except Exception as exc:
            last = exc
            wait = min(60, 2 ** i)
            warn(f"{method} {url} failed: {exc}; retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"Request failed after {retries} attempts: {last}")



# -----------------------------------------------------------------------------
# Open-Meteo Single Runs: conservative connection reuse + retry/pacing
# -----------------------------------------------------------------------------
_ECMWF_TLS = threading.local()
_ECMWF_PACE_LOCK = threading.Lock()
_ECMWF_LAST_REQUEST = 0.0
ECMWF_MIN_REQUEST_INTERVAL_S = 0.35


def _ecmwf_session():
    """One persistent Session per worker thread (connection pooling / keep-alive)."""
    sess = getattr(_ECMWF_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": "pm25-forecast-dataset/1.0"})
        _ECMWF_TLS.session = sess
    return sess


def _pace_ecmwf():
    """Globally space Single Runs requests, even if workers > 1 are requested."""
    global _ECMWF_LAST_REQUEST
    with _ECMWF_PACE_LOCK:
        now = time.monotonic()
        wait = ECMWF_MIN_REQUEST_INTERVAL_S - (now - _ECMWF_LAST_REQUEST)
        if wait > 0:
            time.sleep(wait)
        _ECMWF_LAST_REQUEST = time.monotonic()


def request_ecmwf_json(params, retries=7):
    """
    Fetch one Single Runs response robustly.

    - persistent HTTP session / keep-alive
    - 10 s connect timeout, 45 s read timeout (instead of 300 s)
    - modest request pacing
    - Retry-After-aware handling for HTTP 429
    - retries empty/non-JSON 200 responses as transient failures
    """
    session = _ecmwf_session()
    last = None

    for attempt in range(retries):
        try:
            _pace_ecmwf()
            r = session.get(
                OM_SINGLE_RUN_URL,
                params=params,
                timeout=(10, 45),
            )

            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else 0.0
                except (TypeError, ValueError):
                    wait = 0.0
                if wait <= 0:
                    # Longer cooldown than ordinary retries; jitter avoids lock-step retries.
                    wait = min(30.0, 5.0 * (attempt + 1)) + random.uniform(0.0, 1.5)
                warn(f"ECMWF Single Runs rate limited (429); retrying in {wait:.1f}s")
                time.sleep(wait)
                continue

            if 400 <= r.status_code < 500:
                raise RuntimeError(
                    f"ECMWF Single Runs -> HTTP {r.status_code}; body={r.text[:1000]}"
                )

            r.raise_for_status()

            # Open-Meteo occasionally returned an empty/non-JSON body in long runs.
            try:
                return r.json()
            except ValueError as exc:
                last = exc
                wait = min(12.0, 1.5 * (2 ** attempt)) + random.uniform(0.0, 0.75)
                warn(
                    f"ECMWF Single Runs returned invalid/empty JSON "
                    f"({len(r.content)} bytes); retrying in {wait:.1f}s"
                )
                time.sleep(wait)
                continue

        except RuntimeError:
            raise
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            last = exc
            wait = min(15.0, 1.5 * (2 ** attempt)) + random.uniform(0.0, 0.75)
            warn(f"ECMWF Single Runs request failed: {exc}; retrying in {wait:.1f}s")
            time.sleep(wait)

    raise RuntimeError(f"ECMWF Single Runs failed after {retries} attempts: {last}")

def add_wind_uv(df, speed_col, dir_col, u_col, v_col):
    speed = pd.to_numeric(df[speed_col], errors="coerce")
    theta = np.deg2rad(pd.to_numeric(df[dir_col], errors="coerce"))
    df[u_col] = -speed * np.sin(theta)
    df[v_col] = -speed * np.cos(theta)
    return df


def safe_station_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s))


def url_filename(url: str) -> str:
    return url.rstrip("/").split("/")[-1]


def url_samplingpoint_id(url: str) -> str:
    return Path(url_filename(url)).stem


def pollutant_code_from_samplingpoint(sp: str) -> Optional[int]:
    """
    Handles IDs like SPO-HU0034A_06001_100 or SPO-XX-6001.
    We use the second-last underscore token when present, otherwise the final
    dash-separated numeric token.
    """
    s = normalize_samplingpoint_id(sp)
    if not s:
        return None

    parts = s.split("_")
    if len(parts) >= 3:
        try:
            return int(parts[-2])
        except Exception:
            pass

    m = re.search(r"[-_](\d{1,5})(?:[_-]\d+)?$", s)
    if m:
        try:
            return int(m.group(1))
        except Exception:
            return None
    return None


# =============================================================================
# EEA metadata
# =============================================================================

def download_eea_metadata(cache_dir: Path) -> Path:
    out = cache_dir / "eea" / "metadata.csv"
    out.parent.mkdir(parents=True, exist_ok=True)

    if out.exists() and out.stat().st_size > 0:
        head = out.read_bytes()[:4]
        if head[:2] != b"PK":
            return out
        out.unlink()

    log("Downloading EEA metadata...")
    r = request_with_retry("GET", EEA_METADATA_URL, timeout=300)
    content = r.content

    if zipfile.is_zipfile(io.BytesIO(content)):
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise RuntimeError("EEA metadata ZIP contains no CSV.")
            chosen = next(
                (n for n in names if n.lower().endswith("dataextract.csv")),
                names[0],
            )
            out.write_bytes(zf.read(chosen))
    else:
        content.decode("utf-8-sig")
        out.write_bytes(content)

    return out


def read_eea_metadata(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=None, engine="python")

    sp = find_col(df, [
        "Sampling Point Id", "SamplingPoint", "Samplingpoint",
        "SamplingPointLocalId",
    ])
    station = find_col(df, [
        "Air Quality Station EoI Code", "AirQualityStationEoICode",
        "AirQualityStation", "StationCode",
    ])
    lat = find_col(df, ["Latitude", "StationLatitude", "lat"])
    lon = find_col(df, ["Longitude", "StationLongitude", "lon", "lng"])

    out = pd.DataFrame({
        "samplingpoint": df[sp].map(normalize_samplingpoint_id),
        "station_id": df[station].astype(str),
        "lat": pd.to_numeric(df[lat], errors="coerce"),
        "lon": pd.to_numeric(df[lon], errors="coerce"),
    })

    for dst, aliases in {
        "station_type": ["Air Quality Station Type", "AirQualityStationType", "StationType"],
        "area_type": ["Air Quality Station Area", "AirQualityStationArea", "AreaType"],
        "station_name": ["Air Quality Station Name", "AirQualityStationName", "StationName"],
    }.items():
        c = find_col(df, aliases, required=False)
        if c is not None:
            out[dst] = df[c].astype(str)

    return out.drop_duplicates("samplingpoint", keep="last")


# =============================================================================
# EEA URL list + parallel parquet cache
# =============================================================================

def eea_payload(country, start, end, pollutants=None):
    return {
        "countries": [country],
        "cities": [],
        "pollutants": pollutants or AQ_REQUESTED,
        "dataset": 1,
        "dateTimeStart": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dateTimeEnd": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aggregationType": "hour",
        "compress": False,
    }


def get_eea_parquet_urls(payload):
    r = request_with_retry(
        "POST", f"{EEA_API}/ParquetFile/urls",
        json=payload, timeout=180,
    )
    text = r.content.decode("utf-8-sig")
    df = pd.read_csv(io.StringIO(text))
    col = find_col(df, ["ParquetFileUrl"])
    return df[col].dropna().astype(str).tolist()


def _download_one(url: str, out_dir: Path) -> Path:
    out = out_dir / url_filename(url)
    if out.exists() and out.stat().st_size > 0:
        return out

    r = request_with_retry("GET", url, timeout=300)
    tmp = out.with_suffix(out.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(out)
    return out


def download_eea_parquets_parallel(urls, out_dir: Path, workers: int):
    out_dir.mkdir(parents=True, exist_ok=True)
    urls = list(dict.fromkeys(urls))

    files = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = {ex.submit(_download_one, u, out_dir): u for u in urls}
        for fut in tqdm(
            as_completed(futures),
            total=len(futures),
            desc="EEA parquet files",
        ):
            files.append(fut.result())

    return sorted(files)


def canonical_species_from_code(x) -> Optional[str]:
    try:
        return EEA_CODE_TO_SPECIES.get(int(float(x)))
    except Exception:
        return None


def read_eea_measurements(files, start, end):
    chunks = []

    for p in tqdm(files, desc="Read EEA parquet"):
        try:
            df = pd.read_parquet(p)
        except Exception as exc:
            warn(f"Skipping {p.name}: {exc}")
            continue

        if df.empty:
            continue

        sp = find_col(df, ["Samplingpoint", "sampling_point"], required=False)
        pol = find_col(df, ["Pollutant", "pollutant"], required=False)
        val = find_col(df, ["Value", "Concentration"], required=False)
        st = find_col(df, ["Start", "DatetimeBegin"], required=False)
        en = find_col(df, ["End", "DatetimeEnd"], required=False)

        if sp is None or pol is None or val is None or (st is None and en is None):
            continue

        tcol = en or st
        x = pd.DataFrame({
            "samplingpoint": df[sp].map(normalize_samplingpoint_id),
            "timestamp": pd.to_datetime(df[tcol], utc=True, errors="coerce"),
            "species": df[pol].map(canonical_species_from_code),
            "value": pd.to_numeric(df[val], errors="coerce"),
        })

        x = x.dropna(subset=["timestamp", "species", "value"])
        x = x[(x["timestamp"] >= start) & (x["timestamp"] <= end)]
        x = x[(x["value"] >= 0) & (x["value"] < 5000)]
        if not x.empty:
            chunks.append(x)

    if not chunks:
        raise RuntimeError(
            "No usable EEA measurements in requested date range. "
            "Check the actual coverage of dataset=1."
        )

    return pd.concat(chunks, ignore_index=True)


def to_station_hourly(meas, metadata):
    x = meas.merge(
        metadata,
        on="samplingpoint",
        how="left",
        validate="many_to_one",
    )

    matched = int(x["station_id"].notna().sum())
    log(
        f"EEA metadata join: {matched:,}/{len(x):,} "
        f"({100*matched/max(1,len(x)):.1f}%)"
    )

    x = x.dropna(subset=["station_id", "lat", "lon"]).copy()
    x["timestamp"] = x["timestamp"].dt.floor("h")

    g = (
        x.groupby(["station_id", "timestamp", "species"], as_index=False)["value"]
        .mean()
    )

    wide = g.pivot_table(
        index=["station_id", "timestamp"],
        columns="species",
        values="value",
        aggfunc="mean",
    ).reset_index()
    wide.columns.name = None

    for c in ["pm2_5", "pm10", "no2", "o3"]:
        if c not in wide.columns:
            wide[c] = np.nan

    sm = metadata.groupby("station_id", as_index=False).last()
    keep = [c for c in [
        "station_id", "lat", "lon",
        "station_type", "area_type", "station_name",
    ] if c in sm.columns]

    return wide.merge(sm[keep], on="station_id", how="left")


def rank_stations(df, start, end):
    # Strictly rank only on requested prediction interval.
    d = df[(df["timestamp"] >= start.floor("h")) &
           (df["timestamp"] <= end.floor("h"))].copy()

    expected = int(
        (end.floor("h") - start.floor("h")).total_seconds() / 3600
    ) + 1

    rows = []
    for sid, g in d.groupby("station_id"):
        pm = int(g["pm2_5"].notna().sum())
        if pm == 0:
            continue

        r = {
            "station_id": sid,
            "lat": g["lat"].dropna().iloc[-1],
            "lon": g["lon"].dropna().iloc[-1],
            "pm2_5_hours": pm,
            "pm2_5_coverage": min(1.0, pm / max(1, expected)),
            "pm10_hours": int(g["pm10"].notna().sum()),
            "no2_hours": int(g["no2"].notna().sum()),
            "o3_hours": int(g["o3"].notna().sum()),
        }

        for c in ["station_name", "station_type", "area_type"]:
            if c in g.columns and g[c].notna().any():
                r[c] = g[c].dropna().iloc[-1]

        rows.append(r)

    out = pd.DataFrame(rows)
    if out.empty:
        raise RuntimeError("No PM2.5 stations found in requested interval.")

    out["covariate_hours"] = (
        out["pm10_hours"] + out["no2_hours"] + out["o3_hours"]
    )

    return out.sort_values(
        ["pm2_5_coverage", "pm2_5_hours", "covariate_hours"],
        ascending=False,
    ).reset_index(drop=True)


def select_station_samplingpoints(metadata: pd.DataFrame, selected: pd.DataFrame) -> set[str]:
    ids = set(selected["station_id"].astype(str))
    m = metadata[metadata["station_id"].astype(str).isin(ids)]
    return set(m["samplingpoint"].dropna().astype(str))


# =============================================================================
# AQ stage
# =============================================================================

def collect_aq(args):
    cache = Path(args.cache_dir)
    dataset = Path(args.dataset_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC") + pd.Timedelta(hours=23)
    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 2)

    metadata = read_eea_metadata(download_eea_metadata(cache))

    # One cheap URL-list call for all four pollutants.
    all_urls = get_eea_parquet_urls(
        eea_payload(args.country, data_start, data_end, AQ_REQUESTED)
    )
    log(f"EEA URL list: {len(all_urls)} files")

    # Phase 1: PM2.5 only for all stations.
    pm25_urls = [
        u for u in all_urls
        if pollutant_code_from_samplingpoint(url_samplingpoint_id(u)) == 6001
    ]
    log(f"Phase 1: {len(pm25_urls)} PM2.5 files for station ranking")

    eea_raw_dir = cache / "eea" / "parquet" / args.country
    pm25_files = download_eea_parquets_parallel(
        pm25_urls, eea_raw_dir, args.eea_workers
    )

    pm25_meas = read_eea_measurements(pm25_files, data_start, data_end)
    pm25_hourly = to_station_hourly(pm25_meas, metadata)
    ranking = rank_stations(pm25_hourly, start, end)

    if args.station_type and "station_type" in ranking.columns:
        ranking = ranking[
            ranking["station_type"].astype(str).str.contains(
                args.station_type, case=False, na=False
            )
        ]

    if args.area_type and "area_type" in ranking.columns:
        ranking = ranking[
            ranking["area_type"].astype(str).str.contains(
                args.area_type, case=False, na=False
            )
        ]

    if args.station_id:
        selected = ranking[
            ranking["station_id"].astype(str).isin(args.station_id)
        ].copy()
    else:
        selected = ranking.head(args.top_stations).copy()

    if selected.empty:
        raise RuntimeError("No stations selected.")

    selected = selected.reset_index(drop=True)
    selected["station_idx"] = np.arange(len(selected))

    # Phase 2: download only files belonging to selected stations.
    selected_sps = select_station_samplingpoints(metadata, selected)
    selected_urls = [
        u for u in all_urls
        if url_samplingpoint_id(u) in selected_sps
    ]

    log(
        f"Phase 2: {len(selected_urls)} total AQ files for "
        f"{len(selected)} selected stations"
    )
    selected_files = download_eea_parquets_parallel(
        selected_urls, eea_raw_dir, args.eea_workers
    )

    measurements = read_eea_measurements(
        selected_files, data_start, data_end
    )
    aq_all = to_station_hourly(measurements, metadata)

    # Recompute statistics with all covariates present.
    full_rank = rank_stations(aq_all, start, end)
    selected = selected[["station_id", "station_idx"]].merge(
        full_rank,
        on="station_id",
        how="left",
    )

    ranking.to_csv(processed / "station_ranking_pm25.csv", index=False)
    full_rank.to_csv(processed / "station_ranking_full.csv", index=False)
    selected.to_csv(processed / "stations_selected.csv", index=False)

    clean_dir = cache / "clean"
    clean_dir.mkdir(parents=True, exist_ok=True)
    clean_file = clean_dir / (
        f"aq_{args.country}_{data_start.date()}_{data_end.date()}_"
        f"{len(selected)}stations.parquet"
    )
    aq_all[
        aq_all["station_id"].astype(str).isin(selected["station_id"].astype(str))
    ].to_parquet(clean_file, index=False)

    manifest = {
        "aq_clean_file": str(clean_file.resolve()),
        "start": args.start,
        "end": args.end,
        "data_start": data_start.isoformat(),
        "data_end": data_end.isoformat(),
        "country": args.country,
    }
    (processed / "aq_manifest.json").write_text(json.dumps(manifest, indent=2))

    log("Selected stations:")
    print(selected.to_string(index=False))
    log(f"Clean AQ cache: {clean_file}")
    return selected, clean_file


# =============================================================================
# ERA5 weather history, parallel across stations
# =============================================================================

def _fetch_era5_one(row, start_date, end_date, cache_dir):
    sid = str(row["station_id"])
    out = cache_dir / f"{safe_station_id(sid)}_{start_date}_{end_date}.parquet"
    if out.exists():
        return sid, out

    params = {
        "latitude": float(row["lat"]),
        "longitude": float(row["lon"]),
        "start_date": start_date,
        "end_date": end_date,
        "hourly": ",".join(WEATHER_VARS),
        "timezone": "UTC",
        "models": "era5",
    }

    js = request_with_retry(
        "GET", OM_ARCHIVE_URL, params=params, timeout=300
    ).json()

    df = pd.DataFrame(js["hourly"])
    df["timestamp"] = pd.to_datetime(df["time"], utc=True)
    df = df.drop(columns=["time"])
    df = add_wind_uv(
        df,
        "wind_speed_10m",
        "wind_direction_10m",
        "wind_u_10m",
        "wind_v_10m",
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return sid, out


def collect_era5_parallel(selected, data_start, data_end, cache_dir, workers):
    rows = [r for _, r in selected.iterrows()]
    results = {}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = {
            ex.submit(
                _fetch_era5_one,
                row,
                data_start.date().isoformat(),
                data_end.date().isoformat(),
                cache_dir,
            ): str(row["station_id"])
            for row in rows
        }

        for fut in tqdm(
            as_completed(futures),
            total=len(futures),
            desc="ERA5 stations",
        ):
            sid, path = fut.result()
            results[sid] = path

    return results


# =============================================================================
# ECMWF Single Runs: parallel across DAYS, all stations/request
# =============================================================================

def parse_multi_location_response(js, station_ids):
    if isinstance(js, dict):
        js = [js]

    if len(js) != len(station_ids):
        raise RuntimeError(
            f"Expected {len(station_ids)} locations, got {len(js)}."
        )

    out = {}
    for sid, obj in zip(station_ids, js):
        hourly = pd.DataFrame(obj["hourly"])
        hourly["timestamp"] = pd.to_datetime(hourly["time"], utc=True)
        hourly = hourly.drop(columns=["time"])

        # Create forecast-named wind components directly.
        hourly = add_wind_uv(
            hourly,
            "wind_speed_10m",
            "wind_direction_10m",
            "wind_u_10m_fc",
            "wind_v_10m_fc",
        )

        hourly = hourly.rename(columns={
            "temperature_2m": "temperature_2m_fc",
            "relative_humidity_2m": "relative_humidity_2m_fc",
            "pressure_msl": "pressure_msl_fc",
            "precipitation": "precipitation_fc",
        })

        out[sid] = hourly[["timestamp"] + FC_FEATURES]

    return out


def _fetch_one_ecmwf_day(day, selected, forecast_hours, cache_dir):
    """
    Fetch one archived ECMWF run for all currently selected stations.

    Cache behavior is intentionally station-set aware:
    - If an older cache file contains MORE stations than currently requested,
      reuse it and return only the requested subset.
    - If it contains all requested stations but extra stations, no API call is
      made.
    - If one or more requested stations are missing, fetch only the missing
      stations, merge them into the existing day cache, and save the enlarged
      cache.

    This allows e.g. a 4-station experiment to reuse a previous 13-station
    cache instead of breaking with KeyError on the extra station IDs.
    """
    cache_file = cache_dir / f"{day.strftime('%Y%m%dT0000')}.pkl"

    station_ids = selected["station_id"].astype(str).tolist()
    selected_by_sid = (
        selected.assign(station_id=selected["station_id"].astype(str))
        .set_index("station_id")
    )

    cached = {}
    if cache_file.exists():
        try:
            obj = pd.read_pickle(cache_file)
            if isinstance(obj, dict):
                cached = obj
        except Exception as exc:
            warn(f"Ignoring unreadable ECMWF cache {cache_file.name}: {exc}")
            cached = {}

    # Reuse any stations already present in the cache.
    have = {sid for sid in station_ids if sid in cached}
    missing = [sid for sid in station_ids if sid not in cached]

    if not missing:
        # Important: return ONLY the currently requested stations.
        return day, {sid: cached[sid] for sid in station_ids}

    # Fetch only stations that are not already cached for this day.
    missing_rows = selected_by_sid.loc[missing]

    lat = ",".join(f"{x:.6f}" for x in missing_rows["lat"])
    lon = ",".join(f"{x:.6f}" for x in missing_rows["lon"])

    params = {
        "latitude": lat,
        "longitude": lon,
        "run": day.strftime("%Y-%m-%dT%H:%M"),
        "hourly": ",".join(WEATHER_VARS),
        "timezone": "UTC",
        "forecast_hours": forecast_hours,
        "models": "ecmwf_ifs",
    }

    js = request_ecmwf_json(params, retries=7)
    newly_parsed = parse_multi_location_response(js, missing)

    # Keep the superset cache so future experiments can reuse it.
    cached.update(newly_parsed)

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(cached, cache_file)

    # Again return only the station set requested by this run.
    return day, {sid: cached[sid] for sid in station_ids}


def collect_ecmwf_parallel(
    selected,
    start,
    end,
    decision_hour,
    horizon,
    cache_dir,
    workers,
):
    days = list(pd.date_range(
        start.floor("D"), end.floor("D"), freq="D", tz="UTC"
    ))
    forecast_hours = decision_hour + horizon + 1

    all_runs = {
        str(s): [] for s in selected["station_id"].astype(str)
    }

    def consume(day, parsed):
        for sid, df in parsed.items():
            if sid not in all_runs:
                # A stale/superset cache must never break a smaller experiment.
                continue
            z = df.copy()
            z["run_time"] = day
            all_runs[sid].append(z)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = {
            ex.submit(
                _fetch_one_ecmwf_day,
                day,
                selected,
                forecast_hours,
                cache_dir,
            ): day
            for day in days
        }

        for fut in tqdm(
            as_completed(futures),
            total=len(futures),
            desc="ECMWF daily runs",
        ):
            day = futures[fut]
            try:
                d, parsed = fut.result()
                consume(d, parsed)
            except Exception as exc:
                warn(f"Skipping ECMWF run {day}: {exc}")

    out = {}
    for sid, chunks in all_runs.items():
        if chunks:
            out[sid] = (
                pd.concat(chunks, ignore_index=True)
                .sort_values(["run_time", "timestamp"])
                .reset_index(drop=True)
            )
        else:
            out[sid] = pd.DataFrame(columns=["timestamp", *FC_FEATURES, "run_time"])

    return out


# =============================================================================
# Weather stage
# =============================================================================

def load_selected(dataset_dir: Path) -> pd.DataFrame:
    p = dataset_dir / "processed" / "stations_selected.csv"
    if not p.exists():
        raise RuntimeError(
            f"{p} not found. Run collect-aq first."
        )
    return pd.read_csv(p)


def collect_weather(args):
    cache = Path(args.cache_dir)
    dataset = Path(args.dataset_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    selected = load_selected(dataset)

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC") + pd.Timedelta(hours=23)
    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 2)

    era5_paths = collect_era5_parallel(
        selected,
        data_start,
        data_end,
        cache / "era5",
        args.era5_workers,
    )

    # Store ERA5 manifest.
    (processed / "era5_manifest.json").write_text(
        json.dumps({k: str(v.resolve()) for k, v in era5_paths.items()}, indent=2)
    )

    # Parallelize Single Runs across dates, all stations already batched inside.
    fc_by_station = collect_ecmwf_parallel(
        selected=selected,
        start=start,
        end=end,
        decision_hour=args.decision_hour,
        horizon=args.horizon_hours,
        cache_dir=cache / "ecmwf_single_runs" / args.country,
        workers=args.ecmwf_workers,
    )

    # Save a compact per-station combined forecast table so build stage does
    # not need to reopen hundreds of daily pickle files.
    fc_dir = cache / "clean" / "forecast"
    fc_dir.mkdir(parents=True, exist_ok=True)

    fc_manifest = {}
    for sid, df in fc_by_station.items():
        p = fc_dir / (
            f"{safe_station_id(sid)}_{start.date()}_{end.date()}.parquet"
        )
        df.to_parquet(p, index=False)
        fc_manifest[sid] = str(p.resolve())

    (processed / "ecmwf_manifest.json").write_text(
        json.dumps(fc_manifest, indent=2)
    )

    log("Weather collection complete.")


# =============================================================================
# Dataset build stage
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


def make_samples_for_station(
    sid,
    hourly,
    fc_runs,
    start,
    end,
    history_hours,
    horizon,
    decision_hour,
    max_hist_missing_frac,
):
    Xh, Xf, ys, t0s, target_starts, rows = [], [], [], [], [], []

    if "run_time" not in fc_runs.columns:
        return Xh, Xf, ys, t0s, target_starts, rows

    days = pd.date_range(start.floor("D"), end.floor("D"), freq="D", tz="UTC")

    for day in days:
        t0 = day + pd.Timedelta(hours=decision_hour)
        hist_times = pd.date_range(
            t0 - pd.Timedelta(hours=history_hours - 1),
            t0,
            freq="h",
            tz="UTC",
        )
        target_times = pd.date_range(
            t0 + pd.Timedelta(hours=1),
            t0 + pd.Timedelta(hours=horizon),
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

        run = fc_runs[fc_runs["run_time"] == day].copy()
        if run.empty:
            continue

        run = run.set_index("timestamp").sort_index()
        fc = run.reindex(target_times).reindex(columns=FC_FEATURES)
        if fc.isna().any().any():
            continue

        Xh.append(hist_filled.to_numpy(np.float32))
        Xf.append(fc.to_numpy(np.float32))
        ys.append(y.to_numpy(np.float32))
        t0s.append(np.datetime64(t0.tz_localize(None)))
        target_starts.append(np.datetime64(target_times[0].tz_localize(None)))

        rows.append({
            "station_id": sid,
            "decision_time_utc": t0.isoformat(),
            "target_start_utc": target_times[0].isoformat(),
            "target_end_utc": target_times[-1].isoformat(),
            "weather_run_utc": day.isoformat(),
            "hist_missing_fraction_before_impute": miss,
        })

    return Xh, Xf, ys, t0s, target_starts, rows


def build_dataset(args):
    cache = Path(args.cache_dir)
    dataset = Path(args.dataset_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    selected = load_selected(dataset)
    aq_manifest = json.loads((processed / "aq_manifest.json").read_text())
    era5_manifest = json.loads((processed / "era5_manifest.json").read_text())
    fc_manifest = json.loads((processed / "ecmwf_manifest.json").read_text())

    aq_all = pd.read_parquet(aq_manifest["aq_clean_file"])
    aq_all["timestamp"] = pd.to_datetime(aq_all["timestamp"], utc=True)

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC") + pd.Timedelta(hours=23)
    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 2)

    Xh_all, Xf_all, y_all = [], [], []
    station_idx_all, t0_all, target_start_all = [], [], []
    index_rows = []

    sid_to_idx = dict(zip(
        selected["station_id"].astype(str),
        selected["station_idx"].astype(int),
    ))

    for sid in selected["station_id"].astype(str):
        aq_s = aq_all[aq_all["station_id"].astype(str) == sid].copy()
        wh = pd.read_parquet(era5_manifest[sid])
        wh["timestamp"] = pd.to_datetime(wh["timestamp"], utc=True)

        hourly = regularize(aq_s, wh, data_start, data_end)

        safe = safe_station_id(sid)
        hourly.reset_index().to_parquet(
            processed / f"hourly_{safe}.parquet",
            index=False,
        )

        fc = pd.read_parquet(fc_manifest[sid])
        fc["timestamp"] = pd.to_datetime(fc["timestamp"], utc=True)
        fc["run_time"] = pd.to_datetime(fc["run_time"], utc=True)

        Xh, Xf, ys, t0s, ts, rows = make_samples_for_station(
            sid=sid,
            hourly=hourly,
            fc_runs=fc,
            start=start,
            end=end,
            history_hours=args.history_hours,
            horizon=args.horizon_hours,
            decision_hour=args.decision_hour,
            max_hist_missing_frac=args.max_hist_missing_frac,
        )

        if not Xh:
            warn(f"No valid samples for station {sid}")
            continue

        Xh_all.extend(Xh)
        Xf_all.extend(Xf)
        y_all.extend(ys)
        t0_all.extend(t0s)
        target_start_all.extend(ts)
        station_idx_all.extend([sid_to_idx[sid]] * len(Xh))
        index_rows.extend(rows)

        log(f"{sid}: {len(Xh):,} valid samples")

    if not Xh_all:
        raise RuntimeError("No valid samples produced.")

    X_hist = np.stack(Xh_all)
    X_weather_fc = np.stack(Xf_all)
    y = np.stack(y_all)
    station_idx = np.asarray(station_idx_all, np.int32)
    t0 = np.asarray(t0_all)
    target_start = np.asarray(target_start_all)

    np.savez_compressed(
        processed / "samples_all_stations.npz",
        X_hist=X_hist,
        X_weather_fc=X_weather_fc,
        y=y,
        station_idx=station_idx,
        t0=t0,
        target_start=target_start,
    )

    pd.DataFrame(index_rows).to_csv(
        processed / "sample_index.csv",
        index=False,
    )

    meta_out = {
        "history_features": HIST_FEATURES,
        "future_weather_features": FC_FEATURES,
        "history_hours": args.history_hours,
        "horizon_hours": args.horizon_hours,
        "decision_hour_utc": args.decision_hour,
        "weather_run_hour_utc": 0,
        "sample_frequency": "daily",
        "target": "next 24 hourly measured PM2.5 values",
        "aq_source": "EEA dataset=1 / ParquetFile/urls",
        "weather_history_source": "Open-Meteo ERA5",
        "weather_forecast_source": "Open-Meteo ECMWF IFS Single Runs",
    }
    (processed / "feature_names.json").write_text(
        json.dumps(meta_out, indent=2)
    )

    log(f"X_hist       : {X_hist.shape}")
    log(f"X_weather_fc : {X_weather_fc.shape}")
    log(f"y            : {y.shape}")
    log(f"stations     : {len(selected)}")
    log(f"saved to     : {processed.resolve()}")


# =============================================================================
# CLI
# =============================================================================

def add_common_args(p):
    p.add_argument("--country", default="HU")
    p.add_argument("--start", default="2025-01-03")
    p.add_argument("--end", default="2026-09-01")

    p.add_argument("--cache-dir", default="cache")
    p.add_argument("--dataset-dir", default="datasets/hu_pm25")

    p.add_argument("--top-stations", type=int, default=15)
    p.add_argument("--station-id", action="append", default=[])

    p.add_argument("--history-hours", type=int, default=48)
    p.add_argument("--horizon-hours", type=int, default=24)
    p.add_argument("--decision-hour", type=int, default=8)
    p.add_argument("--max-hist-missing-frac", type=float, default=0.10)

    p.add_argument("--station-type", default=None)
    p.add_argument("--area-type", default=None)

    p.add_argument("--eea-workers", type=int, default=8)
    p.add_argument("--era5-workers", type=int, default=4)
    p.add_argument("--ecmwf-workers", type=int, default=4)


def parse_args():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)

    for name in ["collect-aq", "collect-weather", "build", "all"]:
        sp = sub.add_parser(name)
        add_common_args(sp)

    return p.parse_args()


def main():
    args = parse_args()

    if args.command == "collect-aq":
        collect_aq(args)

    elif args.command == "collect-weather":
        collect_weather(args)

    elif args.command == "build":
        build_dataset(args)

    elif args.command == "all":
        collect_aq(args)
        collect_weather(args)
        build_dataset(args)


if __name__ == "__main__":
    main()
