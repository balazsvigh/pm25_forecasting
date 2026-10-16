#!/usr/bin/env python3
"""
Cached PM2.5 forecasting pipeline — Open-Meteo Previous Runs (E1a station fallback)
============================================================

Task
----
Every day at --decision-hour (default 08:00 UTC):

    previous 48 h AQ history
  + previous 48 h ERA5 weather history
  + next 24 h fixed-lead weather forecasts from Open-Meteo Previous Runs
  -> next 24 h measured PM2.5

Default future-weather input uses *_previous_day1. For every valid target time,
this is the weather value predicted exactly 24 hours before that valid time.

For a decision at 08:00:
  09:00 target -> forecast made 23 h before the decision
  ...
  next-day 08:00 target -> forecast made at the decision time

Thus all future-weather features are available no later than the decision time.
The 24 forecast values are fixed-lead values and do not necessarily come from
one common model initialization.

The EEA AQ collection, station ranking, ERA5 history, cache layout and final
tensor shapes are kept from the earlier pipeline.

Missing-data policy
-------------------
- PM2.5 targets are never interpolated.
- Missing target hours are retained using y_mask for masked loss/evaluation.
- Historical inputs only interpolate short internal gaps (default <=2 h).
- Longer gaps stay NaN and are accompanied by X_hist_mask.
- Missing future-weather entries stay NaN with X_weather_fc_mask.
- Stations are not discarded merely because NO2/O3/PM10 is entirely missing.
- EEA measurements with Validity != 1 are discarded at ingestion and therefore
  become missing values rather than being used as observations.
- Negative pollutant concentrations are discarded.
- No arbitrary absolute upper clipping is applied.
- Gross PM2.5/PM10 inconsistencies are flagged conservatively: by default,
  PM2.5 must be >=50 ug/m3, >1.5x PM10, and >PM10+20 ug/m3.
  Flagged PM2.5 values become NaN; they are never clipped or fabricated.
- Stations with missing PM10 are not penalized by this cross-pollutant rule.
"""

from __future__ import annotations

import argparse
import html
import io
import json
import re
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

EEA_STATION_LAYER_QUERY = (
    "https://air.discomap.eea.europa.eu/arcgis/rest/services/"
    "AirQuality/AirQualityDownloadServiceEUMonitoringStations/"
    "MapServer/0/query"
)
EEA_METADATA_URL = (
    "https://discomap.eea.europa.eu/App/AQViewer/download"
    "?fqn=Airquality_Dissem.b2g.measurements&f=csv"
)

OM_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OM_PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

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


def request_with_retry(method, url, retries=12, timeout=180, **kwargs):
    """
    Retry transient failures.

    For HTTP 429:
      - respect Retry-After when supplied
      - otherwise use long backoff suitable for unattended collection

    Deterministic 4xx responses other than 429 fail immediately.
    """
    last = None

    rate_limit_waits = [
        15, 30, 60, 120, 180, 300,
        300, 300, 300, 300, 300, 300,
    ]

    for i in range(retries):
        try:
            r = requests.request(
                method,
                url,
                timeout=timeout,
                **kwargs,
            )

            if r.status_code == 429:
                last = requests.HTTPError(
                    f"429 Too Many Requests for {r.url}"
                )

                retry_after = r.headers.get("Retry-After")

                try:
                    wait = (
                        float(retry_after)
                        if retry_after is not None
                        else 0.0
                    )
                except (TypeError, ValueError):
                    wait = 0.0

                if wait <= 0:
                    wait = rate_limit_waits[
                        min(i, len(rate_limit_waits) - 1)
                    ]

                warn(
                    f"{method} {url} rate limited (429); "
                    f"retry {i + 1}/{retries} in {wait:.0f}s"
                )

                time.sleep(wait)
                continue

            if 400 <= r.status_code < 500:
                body = r.text[:1000]
                raise RuntimeError(
                    f"{method} {url} -> "
                    f"HTTP {r.status_code}; body={body}"
                )

            r.raise_for_status()
            return r

        except RuntimeError:
            raise

        except (
            requests.Timeout,
            requests.ConnectionError,
            requests.HTTPError,
        ) as exc:
            last = exc

            wait = min(60, 2 ** i)

            warn(
                f"{method} {url} failed: {exc}; "
                f"retry {i + 1}/{retries} in {wait}s"
            )

            time.sleep(wait)

    raise RuntimeError(
        f"Request failed after {retries} attempts: {last}"
    )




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


def _dedupe_urls(urls):
    out = []
    seen = set()
    for u in urls:
        u = str(u)
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _station_service_parquet_urls_from_popup(popup_html: str):
    """Extract direct validated/E1a parquet URLs from ArcGIS PopupInfo."""
    if not popup_html:
        return []

    s = html.unescape(str(popup_html))
    pattern = r"https://[^\\s\"'<>]+?\\.parquet"
    urls = re.findall(pattern, s, flags=re.IGNORECASE)
    return _dedupe_urls(urls)


