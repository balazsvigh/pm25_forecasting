#!/usr/bin/env python3
"""
PM2.5 forecasting dataset builder
=================================

Every day at 08:00 UTC:

    previous 48 h AQ history
  + previous 48 h weather history
  + next 24 h hourly weather forecast
    ---------------------------------
  -> next 24 h measured PM2.5

AQ source:
    EEA official Air Quality Download Service
    via /ParquetFile/urls (direct parquet URLs, no async ZIP)

Historical weather:
    Open-Meteo Historical Weather API (ERA5)

Archived weather forecast:
    Open-Meteo Single Runs API
    one archived ECMWF 00 UTC run per day, ALL selected station coordinates
    batched into the same request.

Output:
    processed/
      station_ranking.csv
      stations_selected.csv
      feature_names.json
      hourly_<station>.parquet
      samples_all_stations.npz
      sample_index.csv
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import zipfile
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd
import requests
from tqdm import tqdm


# =============================================================================
# Endpoints
# =============================================================================

EEA_API = "https://eeadmz1-downloads-api-appservice.azurewebsites.net"
EEA_METADATA_URL = (
    "https://discomap.eea.europa.eu/App/AQViewer/download"
    "?fqn=Airquality_Dissem.b2g.measurements&f=csv"
)

OM_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OM_SINGLE_RUN_URL = "https://single-runs-api.open-meteo.com/v1/forecast"


# =============================================================================
# Variables
# =============================================================================

AQ_REQUESTED = ["PM2.5", "PM10", "NO2", "O3"]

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
        raise KeyError(
            f"Missing {list(candidates)}; columns={list(df.columns)}"
        )
    return None


def request_with_retry(method, url, retries=6, timeout=180, **kwargs):
    last = None
    for i in range(retries):
        try:
            r = requests.request(method, url, timeout=timeout, **kwargs)

            # 4xx (except 429) is normally a deterministic bad request.
            # Fail immediately and include the response body instead of
            # sleeping through repeated identical retries.
            if 400 <= r.status_code < 500 and r.status_code != 429:
                body = r.text[:2000]
                raise RuntimeError(
                    f"{method} {r.url} returned HTTP {r.status_code}: {body}"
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


def add_wind_uv(df, speed_col, dir_col, u_col, v_col):
    speed = pd.to_numeric(df[speed_col], errors="coerce")
    theta = np.deg2rad(pd.to_numeric(df[dir_col], errors="coerce"))
    df[u_col] = -speed * np.sin(theta)
    df[v_col] = -speed * np.cos(theta)
    return df


def normalize_samplingpoint_id(x):
    """
    Normalize EEA sampling-point identifiers.

    Current parquet rows may use values like:
        HU/SPO-HU0034A_06001_100

    while metadata uses:
        SPO-HU0034A_06001_100

    We keep only the final path component so both sides join reliably.
    """
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    s = str(x).strip().rstrip("/")
    return s.split("/")[-1]


# =============================================================================
# EEA metadata
# =============================================================================

def download_eea_metadata(raw_dir: Path) -> Path:
    """
    Download EEA metadata and normalize it to a real CSV file.

    The EEA endpoint may return either:
      - raw CSV, or
      - a ZIP archive containing the CSV.

    We detect the format from the bytes instead of trusting the filename or
    content-type.
    """
    out = raw_dir / "eea" / "metadata.csv"
    out.parent.mkdir(parents=True, exist_ok=True)

    # Reuse only if it really looks like text CSV, not a cached ZIP/binary file.
    if out.exists() and out.stat().st_size > 0:
        head = out.read_bytes()[:4]
        if head[:2] != b"PK":
            return out
        warn("Cached metadata.csv is actually a ZIP/binary file; redownloading.")
        out.unlink()

    log("Downloading EEA metadata...")
    r = request_with_retry("GET", EEA_METADATA_URL, timeout=300)
    content = r.content

    bio = io.BytesIO(content)
    if zipfile.is_zipfile(bio):
        log("EEA metadata response is a ZIP; extracting CSV...")
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                raise RuntimeError(
                    f"EEA metadata ZIP contained no CSV. Entries: {zf.namelist()[:20]}"
                )
            # Prefer DataExtract.csv if present, otherwise first CSV.
            chosen = next(
                (n for n in csv_names if n.lower().endswith("dataextract.csv")),
                csv_names[0],
            )
            out.write_bytes(zf.read(chosen))
    else:
        # Validate that the payload is at least decodable as text.
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise RuntimeError(
                "EEA metadata response was neither a ZIP nor UTF-8 text."
            ) from exc
        out.write_bytes(content)

    return out


def read_eea_metadata(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=None, engine="python")

    sp = find_col(df, [
        "Sampling Point Id",
        "SamplingPoint",
        "Samplingpoint",
        "SamplingPointLocalId",
    ])

    station = find_col(df, [
        "Air Quality Station EoI Code",
        "AirQualityStationEoICode",
        "AirQualityStation",
        "StationCode",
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
        "station_type": [
            "Air Quality Station Type",
            "AirQualityStationType",
            "StationType",
        ],
        "area_type": [
            "Air Quality Station Area",
            "AirQualityStationArea",
            "AreaType",
        ],
        "station_name": [
            "Air Quality Station Name",
            "AirQualityStationName",
            "StationName",
        ],
    }.items():
        c = find_col(df, aliases, required=False)
        if c is not None:
            out[dst] = df[c].astype(str)

    return out.drop_duplicates("samplingpoint", keep="last")


# =============================================================================
# EEA direct parquet URLs
# =============================================================================

def eea_payload(country, start, end):
    return {
        "countries": [country],
        "cities": [],
        "pollutants": AQ_REQUESTED,
        "dataset": 1,
        "dateTimeStart": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dateTimeEnd": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aggregationType": "hour",
        "compress": False,
    }


def get_eea_download_summary(payload):
    r = request_with_retry(
        "POST",
        f"{EEA_API}/DownloadSummary",
        json=payload,
        timeout=120,
    )
    try:
        return r.json()
    except Exception:
        return {"raw": r.text}


def get_eea_parquet_urls(payload):
    log("Requesting EEA parquet URL list...")
    r = request_with_retry(
        "POST",
        f"{EEA_API}/ParquetFile/urls",
        json=payload,
        timeout=180,
    )

    text = r.content.decode("utf-8-sig")
    df = pd.read_csv(io.StringIO(text))

    col = find_col(df, ["ParquetFileUrl"])
    urls = df[col].dropna().astype(str).tolist()

    if not urls:
        raise RuntimeError("EEA returned zero parquet URLs.")

    log(f"EEA returned {len(urls)} parquet URLs")
    return urls


def download_eea_parquets(urls, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    files = []
    for url in tqdm(urls, desc="EEA parquet files"):
        name = url.rstrip("/").split("/")[-1]
        out = out_dir / name

        if not out.exists() or out.stat().st_size == 0:
            r = request_with_retry("GET", url, timeout=300)
            out.write_bytes(r.content)

        files.append(out)

    return files


# =============================================================================
# EEA pollutant parsing
# =============================================================================

def pollutant_lookup():
    """
    Build a robust lookup for EEA pollutant identifiers.

    Current EEA parquet files commonly store the pollutant as the numeric EEA
    pollutant code (e.g. 6001 for PM2.5, 5 for PM10, 7 for O3, 8 for NO2),
    while /Pollutant returns objects containing notation, id, pk and code.

    Older versions of this script forgot to index the `code` field, which made
    every measurement fail pollutant canonicalisation.
    """
    try:
        js = request_with_retry(
            "GET", f"{EEA_API}/Pollutant", timeout=60
        ).json()
    except Exception as exc:
        warn(f"Could not query EEA pollutant lookup: {exc}")
        return {}

    out = {}

    def add_key(key, notation):
        if key is None:
            return
        k = str(key).strip()
        if not k:
            return
        out[k] = notation
        out[k.upper()] = notation

        # Numeric identifiers may appear as 6001, 06001 or 00006001.
        try:
            n = int(float(k))
            out[str(n)] = notation
            out[f"{n:05d}"] = notation
            out[f"{n:08d}"] = notation
        except Exception:
            pass

    def rec(x):
        if isinstance(x, dict):
            notation = x.get("notation") or x.get("Notation")
            pid = x.get("id") or x.get("Id")
            uri = x.get("uri") or x.get("URI") or x.get("conceptUri")
            code = x.get("code") or x.get("Code")
            pk = x.get("pk") or x.get("Pk")

            if notation:
                notation = str(notation).strip()
                add_key(notation, notation)
                add_key(pid, notation)
                add_key(uri, notation)
                add_key(code, notation)
                add_key(pk, notation)

                if uri:
                    add_key(str(uri).rstrip("/").split("/")[-1], notation)

            for v in x.values():
                rec(v)

        elif isinstance(x, list):
            for v in x:
                rec(v)

    rec(js)

    # Explicit fallback for the four pollutants used by this project.
    # These are EEA pollutant codes.
    out.setdefault("6001", "PM2.5")
    out.setdefault("06001", "PM2.5")
    out.setdefault("5", "PM10")
    out.setdefault("00005", "PM10")
    out.setdefault("7", "O3")
    out.setdefault("00007", "O3")
    out.setdefault("8", "NO2")
    out.setdefault("00008", "NO2")

    return out


def canonical_pollutant(x, lookup):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None

    s = str(x).strip()

    candidates = [
        s,
        s.upper(),
        s.rstrip("/").split("/")[-1],
    ]

    # Also try normalized numeric forms.
    try:
        ncode = int(float(s))
        candidates += [
            str(ncode),
            f"{ncode:05d}",
            f"{ncode:08d}",
        ]
    except Exception:
        pass

    for k in candidates:
        if k in lookup:
            s = lookup[k]
            break

    n = s.upper().replace(" ", "").replace("_", "").replace(",", ".")

    if "PM2.5" in n or "PM25" in n:
        return "pm2_5"
    if "PM10" in n:
        return "pm10"
    if "NO2" in n or "NITROGENDIOXIDE" in n:
        return "no2"
    if n == "O3" or "OZONE" in n:
        return "o3"

    return None


def read_eea_measurements(files, lookup, start, end):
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
        agg = find_col(df, ["AggType", "aggregationType"], required=False)

        if sp is None or pol is None or val is None or (st is None and en is None):
            warn(f"Unexpected EEA parquet schema in {p.name}: {list(df.columns)}")
            continue

        tcol = en or st

        x = pd.DataFrame({
            "samplingpoint": df[sp].map(normalize_samplingpoint_id),
            "timestamp": pd.to_datetime(df[tcol], utc=True, errors="coerce"),
            "pollutant_raw": df[pol],
            "value": pd.to_numeric(df[val], errors="coerce"),
        })

        if agg is not None:
            a = df[agg].astype(str).str.lower()
            x = x[a.str.contains("hour", na=False)]

        x["species"] = x["pollutant_raw"].map(
            lambda z: canonical_pollutant(z, lookup)
        )

        x = x.dropna(subset=["timestamp", "species", "value"])
        x = x[(x["timestamp"] >= start) & (x["timestamp"] <= end)]
        x = x[(x["value"] >= 0) & (x["value"] < 5000)]

        chunks.append(x)

    if not chunks:
        raise RuntimeError("No usable EEA measurements were found.")

    return pd.concat(chunks, ignore_index=True)


def to_station_hourly(meas, metadata):
    log(
        "Sampling-point examples | metadata="
        + str(metadata["samplingpoint"].dropna().astype(str).head(3).tolist())
        + " | measurements="
        + str(meas["samplingpoint"].dropna().astype(str).head(3).tolist())
    )

    x = meas.merge(
        metadata,
        on="samplingpoint",
        how="left",
        validate="many_to_one",
    )

    matched = x["station_id"].notna().sum()
    total = len(x)
    log(
        f"EEA sampling-point metadata join: {matched:,}/{total:,} "
        f"matched ({(matched / total * 100.0 if total else 0.0):.1f}%)"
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
    keep = [
        c for c in [
            "station_id", "lat", "lon",
            "station_type", "area_type", "station_name",
        ]
        if c in sm.columns
    ]

    return wide.merge(sm[keep], on="station_id", how="left")


def rank_stations(df, start, end):
    expected = int(
        (end.floor("h") - start.floor("h")).total_seconds() / 3600
    ) + 1

    rows = []

    for sid, g in df.groupby("station_id"):
        # df also contains the extra history/future padding requested for
        # sample construction. Rank coverage only on the user-requested
        # [start, end] interval; otherwise coverage can exceed 100%.
        g = g[
            (g["timestamp"] >= start.floor("h"))
            & (g["timestamp"] <= end.floor("h"))
        ].copy()

        pm = int(g["pm2_5"].notna().sum())
        if pm == 0:
            continue

        r = {
            "station_id": sid,
            "lat": g["lat"].dropna().iloc[-1],
            "lon": g["lon"].dropna().iloc[-1],
            "pm2_5_hours": pm,
            "pm2_5_coverage": pm / expected,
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
        raise RuntimeError("No PM2.5 stations found.")

    out["covariate_hours"] = (
        out["pm10_hours"] + out["no2_hours"] + out["o3_hours"]
    )

    return out.sort_values(
        ["pm2_5_coverage", "pm2_5_hours", "covariate_hours"],
        ascending=False,
    ).reset_index(drop=True)


# =============================================================================
# ERA5 weather history
# =============================================================================

def weather_history(lat, lon, start_date, end_date, cache: Path):
    if cache.exists():
        return pd.read_parquet(cache)

    params = {
        "latitude": lat,
        "longitude": lon,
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

    cache.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(cache, index=False)

    return df


# =============================================================================
# Batched ECMWF archived runs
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

        # Forecast wind components. Use the final forecast column names
        # directly so FC_FEATURES can be selected below.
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


def fetch_ecmwf_run_all_stations(
    run_time,
    selected,
    forecast_hours,
    cache_file: Path,
):
    if cache_file.exists():
        return pd.read_pickle(cache_file)

    lat = ",".join(f"{x:.6f}" for x in selected["lat"])
    lon = ",".join(f"{x:.6f}" for x in selected["lon"])
    station_ids = selected["station_id"].astype(str).tolist()

    params = {
        "latitude": lat,
        "longitude": lon,
        "run": run_time.strftime("%Y-%m-%dT%H:%M"),
        "hourly": ",".join(WEATHER_VARS),
        "timezone": "UTC",
        "forecast_hours": forecast_hours,
        "models": "ecmwf_ifs",
    }

    r = request_with_retry(
        "GET",
        OM_SINGLE_RUN_URL,
        params=params,
        timeout=300,
        retries=5,
    )

    parsed = parse_multi_location_response(r.json(), station_ids)

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(parsed, cache_file)

    return parsed


def fetch_all_runs(selected, start, end, decision_hour, horizon, cache_dir):
    days = pd.date_range(start.floor("D"), end.floor("D"), freq="D", tz="UTC")

    all_runs = {
        str(s): [] for s in selected["station_id"].astype(str)
    }

    forecast_hours = max(48, decision_hour + horizon + 2)

    for day in tqdm(days, desc="ECMWF daily runs"):
        cache = cache_dir / f"{day.strftime('%Y%m%dT0000')}.pkl"

        try:
            run = fetch_ecmwf_run_all_stations(
                day,
                selected,
                forecast_hours,
                cache,
            )
        except Exception as exc:
            warn(f"Skipping ECMWF run {day}: {exc}")
            continue

        for sid, df in run.items():
            z = df.copy()
            z["run_time"] = day
            all_runs[sid].append(z)

    out = {}

    for sid, chunks in all_runs.items():
        out[sid] = (
            pd.concat(chunks, ignore_index=True)
            if chunks
            else pd.DataFrame()
        )

    return out


# =============================================================================
# Merge and samples
# =============================================================================

def regularize(aq_station, wh, start, end):
    idx = pd.date_range(
        start.floor("h"),
        end.floor("h"),
        freq="h",
        tz="UTC",
    )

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
        wh[
            [
                "temperature_2m",
                "relative_humidity_2m",
                "pressure_msl",
                "precipitation",
                "wind_u_10m",
                "wind_v_10m",
            ]
        ],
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

    days = pd.date_range(
        start.floor("D"),
        end.floor("D"),
        freq="D",
        tz="UTC",
    )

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

        if miss > max_hist_missing_frac:
            continue

        if y.isna().any():
            continue

        hist_filled = (
            hist.interpolate(limit_direction="both")
            .ffill()
            .bfill()
        )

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


# =============================================================================
# CLI
# =============================================================================

def parse_args():
    p = argparse.ArgumentParser()

    p.add_argument("--country", default="HU")
    p.add_argument("--start", default="2024-03-15")
    p.add_argument("--end", default="2025-12-31")

    p.add_argument("--top-stations", type=int, default=5)
    p.add_argument("--station-id", action="append", default=[])

    p.add_argument("--history-hours", type=int, default=48)
    p.add_argument("--horizon-hours", type=int, default=24)
    p.add_argument("--decision-hour", type=int, default=8)
    p.add_argument("--max-hist-missing-frac", type=float, default=0.10)

    p.add_argument("--station-type", default=None)
    p.add_argument("--area-type", default=None)

    p.add_argument("--out", default="air_quality_dataset")

    return p.parse_args()


def main():
    args = parse_args()

    out = Path(args.out)
    raw = out / "raw"
    processed = out / "processed"

    raw.mkdir(parents=True, exist_ok=True)
    processed.mkdir(parents=True, exist_ok=True)

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC") + pd.Timedelta(hours=23)

    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 2)

    if start < pd.Timestamp("2024-03-14", tz="UTC"):
        raise SystemExit(
            "ECMWF IFS HRES Single Runs are archived from 2024-03-14."
        )

    # ------------------------------------------------------------------
    # 1. EEA metadata
    # ------------------------------------------------------------------
    metadata = read_eea_metadata(
        download_eea_metadata(raw)
    )

    # ------------------------------------------------------------------
    # 2. EEA direct parquet URLs
    # ------------------------------------------------------------------
    payload = eea_payload(args.country, data_start, data_end)

    summary = get_eea_download_summary(payload)
    log(f"EEA download summary: {summary}")

    urls = get_eea_parquet_urls(payload)

    parquet_files = download_eea_parquets(
        urls,
        raw / "eea" / "parquet_direct",
    )

    lookup = pollutant_lookup()
    measurements = read_eea_measurements(
        parquet_files,
        lookup,
        data_start,
        data_end,
    )

    log(
        "Parsed EEA pollutant rows: "
        + ", ".join(
            f"{k}={v:,}"
            for k, v in measurements["species"].value_counts().to_dict().items()
        )
    )

    aq_all = to_station_hourly(
        measurements,
        metadata,
    )

    # ------------------------------------------------------------------
    # 3. Rank / select stations
    # ------------------------------------------------------------------
    ranking = rank_stations(aq_all, start, end)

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

    ranking.to_csv(
        processed / "station_ranking.csv",
        index=False,
    )

    if args.station_id:
        selected = ranking[
            ranking["station_id"].isin(args.station_id)
        ].copy()
    else:
        selected = ranking.head(args.top_stations).copy()

    if selected.empty:
        raise RuntimeError("No stations selected.")

    selected = selected.reset_index(drop=True)
    selected["station_idx"] = np.arange(len(selected))

    selected.to_csv(
        processed / "stations_selected.csv",
        index=False,
    )

    log("Selected stations:")
    print(selected.to_string(index=False))

    # ------------------------------------------------------------------
    # 4. Historical weather
    # ------------------------------------------------------------------
    station_hourly_full = {}

    for _, row in selected.iterrows():
        sid = str(row["station_id"])
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", sid)

        wh = weather_history(
            float(row["lat"]),
            float(row["lon"]),
            data_start.date().isoformat(),
            data_end.date().isoformat(),
            raw / "weather_history" / f"{safe}.parquet",
        )

        aq_s = aq_all[aq_all["station_id"] == sid].copy()
        aq_s["timestamp"] = pd.to_datetime(
            aq_s["timestamp"], utc=True
        )

        hourly = regularize(
            aq_s,
            wh,
            data_start,
            data_end,
        )

        station_hourly_full[sid] = hourly

        hourly.reset_index().to_parquet(
            processed / f"hourly_{safe}.parquet",
            index=False,
        )

    # ------------------------------------------------------------------
    # 5. Archived ECMWF runs, batched across stations
    # ------------------------------------------------------------------
    fc_by_station = fetch_all_runs(
        selected=selected,
        start=start,
        end=end,
        decision_hour=args.decision_hour,
        horizon=args.horizon_hours,
        cache_dir=raw / "ecmwf_single_runs_batched",
    )

    # ------------------------------------------------------------------
    # 6. Build final samples
    # ------------------------------------------------------------------
    Xh_all = []
    Xf_all = []
    y_all = []
    station_idx_all = []
    t0_all = []
    target_start_all = []
    index_rows = []

    sid_to_idx = dict(zip(
        selected["station_id"].astype(str),
        selected["station_idx"].astype(int),
    ))

    for sid in selected["station_id"].astype(str):
        fc_runs_sid = fc_by_station[sid]
        if fc_runs_sid.empty or "run_time" not in fc_runs_sid.columns:
            warn(f"No usable ECMWF forecast runs for station {sid}")
            continue

        Xh, Xf, ys, t0s, ts, rows = make_samples_for_station(
            sid=sid,
            hourly=station_hourly_full[sid],
            fc_runs=fc_runs_sid,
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
        "aq_source": "EEA direct /ParquetFile/urls",
        "weather_history_source": "Open-Meteo ERA5",
        "weather_forecast_source": (
            "Open-Meteo archived ECMWF Single Runs, batched coordinates"
        ),
    }

    (processed / "feature_names.json").write_text(
        json.dumps(meta_out, indent=2)
    )

    log(f"X_hist       : {X_hist.shape}")
    log(f"X_weather_fc : {X_weather_fc.shape}")
    log(f"y            : {y.shape}")
    log(f"stations     : {len(selected)}")
    log(f"saved to     : {processed.resolve()}")
    log(
        "Next: chronological split -> persistence baseline -> "
        "XGBoost -> GRU encoder/decoder."
    )


if __name__ == "__main__":
    main()
