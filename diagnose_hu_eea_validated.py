#!/usr/bin/env python3
"""
Diagnose validated EEA/E1a PM2.5 availability for the CURRENT Hungarian stations.

Queries the EEA ArcGIS station download layer:
AirQuality/AirQualityDownloadServiceEUMonitoringStations/MapServer/0

The script:
- queries the exact current HU station IDs,
- saves raw ArcGIS JSON,
- prints/saves PopupInfo,
- extracts links from PopupInfo,
- flags PM2.5-looking and download-looking links.

It does not modify the main pipeline.

Example:
    python diagnose_hu_eea_validated.py --query-all-hu
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests


LAYER_URL = (
    "https://air.discomap.eea.europa.eu/arcgis/rest/services/"
    "AirQuality/AirQualityDownloadServiceEUMonitoringStations/"
    "MapServer/0/query"
)

DEFAULT_STATIONS = [
    "HU0044A",
    "HU0033A",
    "HU0039A",
    "HU0034A",
    "HU0026A",
    "HU0057A",
    "HU0024A",
    "HU0030A",
    "HU0017A",
    "HU0022A",
    "HU0025A",
    "HU0029A",
    "HU0056A",
]


def log(msg: str):
    print(f"[info] {msg}", flush=True)


def warn(msg: str):
    print(f"[warn] {msg}", file=sys.stderr, flush=True)


def request_json(url, params, timeout=120):
    r = requests.get(
        url,
        params=params,
        timeout=timeout,
        headers={"User-Agent": "pm25-forecasting-eea-diagnostic/1.0"},
    )
    r.raise_for_status()
    js = r.json()

    if isinstance(js, dict) and "error" in js:
        raise RuntimeError(
            "ArcGIS error:\n" + json.dumps(js["error"], indent=2)
        )

    return js


def extract_urls(text: str) -> list[str]:
    if not text:
        return []

    text = html.unescape(str(text))
    urls = []

    # href="..." or href='...'
    href_pattern = r'href\s*=\s*["\']([^"\']+)["\']'
    for m in re.finditer(href_pattern, text, flags=re.I):
        urls.append(m.group(1).strip())

    # raw http(s) URLs
    raw_pattern = r'https?://[^\s"\'<>]+'
    for m in re.finditer(raw_pattern, text, flags=re.I):
        urls.append(m.group(0).strip())

    clean = []
    seen = set()

    for u in urls:
        if u.startswith("/"):
            u = urljoin("https://air.discomap.eea.europa.eu", u)

        u = u.rstrip(").,;")

        if u and u not in seen:
            seen.add(u)
            clean.append(u)

    return clean


def html_to_text(s: str) -> str:
    if not s:
        return ""

    s = html.unescape(str(s))
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def query_station(station_id: str):
    safe_sid = station_id.replace("'", "''")
    where = (
        "CountryCode = 'HU' AND "
        f"AirQualityStationEoICode = '{safe_sid}'"
    )

    params = {
        "where": where,
        "outFields": (
            "OBJECTID,"
            "AirQualityStation,"
            "Country,"
            "CountryCode,"
            "AirQualityStationEoICode,"
            "AQStationName,"
            "stationClass,"
            "PopupInfo"
        ),
        "returnGeometry": "false",
        "f": "json",
    }

    return request_json(LAYER_URL, params)


def query_all_hu():
    params = {
        "where": "CountryCode = 'HU'",
        "outFields": (
            "OBJECTID,"
            "AirQualityStation,"
            "Country,"
            "CountryCode,"
            "AirQualityStationEoICode,"
            "AQStationName,"
            "stationClass,"
            "PopupInfo"
        ),
        "returnGeometry": "false",
        "resultRecordCount": 2000,
        "f": "json",
    }

    return request_json(LAYER_URL, params)


def main():
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--station-id",
        action="append",
        default=None,
        help="HU station ID; repeat for multiple stations",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("results/hu_eea_validated_diagnostic"),
    )
    ap.add_argument(
        "--query-all-hu",
        action="store_true",
        help="Also save every Hungarian feature from the station layer.",
    )

    args = ap.parse_args()

    station_ids = args.station_id or DEFAULT_STATIONS

    args.out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = args.out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    link_rows = []

    print("=" * 100)
    print("EEA VALIDATED/E1A HUNGARY DIAGNOSTIC")
    print("=" * 100)
    print(f"Stations requested: {len(station_ids)}")
    print()

    for sid in station_ids:
        log(f"querying {sid}")

        try:
            js = query_station(sid)
        except Exception as exc:
            warn(f"{sid}: query failed: {exc}")
            rows.append({
                "station_id_requested": sid,
                "found": False,
                "error": str(exc),
            })
            continue

        (raw_dir / f"{sid}.json").write_text(
            json.dumps(js, indent=2),
            encoding="utf-8",
        )

        features = js.get("features", [])

        if not features:
            warn(f"{sid}: no ArcGIS feature returned")
            rows.append({
                "station_id_requested": sid,
                "found": False,
                "error": "",
            })
            continue

        log(f"{sid}: {len(features)} feature(s)")

        for feature_i, feat in enumerate(features):
            a = feat.get("attributes", {}) or {}

            popup = a.get("PopupInfo") or ""
            popup_text = html_to_text(popup)
            urls = extract_urls(popup)

            popup_lower = popup_text.lower()
            pm25_mentions = any(
                token in popup_lower
                for token in ["pm2.5", "pm2_5", "pm2,5", "6001", "06001"]
            )

            rows.append({
                "station_id_requested": sid,
                "found": True,
                "feature_i": feature_i,
                "OBJECTID": a.get("OBJECTID"),
                "AirQualityStation": a.get("AirQualityStation"),
                "Country": a.get("Country"),
                "CountryCode": a.get("CountryCode"),
                "AirQualityStationEoICode": a.get(
                    "AirQualityStationEoICode"
                ),
                "AQStationName": a.get("AQStationName"),
                "stationClass": a.get("stationClass"),
                "popup_mentions_pm25": pm25_mentions,
                "n_urls": len(urls),
                "popup_text": popup_text,
            })

            for u in urls:
                lower = u.lower()
                link_rows.append({
                    "station_id_requested": sid,
                    "feature_i": feature_i,
                    "url": u,
                    "looks_pm25": any(
                        token in lower
                        for token in [
                            "pm2.5",
                            "pm2_5",
                            "pm25",
                            "6001",
                            "06001",
                        ]
                    ),
                    "looks_download": any(
                        token in lower
                        for token in [
                            "download",
                            "parquet",
                            ".zip",
                            ".csv",
                            ".json",
                            "timeseries",
                        ]
                    ),
                })

            print()
            print("-" * 100)
            print(f"{sid} / feature {feature_i}")
            print("-" * 100)
            print(f"name        : {a.get('AQStationName')}")
            print(f"station raw : {a.get('AirQualityStation')}")
            print(f"EoI code    : {a.get('AirQualityStationEoICode')}")
            print(f"class       : {a.get('stationClass')}")
            print(f"PM2.5 text? : {pm25_mentions}")
            print(f"URLs        : {len(urls)}")

            if popup_text:
                print()
                print("PopupInfo text:")
                print(popup_text[:5000])

            if urls:
                print()
                print("Extracted URLs:")
                for u in urls:
                    print("  ", u)

    summary = pd.DataFrame(rows)
    links = pd.DataFrame(link_rows)

    summary_path = args.out_dir / "station_records.csv"
    links_path = args.out_dir / "extracted_links.csv"

    summary.to_csv(summary_path, index=False)
    links.to_csv(links_path, index=False)

    if args.query_all_hu:
        log("querying full Hungarian layer")

        try:
            all_hu = query_all_hu()

            (args.out_dir / "all_hu_raw.json").write_text(
                json.dumps(all_hu, indent=2),
                encoding="utf-8",
            )

            all_rows = [
                f.get("attributes", {})
                for f in all_hu.get("features", [])
            ]

            pd.DataFrame(all_rows).to_csv(
                args.out_dir / "all_hu_station_layer.csv",
                index=False,
            )

            log(
                f"full HU layer records: "
                f"{len(all_hu.get('features', []))}"
            )

        except Exception as exc:
            warn(f"full HU query failed: {exc}")

    print()
    print("=" * 100)
    print("SUMMARY")
    print("=" * 100)

    if len(summary):
        unique_found = summary.loc[
            summary["found"].fillna(False),
            "station_id_requested",
        ].nunique()

        print(f"requested stations : {len(station_ids)}")
        print(f"stations found     : {unique_found}")

        if "popup_mentions_pm25" in summary.columns:
            print(
                "PM2.5 popup rows  : "
                f"{int(summary['popup_mentions_pm25'].fillna(False).sum())}"
            )

    print(f"station records    : {summary_path}")
    print(f"extracted links    : {links_path}")
    print(f"raw JSON           : {raw_dir}")

    if len(links):
        print()
        print("Most promising links:")

        promising = links[
            links["looks_pm25"] | links["looks_download"]
        ]

        if len(promising):
            print(
                promising[
                    [
                        "station_id_requested",
                        "looks_pm25",
                        "looks_download",
                        "url",
                    ]
                ].to_string(index=False)
            )
        else:
            print("No obvious PM2.5/download link found.")
    else:
        print()
        print("No URLs extracted from PopupInfo.")

    print()
    print(
        "Paste the output for one or two stations plus the promising links. "
        "Then we can implement the actual HU historical downloader against "
        "the real endpoint exposed by EEA."
    )


if __name__ == "__main__":
    main()