def get_station_service_e1a_urls(
    country: str,
    station_ids,
    pollutants=None,
):
    """
    Resolve direct validated/E1a parquet URLs from EEA's station service.

    Used as a supplement to /ParquetFile/urls when that endpoint omits
    historical files that are nevertheless available from the station portal.
    """
    station_ids = [str(s) for s in station_ids]
    pollutants = pollutants or AQ_REQUESTED

    name_to_species = {
        "PM2.5": "pm2_5",
        "PM10": "pm10",
        "NO2": "no2",
        "O3": "o3",
    }

    wanted_codes = set()
    for name in pollutants:
        species = name_to_species.get(str(name))
        if species is not None:
            wanted_codes.update(SPECIES_TO_EEA_CODES[species])

    urls = []

    for sid in station_ids:
        sid_sql = sid.replace("'", "''")
        country_sql = str(country).replace("'", "''")

        params = {
            "where": (
                f"CountryCode = '{country_sql}' AND "
                f"AirQualityStationEoICode = '{sid_sql}'"
            ),
            "outFields": (
                "AirQualityStationEoICode,"
                "AQStationName,"
                "PopupInfo"
            ),
            "returnGeometry": "false",
            "f": "json",
        }

        try:
            r = request_with_retry(
                "GET",
                EEA_STATION_LAYER_QUERY,
                params=params,
                timeout=120,
            )
            js = r.json()

            if "error" in js:
                warn(f"EEA station service error for {sid}: {js['error']}")
                continue

            features = js.get("features", [])
            if not features:
                warn(f"EEA station service returned no feature for {country}/{sid}")
                continue

            sid_urls = []
            for feat in features:
                attrs = feat.get("attributes", {}) or {}
                popup = attrs.get("PopupInfo") or ""
                sid_urls.extend(
                    _station_service_parquet_urls_from_popup(popup)
                )

            sid_urls = _dedupe_urls(sid_urls)

            if wanted_codes:
                sid_urls = [
                    u for u in sid_urls
                    if pollutant_code_from_samplingpoint(
                        Path(url_filename(u)).stem
                    ) in wanted_codes
                ]

            if sid_urls:
                log(
                    f"EEA station-service E1a fallback {sid}: "
                    f"{len(sid_urls)} requested-pollutant files"
                )
                urls.extend(sid_urls)
            else:
                warn(
                    f"EEA station service has no requested-pollutant "
                    f"E1a parquet URL for {sid}"
                )

        except Exception as exc:
            warn(f"EEA station-service lookup failed for {sid}: {exc}")

    return _dedupe_urls(urls)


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

def eea_payload(country, start, end, pollutants=None, dataset=1):
    """
    Build an EEA Air Quality download payload.

    dataset=1: up-to-date / unverified stream (E2a)
    dataset=2: verified historical stream (E1a)

    Long time ranges should normally query BOTH datasets.  The AQ collection
    stage below merges them and gives dataset=2 priority whenever both contain
    the same station/species/hour.
    """
    return {
        "countries": [country],
        "cities": [],
        "pollutants": pollutants or AQ_REQUESTED,
        "dataset": int(dataset),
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
    """
    Read EEA parquet files and retain provenance of the EEA dataset.

    ``files`` may contain either plain Paths (treated as dataset=1 for backward
    compatibility) or ``(Path, dataset_id)`` tuples.  Dataset provenance is
    carried into the returned rows so verified historical data can be preferred
    over up-to-date data at overlapping timestamps.
    """
    chunks = []

    entries = []
    for item in files:
        if isinstance(item, tuple) and len(item) == 2:
            p, source_dataset = item
            p = Path(p)
            source_dataset = int(source_dataset)
        else:
            p = Path(item)
            source_dataset = 1
        entries.append((p, source_dataset))

    for p, source_dataset in tqdm(entries, desc="Read EEA parquet"):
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
        validity_col = find_col(df, ["Validity"], required=False)
        verification_col = find_col(df, ["Verification"], required=False)
        unit_col = find_col(df, ["Unit"], required=False)

        if sp is None or pol is None or val is None or (st is None and en is None):
            continue

        tcol = en or st
        x = pd.DataFrame({
            "samplingpoint": df[sp].map(normalize_samplingpoint_id),
            "timestamp": pd.to_datetime(df[tcol], utc=True, errors="coerce"),
            "species": df[pol].map(canonical_species_from_code),
            "value": pd.to_numeric(df[val], errors="coerce"),
        })

        if validity_col is not None:
            x["validity"] = pd.to_numeric(df[validity_col], errors="coerce")
        else:
            x["validity"] = np.nan

        if verification_col is not None:
            x["verification"] = pd.to_numeric(df[verification_col], errors="coerce")
        else:
            x["verification"] = np.nan

        if unit_col is not None:
            x["unit"] = df[unit_col].astype(str)
        else:
            x["unit"] = None

        # Explicit source provenance.  Dataset 2 (verified/E1a) receives a
        # higher priority than dataset 1 (up-to-date/E2a) for overlaps.
        x["source_dataset"] = source_dataset
        x["source_priority"] = 2 if source_dataset == 2 else 1

        x = x.dropna(subset=["timestamp", "species", "value"])
        x = x[(x["timestamp"] >= start) & (x["timestamp"] <= end)]

        # EEA QC: keep only records explicitly marked Validity == 1 when the
        # validity field is present. Invalid/unknown records become missing by
        # being dropped here; they are NOT replaced or clipped.
        if validity_col is not None:
            before = len(x)
            x = x[x["validity"] == 1].copy()
            removed = before - len(x)
            if removed:
                log(
                    f"{p.name} [dataset={source_dataset}]: "
                    f"dropped {removed:,} rows with Validity != 1"
                )

        # Basic physical sanity: negative concentrations are invalid. Do NOT
        # impose an arbitrary upper cutoff here; suspicious high but validity=1
        # values remain for later plausibility QC.
        x = x[x["value"] >= 0]

        if not x.empty:
            chunks.append(x)

    if not chunks:
        raise RuntimeError(
            "No usable EEA measurements in requested date range from "
            "dataset=1 or dataset=2."
        )

    out = pd.concat(chunks, ignore_index=True)

    if "validity" in out.columns:
        valid_counts = out["validity"].value_counts(dropna=False).to_dict()
        log(f"EEA retained validity counts: {valid_counts}")

    source_counts = out["source_dataset"].value_counts().sort_index().to_dict()
    log(f"EEA retained rows by dataset: {source_counts}")

    return out


def to_station_hourly(
    meas,
    metadata,
    pm25_pm10_ratio_max=1.5,
    pm25_pm10_margin=20.0,
    pm25_ratio_rule_min=50.0,
    apply_cross_pollutant_qc=True,
    qc_flags_out: Optional[Path] = None,
):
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

    # When verified historical (dataset=2 / E1a) and up-to-date
    # (dataset=1 / E2a) measurements overlap, prefer the verified source.
    # If several measurements remain at the same priority (for example several
    # sampling points mapped to one station), preserve the previous behaviour
    # and average those values.
    if "source_priority" in x.columns:
        keys = ["station_id", "timestamp", "species"]
        best_priority = x.groupby(keys)["source_priority"].transform("max")
        overlap_rows_before = len(x)
        x = x[x["source_priority"] == best_priority].copy()
        removed_lower_priority = overlap_rows_before - len(x)
        if removed_lower_priority:
            log(
                f"EEA overlap resolution: discarded {removed_lower_priority:,} "
                f"lower-priority E2a rows where verified E1a rows exist"
            )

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

    if apply_cross_pollutant_qc:
        wide, qc_flags = apply_pollutant_plausibility_qc(
            wide,
            pm25_pm10_ratio_max=pm25_pm10_ratio_max,
            pm25_pm10_margin=pm25_pm10_margin,
            pm25_ratio_rule_min=pm25_ratio_rule_min,
        )
        if not qc_flags.empty:
            log(
                f"PM2.5/PM10 plausibility QC: flagged "
                f"{len(qc_flags):,} PM2.5 station-hours"
            )
            if qc_flags_out is not None:
                qc_flags_out.parent.mkdir(parents=True, exist_ok=True)
                qc_flags.to_csv(qc_flags_out, index=False)

    sm = metadata.groupby("station_id", as_index=False).last()
    keep = [c for c in [
        "station_id", "lat", "lon",
        "station_type", "area_type", "station_name",
    ] if c in sm.columns]

    return wide.merge(sm[keep], on="station_id", how="left")


def apply_pollutant_plausibility_qc(
    wide: pd.DataFrame,
    pm25_pm10_ratio_max: float,
    pm25_pm10_margin: float,
    pm25_ratio_rule_min: float,
):
    """
    Conservative cross-pollutant QC for PM2.5.

    Rationale:
    PM2.5 mass is physically a subset of PM10 mass, but independent instruments
    can disagree slightly. Therefore we do NOT require PM2.5 <= PM10 exactly.

    A PM2.5 observation is flagged only when ALL of the following are true:
      1) PM2.5 and PM10 are both present;
      2) PM2.5 >= pm25_ratio_rule_min;
      3) PM2.5 > pm25_pm10_ratio_max * PM10;
      4) PM2.5 > PM10 + pm25_pm10_margin.

    Default values:
      ratio_max = 1.5
      margin    = 20 ug/m3
      min PM2.5 = 50 ug/m3

    This catches gross inconsistencies such as PM2.5=5515 with PM10=23, while
    retaining ordinary small instrument disagreements.

    Flagged PM2.5 values are set to NaN. Nothing is clipped or replaced.
    Stations without PM10 are unaffected by this rule.
    """
    out = wide.copy()

    if "pm2_5" not in out.columns or "pm10" not in out.columns:
        return out, pd.DataFrame()

    pm25 = pd.to_numeric(out["pm2_5"], errors="coerce")
    pm10 = pd.to_numeric(out["pm10"], errors="coerce")

    both = pm25.notna() & pm10.notna()
    bad = (
        both
        & (pm25 >= float(pm25_ratio_rule_min))
        & (pm25 > float(pm25_pm10_ratio_max) * pm10)
        & (pm25 > pm10 + float(pm25_pm10_margin))
    )

    flags = out.loc[
        bad,
        [c for c in ["station_id", "timestamp", "pm2_5", "pm10"] if c in out.columns]
    ].copy()

    if not flags.empty:
        flags["pm25_pm10_ratio"] = (
            pd.to_numeric(flags["pm2_5"], errors="coerce")
            / pd.to_numeric(flags["pm10"], errors="coerce")
        )
        flags["qc_reason"] = (
            "PM2.5 grossly inconsistent with simultaneous PM10"
        )

    out.loc[bad, "pm2_5"] = np.nan
    return out, flags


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

    # Query BOTH EEA AQ data streams:
    #   dataset=2 -> verified historical data (E1a)
    #   dataset=1 -> up-to-date/unverified data (E2a)
    #
    # This is important for countries such as Germany, where dataset=1 may only
    # contain the current reporting year while the previous year is in dataset=2.
    all_urls_e2a = get_eea_parquet_urls(
        eea_payload(
            args.country,
            data_start,
            data_end,
            AQ_REQUESTED,
            dataset=1,
        )
    )
    all_urls_e1a = get_eea_parquet_urls(
        eea_payload(
            args.country,
            data_start,
            data_end,
            AQ_REQUESTED,
            dataset=2,
        )
    )

    log(
        f"EEA URL list: E1a/verified={len(all_urls_e1a)} files, "
        f"E2a/UTD={len(all_urls_e2a)} files, "
        f"combined={len(all_urls_e1a) + len(all_urls_e2a)}"
    )

    # Phase 1: query PM2.5 directly from each EEA dataset.  Do not infer the
    # pollutant from filenames; filename conventions differ by country.
    pm25_urls_e2a = get_eea_parquet_urls(
        eea_payload(
            args.country,
            data_start,
            data_end,
            ["PM2.5"],
            dataset=1,
        )
    )
    pm25_urls_e1a = get_eea_parquet_urls(
        eea_payload(
            args.country,
            data_start,
            data_end,
            ["PM2.5"],
            dataset=2,
        )
    )

    station_service_e1a_urls = []
    station_service_pm25_urls = []

    if args.station_id:
        station_service_e1a_urls = get_station_service_e1a_urls(
            args.country,
            args.station_id,
            AQ_REQUESTED,
        )
        station_service_pm25_urls = [
            u for u in station_service_e1a_urls
            if pollutant_code_from_samplingpoint(
                Path(url_filename(u)).stem
            ) in SPECIES_TO_EEA_CODES["pm2_5"]
        ]

        before_all = len(all_urls_e1a)
        before_pm25 = len(pm25_urls_e1a)

        all_urls_e1a = _dedupe_urls(
            list(all_urls_e1a) + station_service_e1a_urls
        )
        pm25_urls_e1a = _dedupe_urls(
            list(pm25_urls_e1a) + station_service_pm25_urls
        )

        log(
            "Station-service E1a supplement: "
            f"all pollutants +{len(all_urls_e1a) - before_all}, "
            f"PM2.5 +{len(pm25_urls_e1a) - before_pm25}"
        )

    log(
        f"Phase 1 PM2.5 URLs: E1a/verified={len(pm25_urls_e1a)}, "
        f"E2a/UTD={len(pm25_urls_e2a)}, "
        f"combined={len(pm25_urls_e1a) + len(pm25_urls_e2a)}"
    )

    if pm25_urls_e1a:
        log("Verified/E1a PM2.5 URL examples:")
        for u in pm25_urls_e1a[:3]:
            print(f"  {url_filename(u)}")
    if pm25_urls_e2a:
        log("UTD/E2a PM2.5 URL examples:")
        for u in pm25_urls_e2a[:3]:
            print(f"  {url_filename(u)}")

    if not pm25_urls_e1a and not pm25_urls_e2a:
        raise RuntimeError(
            f"EEA returned zero PM2.5 files for country={args.country} "
            f"from both verified (dataset=2) and UTD (dataset=1) streams."
        )

    # Reuse the old dataset=1 cache layout so previously downloaded UTD files do
    # not need to be downloaded again.  Verified files live in a separate
    # subdirectory to avoid filename collisions between E1a and E2a.
    eea_raw_dir = cache / "eea" / "parquet" / args.country
    eea_verified_dir = eea_raw_dir / "dataset2_verified"

    pm25_files_e2a = download_eea_parquets_parallel(
        pm25_urls_e2a, eea_raw_dir, args.eea_workers
    )
    pm25_files_e1a = download_eea_parquets_parallel(
        pm25_urls_e1a, eea_verified_dir, args.eea_workers
    )

    pm25_file_entries = (
        [(p, 1) for p in pm25_files_e2a]
        + [(p, 2) for p in pm25_files_e1a]
    )

    pm25_meas = read_eea_measurements(
        pm25_file_entries, data_start, data_end
    )
    pm25_hourly = to_station_hourly(
        pm25_meas,
        metadata,
        apply_cross_pollutant_qc=False,
    )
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

    # Phase 2: download all requested pollutants, from both EEA datasets, only
    # for sampling points belonging to the selected stations.
    selected_sps = select_station_samplingpoints(metadata, selected)
    selected_urls_e2a = [
        u for u in all_urls_e2a
        if url_samplingpoint_id(u) in selected_sps
    ]
    selected_urls_e1a = [
        u for u in all_urls_e1a
        if url_samplingpoint_id(u) in selected_sps
    ]

    if station_service_e1a_urls:
        selected_ids = set(selected["station_id"].astype(str))
        direct_selected = []

        for u in station_service_e1a_urls:
            name = Path(url_filename(u)).stem
            m = re.match(r"^SPO-([^_]+)_", name, flags=re.IGNORECASE)
            sid_from_name = m.group(1) if m else None

            if sid_from_name in selected_ids:
                direct_selected.append(u)

        selected_urls_e1a = _dedupe_urls(
            list(selected_urls_e1a) + direct_selected
        )

    log(
        f"Phase 2: E1a/verified={len(selected_urls_e1a)} files, "
        f"E2a/UTD={len(selected_urls_e2a)} files for "
        f"{len(selected)} selected stations"
    )

    selected_files_e2a = download_eea_parquets_parallel(
        selected_urls_e2a, eea_raw_dir, args.eea_workers
    )
    selected_files_e1a = download_eea_parquets_parallel(
        selected_urls_e1a, eea_verified_dir, args.eea_workers
    )

    selected_file_entries = (
        [(p, 1) for p in selected_files_e2a]
        + [(p, 2) for p in selected_files_e1a]
    )

    measurements = read_eea_measurements(
        selected_file_entries, data_start, data_end
    )
    aq_all = to_station_hourly(
        measurements,
        metadata,
        pm25_pm10_ratio_max=args.pm25_pm10_ratio_max,
        pm25_pm10_margin=args.pm25_pm10_margin,
        pm25_ratio_rule_min=args.pm25_ratio_rule_min,
        apply_cross_pollutant_qc=not args.disable_pm25_pm10_qc,
        qc_flags_out=processed / "pm25_pm10_qc_flags.csv",
    )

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
        "eea_sources": {
            "dataset_1": "up-to-date / E2a / unverified",
            "dataset_2": "verified historical / E1a",
            "overlap_policy": (
                "prefer dataset=2 verified rows when both datasets contain "
                "the same station/species/hour"
            ),
            "pm25_url_counts": {
                "dataset_1": len(pm25_urls_e2a),
                "dataset_2": len(pm25_urls_e1a),
            },
            "all_pollutant_url_counts": {
                "dataset_1": len(all_urls_e2a),
                "dataset_2": len(all_urls_e1a),
            },
            "station_service_e1a_supplement": {
                "enabled": bool(args.station_id),
                "resolved_all_pollutant_urls": len(
                    station_service_e1a_urls
                ),
                "resolved_pm25_urls": len(
                    station_service_pm25_urls
                ),
                "endpoint": EEA_STATION_LAYER_QUERY,
            },
        },
        "eea_quality_control": {
            "validity_policy": "keep only Validity == 1 when field is present",
            "negative_values": "dropped",
            "upper_value_cutoff": None,
            "pm25_pm10_plausibility_qc": {
                "enabled": not args.disable_pm25_pm10_qc,
                "ratio_max": args.pm25_pm10_ratio_max,
                "margin_ug_m3": args.pm25_pm10_margin,
                "minimum_pm25_for_rule_ug_m3": args.pm25_ratio_rule_min,
                "action": "set flagged PM2.5 to NaN; do not clip or replace",
            },
            "note": (
                "No arbitrary absolute PM2.5 upper cutoff is applied. "
                "Cross-pollutant QC only removes gross PM2.5/PM10 inconsistencies."
            ),
        },
    }
    (processed / "aq_manifest.json").write_text(json.dumps(manifest, indent=2))

    log("Selected stations:")
    print(selected.to_string(index=False))
    log(f"Clean AQ cache: {clean_file}")
    return selected, clean_file


# =============================================================================
# ERA5 weather history, parallel across stations
# =============================================================================

def _era5_cache_path(cache_dir, sid, start_date, end_date):
    return cache_dir / f"{safe_station_id(sid)}_{start_date}_{end_date}.parquet"


def _parse_era5_location(obj, sid):
    if not isinstance(obj, dict) or "hourly" not in obj:
        raise RuntimeError(
            f"ERA5 response for station {sid} has no hourly data: "
            f"{str(obj)[:500]}"
        )

    df = pd.DataFrame(obj["hourly"])
    if "time" not in df.columns:
        raise RuntimeError(f"ERA5 response for station {sid} has no time column.")

    df["timestamp"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.drop(columns=["time"])
    df = add_wind_uv(
        df,
        "wind_speed_10m",
        "wind_direction_10m",
        "wind_u_10m",
        "wind_v_10m",
    )
    return df


def collect_era5_batched(
    selected,
    data_start,
    data_end,
    cache_dir,
    batch_size=20,
    pause_seconds=2.0,
):
    """
    Download ERA5 history for multiple station coordinates per Open-Meteo request.

    Important properties:
    - Existing per-station parquet files are reused, so interrupted runs resume.
    - Only stations missing from cache are requested.
    - Missing stations are grouped into batches instead of one HTTP request/station.
    - Each returned location is still saved as the same per-station parquet file
      used by the rest of the pipeline.
    - A short pause between batches reduces Open-Meteo 429 rate limiting.
    """
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    selected = selected.reset_index(drop=True)
    start_date = data_start.date().isoformat()
    end_date = data_end.date().isoformat()

    results = {}
    missing_rows = []

    for _, row in selected.iterrows():
        sid = str(row["station_id"])
        out = _era5_cache_path(cache_dir, sid, start_date, end_date)

        if out.exists() and out.stat().st_size > 0:
            results[sid] = out
        else:
            missing_rows.append(row)

    log(
        f"ERA5 cache: {len(results)}/{len(selected)} stations already available; "
        f"{len(missing_rows)} need download"
    )

    if not missing_rows:
        return results

    batch_size = max(1, int(batch_size))
    pause_seconds = max(0.0, float(pause_seconds))
    batches = [
        missing_rows[i:i + batch_size]
        for i in range(0, len(missing_rows), batch_size)
    ]

    log(
        f"ERA5 batched download: {len(missing_rows)} missing stations, "
        f"batch_size={batch_size}, requests={len(batches)}"
    )

    for batch_i, batch in enumerate(tqdm(batches, desc="ERA5 batches"), start=1):
        station_ids = [str(row["station_id"]) for row in batch]

        # Open-Meteo supports multiple locations by passing comma-separated
        # latitude/longitude lists. Response order follows request order.
        lat = ",".join(f"{float(row['lat']):.6f}" for row in batch)
        lon = ",".join(f"{float(row['lon']):.6f}" for row in batch)

        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
            "hourly": ",".join(WEATHER_VARS),
            "timezone": "UTC",
            "models": "era5",
        }

        r = request_with_retry(
            "GET",
            OM_ARCHIVE_URL,
            params=params,
            timeout=300,
        )
        js = r.json()

        # Single-location requests return one object; multi-location requests
        # return a list of objects.
        if isinstance(js, dict):
            js = [js]

        if not isinstance(js, list):
            raise RuntimeError(
                f"ERA5 batch {batch_i}: expected list response, got "
                f"{type(js).__name__}"
            )

        if len(js) != len(batch):
            raise RuntimeError(
                f"ERA5 batch {batch_i}: expected {len(batch)} locations, "
                f"got {len(js)}"
            )

        for sid, obj in zip(station_ids, js):
            df = _parse_era5_location(obj, sid)

            out = _era5_cache_path(cache_dir, sid, start_date, end_date)
            tmp = out.with_suffix(out.suffix + ".part")
            df.to_parquet(tmp, index=False)
            tmp.replace(out)
            results[sid] = out

        if batch_i < len(batches) and pause_seconds > 0:
            time.sleep(pause_seconds)

    missing_after = [
        str(row["station_id"])
        for _, row in selected.iterrows()
        if str(row["station_id"]) not in results
    ]
    if missing_after:
        raise RuntimeError(
            f"ERA5 collection incomplete; missing stations: {missing_after}"
        )

    return results


# =============================================================================
# Open-Meteo Previous Runs
# =============================================================================

def previous_hourly_names(previous_day: int):
    previous_day = int(previous_day)
    if previous_day < 1 or previous_day > 7:
        raise ValueError("--previous-day must be in 1..7")
    suffix = f"_previous_day{previous_day}"
    return [v + suffix for v in WEATHER_VARS]


def previous_cache_name(country, start_date, end_date, previous_day, model, station_ids):
    import hashlib
    station_key = ",".join(sorted(map(str, station_ids)))
    station_hash = hashlib.sha1(station_key.encode()).hexdigest()[:10]
    model_safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", model or "best_match")
    return (
        f"{country}_{start_date}_{end_date}_pd{int(previous_day)}_"
        f"{model_safe}_{station_hash}.pkl"
    )


def request_previous_runs_json(params, retries=12):
    session = requests.Session()
    session.headers.update({"User-Agent": "pm25-forecast-dataset/previous-runs-1.0"})
    last = None

    for attempt in range(retries):
        try:
            r = session.get(
                OM_PREVIOUS_RUNS_URL,
                params=params,
                timeout=(15, 180),
            )

            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")

                try:
                    wait = float(retry_after) if retry_after else 0.0
                except (TypeError, ValueError):
                    wait = 0.0

                if wait <= 0:
                    waits = [
                        15, 30, 60, 120, 180, 300,
                        300, 300, 300, 300, 300, 300,
                    ]
                    wait = waits[min(attempt, len(waits) - 1)]

                warn(
                    f"Previous Runs rate limited (429); "
                    f"retry {attempt + 1}/{retries} in {wait:.0f}s"
                )

                time.sleep(wait)
                continue

            if 400 <= r.status_code < 500:
                raise RuntimeError(
                    f"Previous Runs -> HTTP {r.status_code}; body={r.text[:1500]}"
                )

            r.raise_for_status()
            try:
                return r.json()
            except ValueError as exc:
                last = exc
                wait = min(20.0, 2.0 * (2 ** attempt))
                warn(
                    f"Previous Runs returned invalid JSON "
                    f"({len(r.content)} bytes); retrying in {wait:.1f}s"
                )
                time.sleep(wait)

        except RuntimeError:
            raise
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            last = exc
            wait = min(30.0, 2.0 * (2 ** attempt))
            warn(f"Previous Runs request failed: {exc}; retrying in {wait:.1f}s")
            time.sleep(wait)

    raise RuntimeError(f"Previous Runs failed after {retries} attempts: {last}")


def parse_previous_response(js, station_ids, previous_day):
    if isinstance(js, dict):
        js = [js]

    if len(js) != len(station_ids):
        raise RuntimeError(
            f"Expected {len(station_ids)} locations, got {len(js)}."
        )

    suffix = f"_previous_day{int(previous_day)}"
    expected_raw = previous_hourly_names(previous_day)
    out = {}

    for sid, obj in zip(station_ids, js):
        if "hourly" not in obj:
            raise RuntimeError(f"No hourly data for station {sid}: {obj}")

        df = pd.DataFrame(obj["hourly"])
        if "time" not in df.columns:
            raise RuntimeError(f"No time column for station {sid}")

        missing = [c for c in expected_raw if c not in df.columns]
        if missing:
            raise RuntimeError(
                f"Station {sid}: missing Previous Runs columns {missing}; "
                f"available={list(df.columns)}"
            )

        df["timestamp"] = pd.to_datetime(df["time"], utc=True, errors="coerce")

        df = add_wind_uv(
            df,
            "wind_speed_10m" + suffix,
            "wind_direction_10m" + suffix,
            "wind_u_10m_fc",
            "wind_v_10m_fc",
        )

        df = df.rename(columns={
            "temperature_2m" + suffix: "temperature_2m_fc",
            "relative_humidity_2m" + suffix: "relative_humidity_2m_fc",
            "pressure_msl" + suffix: "pressure_msl_fc",
            "precipitation" + suffix: "precipitation_fc",
        })

        out[sid] = df[["timestamp"] + FC_FEATURES].copy()

    return out


def iter_date_chunks(start_date, end_date, chunk_days):
    cur = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    chunk_days = max(1, int(chunk_days))

    while cur <= end:
        stop = min(cur + pd.Timedelta(days=chunk_days - 1), end)
        yield cur.date().isoformat(), stop.date().isoformat()
        cur = stop + pd.Timedelta(days=1)


def collect_previous_runs(
    selected,
    country,
    start,
    end,
    horizon,
    previous_day,
    forecast_model,
    cache_dir,
    chunk_days,
):
    station_ids = selected["station_id"].astype(str).tolist()
    lat = ",".join(f"{float(x):.6f}" for x in selected["lat"])
    lon = ",".join(f"{float(x):.6f}" for x in selected["lon"])

    # Need forecast values through the final target hour.
    req_start = start.floor("D")
    req_end = (end + pd.Timedelta(hours=horizon + 1)).ceil("D")

    cache_dir.mkdir(parents=True, exist_ok=True)
    by_station = {sid: [] for sid in station_ids}
    chunks = list(iter_date_chunks(req_start, req_end, chunk_days))

    for chunk_start, chunk_end in tqdm(chunks, desc="Previous Runs chunks"):
        cache_file = cache_dir / previous_cache_name(
            country, chunk_start, chunk_end, previous_day,
            forecast_model, station_ids,
        )

        parsed = None
        if cache_file.exists() and cache_file.stat().st_size > 0:
            try:
                obj = pd.read_pickle(cache_file)
                if isinstance(obj, dict) and all(sid in obj for sid in station_ids):
                    parsed = {sid: obj[sid] for sid in station_ids}
            except Exception as exc:
                warn(f"Ignoring bad cache {cache_file.name}: {exc}")

        if parsed is None:
            params = {
                "latitude": lat,
                "longitude": lon,
                "start_date": chunk_start,
                "end_date": chunk_end,
                "hourly": ",".join(previous_hourly_names(previous_day)),
                "timezone": "UTC",
                "temporal_resolution": "hourly_1",
            }
            if forecast_model and forecast_model != "best_match":
                params["models"] = forecast_model

            js = request_previous_runs_json(params)
            parsed = parse_previous_response(js, station_ids, previous_day)
            pd.to_pickle(parsed, cache_file)

        for sid in station_ids:
            by_station[sid].append(parsed[sid])

    out = {}
    for sid, parts in by_station.items():
        if not parts:
            out[sid] = pd.DataFrame(columns=["timestamp"] + FC_FEATURES)
        else:
            out[sid] = (
                pd.concat(parts, ignore_index=True)
                .drop_duplicates("timestamp", keep="last")
                .sort_values("timestamp")
                .reset_index(drop=True)
            )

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

    # Historical weather input: batched ERA5 requests.
    # Existing station files are reused, so interrupted/rate-limited runs resume.
    era5_paths = collect_era5_batched(
        selected,
        data_start,
        data_end,
        cache / "era5",
        batch_size=args.era5_batch_size,
        pause_seconds=args.era5_batch_pause,
    )

    (processed / "era5_manifest.json").write_text(
        json.dumps({k: str(v.resolve()) for k, v in era5_paths.items()}, indent=2)
    )

    # Future weather: fixed-lead Previous Runs.
    fc_by_station = collect_previous_runs(
        selected=selected,
        country=args.country,
        start=start,
        end=end,
        horizon=args.horizon_hours,
        previous_day=args.previous_day,
        forecast_model=args.forecast_model,
        cache_dir=cache / "previous_runs" / args.country,
        chunk_days=args.previous_runs_chunk_days,
    )

    fc_dir = cache / "clean" / "previous_runs_forecast"
    fc_dir.mkdir(parents=True, exist_ok=True)

    manifest = {}
    for sid, df in fc_by_station.items():
        p = fc_dir / (
            f"{safe_station_id(sid)}_{start.date()}_{end.date()}_"
            f"pd{args.previous_day}.parquet"
        )
        df.to_parquet(p, index=False)
        manifest[sid] = str(p.resolve())

    (processed / "previous_runs_manifest.json").write_text(
        json.dumps(manifest, indent=2)
    )

    (processed / "previous_runs_metadata.json").write_text(
        json.dumps({
            "source": "Open-Meteo Previous Runs API",
            "previous_day": int(args.previous_day),
            "fixed_lead_hours": int(args.previous_day) * 24,
            "forecast_model": args.forecast_model,
            "chunk_days": int(args.previous_runs_chunk_days),
        }, indent=2)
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


def _interpolate_short_gaps(df: pd.DataFrame, limit_hours: int):
    """
    Interpolate only short internal gaps.

    Important:
    - limit_area='inside' prevents filling leading/trailing blocks.
    - limit=limit_hours prevents filling arbitrarily long gaps.
    - The returned observed mask refers to the ORIGINAL data before interpolation.
    """
    observed_mask = df.notna().to_numpy(np.float32)

    if limit_hours <= 0:
        return df.copy(), observed_mask

    out = df.interpolate(
        method="linear",
        axis=0,
        limit=int(limit_hours),
        limit_area="inside",
    )
    return out, observed_mask


def make_samples_for_station(
    sid,
    hourly,
    forecasts,
    start,
    end,
    history_hours,
    horizon,
    decision_hour,
    short_gap_interp_hours,
):
    """
    Keep as much real data as possible.

    Historical inputs:
      - Small internal gaps may be interpolated (default <=2 h).
      - Long gaps and completely missing features remain NaN.
      - A history observation mask is stored so the training code knows which
        values were actually observed vs missing/imputed.

    Future weather inputs:
      - Missing values are NOT invented.
      - They remain NaN and are accompanied by a forecast mask.

    PM2.5 targets:
      - Missing target hours remain NaN.
      - A target mask tells the loss/evaluation which hours are valid.
      - A sample is discarded only if ALL target hours are missing.

    This means stations without NO2/O3/PM10 can still contribute samples.
    """
    Xh, Xh_mask = [], []
    Xf, Xf_mask = [], []
    ys, y_masks = [], []
    t0s, target_starts, rows = [], [], []

    if forecasts.empty or "timestamp" not in forecasts.columns:
        return (
            Xh, Xh_mask, Xf, Xf_mask, ys, y_masks,
            t0s, target_starts, rows
        )

    fc_indexed = (
        forecasts
        .drop_duplicates("timestamp", keep="last")
        .set_index("timestamp")
        .sort_index()
    )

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

        hist_raw = hourly.reindex(hist_times).reindex(columns=HIST_FEATURES)
        y = hourly.reindex(target_times)["pm2_5"]

        # Keep short interpolation only; long gaps remain NaN.
        hist, hist_observed_mask = _interpolate_short_gaps(
            hist_raw,
            short_gap_interp_hours,
        )

        # Future weather: keep missing values as NaN and provide a mask.
        fc = fc_indexed.reindex(target_times).reindex(columns=FC_FEATURES)
        fc_observed_mask = fc.notna().to_numpy(np.float32)

        # Target: no interpolation. Only discard if the whole 24 h target is missing.
        y_mask = y.notna().to_numpy(np.float32)
        if float(y_mask.sum()) == 0.0:
            continue

        Xh.append(hist.to_numpy(np.float32))
        Xh_mask.append(hist_observed_mask)

        Xf.append(fc.to_numpy(np.float32))
        Xf_mask.append(fc_observed_mask)

        ys.append(y.to_numpy(np.float32))
        y_masks.append(y_mask)

        t0s.append(np.datetime64(t0.tz_localize(None)))
        target_starts.append(np.datetime64(target_times[0].tz_localize(None)))

        hist_total = hist_raw.size
        hist_missing = int(hist_raw.isna().sum().sum())
        fc_total = fc.size
        fc_missing = int(fc.isna().sum().sum())
        target_missing = int(y.isna().sum())

        rows.append({
            "station_id": sid,
            "decision_time_utc": t0.isoformat(),
            "target_start_utc": target_times[0].isoformat(),
            "target_end_utc": target_times[-1].isoformat(),
            "history_missing_fraction_raw": hist_missing / max(1, hist_total),
            "future_weather_missing_fraction": fc_missing / max(1, fc_total),
            "target_valid_hours": int(y_mask.sum()),
            "target_missing_hours": target_missing,
        })

    return (
        Xh, Xh_mask, Xf, Xf_mask, ys, y_masks,
        t0s, target_starts, rows
    )

def build_dataset(args):
    cache = Path(args.cache_dir)
    dataset = Path(args.dataset_dir)
    processed = dataset / "processed"
    processed.mkdir(parents=True, exist_ok=True)

    selected = load_selected(dataset)
    aq_manifest = json.loads((processed / "aq_manifest.json").read_text())
    era5_manifest = json.loads((processed / "era5_manifest.json").read_text())
    fc_manifest = json.loads((processed / "previous_runs_manifest.json").read_text())

    aq_all = pd.read_parquet(aq_manifest["aq_clean_file"])
    aq_all["timestamp"] = pd.to_datetime(aq_all["timestamp"], utc=True)

    start = pd.Timestamp(args.start, tz="UTC")
    end = pd.Timestamp(args.end, tz="UTC") + pd.Timedelta(hours=23)
    data_start = start - pd.Timedelta(hours=args.history_hours + 2)
    data_end = end + pd.Timedelta(hours=args.horizon_hours + 2)

    Xh_all, Xh_mask_all = [], []
    Xf_all, Xf_mask_all = [], []
    y_all, y_mask_all = [], []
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

        (
            Xh, Xh_mask, Xf, Xf_mask, ys, y_masks,
            t0s, ts, rows
        ) = make_samples_for_station(
            sid=sid,
            hourly=hourly,
            forecasts=fc,
            start=start,
            end=end,
            history_hours=args.history_hours,
            horizon=args.horizon_hours,
            decision_hour=args.decision_hour,
            short_gap_interp_hours=args.short_gap_interp_hours,
        )

        if not Xh:
            warn(f"No valid samples for station {sid}")
            continue

        Xh_all.extend(Xh)
        Xh_mask_all.extend(Xh_mask)
        Xf_all.extend(Xf)
        Xf_mask_all.extend(Xf_mask)
        y_all.extend(ys)
        y_mask_all.extend(y_masks)
        t0_all.extend(t0s)
        target_start_all.extend(ts)
        station_idx_all.extend([sid_to_idx[sid]] * len(Xh))
        index_rows.extend(rows)

        log(f"{sid}: {len(Xh):,} valid samples")

    if not Xh_all:
        raise RuntimeError("No valid samples produced.")

    X_hist = np.stack(Xh_all)
    X_hist_mask = np.stack(Xh_mask_all)
    X_weather_fc = np.stack(Xf_all)
    X_weather_fc_mask = np.stack(Xf_mask_all)
    y = np.stack(y_all)
    y_mask = np.stack(y_mask_all)
    station_idx = np.asarray(station_idx_all, np.int32)
    t0 = np.asarray(t0_all)
    target_start = np.asarray(target_start_all)

    np.savez_compressed(
        processed / "samples_all_stations.npz",
        X_hist=X_hist,
        X_hist_mask=X_hist_mask,
        X_weather_fc=X_weather_fc,
        X_weather_fc_mask=X_weather_fc_mask,
        y=y,
        y_mask=y_mask,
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
        "short_gap_interp_hours": args.short_gap_interp_hours,
        "missing_data_policy": {
            "history": (
                "interpolate only short internal gaps; long gaps remain NaN; "
                "X_hist_mask marks originally observed values"
            ),
            "future_weather": (
                "no interpolation; missing values remain NaN; "
                "X_weather_fc_mask marks availability"
            ),
            "target_pm2_5": (
                "no interpolation; missing labels remain NaN; "
                "y_mask is used for masked loss/evaluation"
            ),
            "station_policy": (
                "stations are retained even if entire optional covariates "
                "such as NO2/O3/PM10 are unavailable"
            ),
        },
        "decision_hour_utc": args.decision_hour,
        "previous_day": args.previous_day,
        "sample_frequency": "daily",
        "forecast_model": args.forecast_model,
        "fixed_weather_lead_hours": int(args.previous_day) * 24,
        "target": "next 24 hourly measured PM2.5 values",
        "aq_source": "EEA dataset=2 verified/E1a + dataset=1 UTD/E2a / ParquetFile/urls",
        "aq_quality_control": {
            "validity_policy": "keep only EEA Validity == 1",
            "negative_values": "dropped",
            "upper_cutoff": None,
            "pm25_pm10_plausibility_qc": {
                "enabled": not args.disable_pm25_pm10_qc,
                "ratio_max": args.pm25_pm10_ratio_max,
                "margin_ug_m3": args.pm25_pm10_margin,
                "minimum_pm25_for_rule_ug_m3": args.pm25_ratio_rule_min,
                "action": "flagged PM2.5 -> NaN",
            },
        },
        "weather_history_source": "Open-Meteo ERA5",
        "weather_forecast_source": "Open-Meteo Previous Runs fixed-lead forecasts",
    }
    (processed / "feature_names.json").write_text(
        json.dumps(meta_out, indent=2)
    )

    log(f"X_hist            : {X_hist.shape}")
    log(f"X_hist_mask       : {X_hist_mask.shape}")
    log(f"X_weather_fc      : {X_weather_fc.shape}")
    log(f"X_weather_fc_mask : {X_weather_fc_mask.shape}")
    log(f"y                 : {y.shape}")
    log(f"y_mask            : {y_mask.shape}")
    used_station_count = int(pd.DataFrame(index_rows)["station_id"].nunique())
    log(f"stations used     : {used_station_count}")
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
    p.add_argument(
        "--short-gap-interp-hours",
        type=int,
        default=2,
        help=(
            "Interpolate only internal historical-input gaps up to this many "
            "consecutive hours. Longer gaps remain NaN and are represented by masks."
        ),
    )
    p.add_argument(
        "--max-hist-missing-frac",
        type=float,
        default=1.0,
        help=argparse.SUPPRESS,
    )

    p.add_argument(
        "--pm25-pm10-ratio-max",
        type=float,
        default=1.5,
        help=(
            "Cross-pollutant QC: flag PM2.5 only when it exceeds this multiple "
            "of simultaneous PM10 AND also exceeds the additive margin."
        ),
    )
    p.add_argument(
        "--pm25-pm10-margin",
        type=float,
        default=20.0,
        help=(
            "Cross-pollutant QC additive tolerance in ug/m3. "
            "Default: 20."
        ),
    )
    p.add_argument(
        "--pm25-ratio-rule-min",
        type=float,
        default=50.0,
        help=(
            "Only apply the PM2.5/PM10 consistency rule when PM2.5 is at least "
            "this large, avoiding removal of small low-level disagreements."
        ),
    )
    p.add_argument(
        "--disable-pm25-pm10-qc",
        action="store_true",
        help="Disable the cross-pollutant PM2.5-vs-PM10 plausibility rule.",
    )

    p.add_argument("--station-type", default=None)
    p.add_argument("--area-type", default=None)

    p.add_argument("--eea-workers", type=int, default=8)
    p.add_argument(
        "--era5-workers",
        type=int,
        default=1,
        help=(
            "Deprecated compatibility option. ERA5 is now downloaded in "
            "multi-location batches, so this value is ignored."
        ),
    )
    p.add_argument(
        "--era5-batch-size",
        type=int,
        default=20,
        help=(
            "Number of station coordinates per Open-Meteo ERA5 archive request. "
            "Default: 20."
        ),
    )
    p.add_argument(
        "--era5-batch-pause",
        type=float,
        default=2.0,
        help=(
            "Seconds to wait between ERA5 batch requests to reduce HTTP 429 "
            "rate limiting. Default: 2.0."
        ),
    )
    p.add_argument(
        "--previous-day",
        type=int,
        default=1,
        choices=range(1, 8),
        metavar="N",
        help="Use *_previous_dayN forecasts; default 1 = fixed 24-hour lead.",
    )
    p.add_argument(
        "--previous-runs-chunk-days",
        type=int,
        default=90,
        help="Calendar days per Previous Runs request; default 90.",
    )
    p.add_argument(
        "--forecast-model",
        default="best_match",
        help=(
            "Open-Meteo model identifier. Default: best_match. "
            "Examples: ecmwf_ifs, ecmwf_ifs025."
        ),
    )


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
