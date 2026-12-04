#!/usr/bin/env python3
"""Package the historical site; optionally serve only its public directory."""
import argparse
import hashlib
import http.server
import json
import shutil
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT.parent / "web_data" / "demo_20261016"
ASSETS = ("index.html", "styles.css", "app.js", "data.js", "satellite.js", "map-clusters.js", "forecast-data.js", "forecast-summary.js", "network-view.js", "live-view.js", "prospective-view.js", "station-feed.js", "air-quality.js", "places.json", "icon.svg", "config.json")
MARKER = ".pm25-static-build"


def safe_file(root, relative):
    """Catalog URLs must stay inside the selected public fixture."""
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or ":" in relative or "\\" in relative:
        raise ValueError(f"Unsafe archive path: {relative!r}")
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()) or not result.is_file():
        raise ValueError(f"Missing or unsafe archive file: {relative!r}")
    return result


def check_archive(source):
    manifest = json.loads((source / "manifest.json").read_text())
    if (manifest["schema_version"] != "1.0.0" or manifest["operational"] is not False
            or manifest["mode"] != "historical_research_demo"
            or manifest["probability_status"] != "not_fitted"):
        raise ValueError("Expected the supported non-operational historical archive")
    catalog_path = safe_file(source, manifest["stations_url"])
    catalog = json.loads(catalog_path.read_text())
    stations = {s["station_id"]: s for s in catalog["stations"]}
    if len(stations) != len(catalog["stations"]):
        raise ValueError("Duplicate station IDs")
    files, ids = {"manifest.json", manifest["stations_url"]}, set()
    for entry in manifest["forecasts"]:
        path = safe_file(source, entry["url"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Forecast hash mismatch: {entry['forecast_id']}")
        data = json.loads(path.read_text())
        if (data["forecast_id"] != entry["forecast_id"] or data["station"] != stations[entry["station_id"]]
                or data["model_version"] != manifest["model_version"] or entry["forecast_id"] in ids):
            raise ValueError("Forecast identity/station/version mismatch or duplicate")
        ids.add(entry["forecast_id"])
        files.add(entry["url"])
    if not ids:
        raise ValueError("Empty forecast archive")
    return files


def build(source=DEFAULT_DATA, output=ROOT / "dist"):
    source, output = Path(source), Path(output).absolute()
    if output.is_symlink() or (output.exists() and (not output.is_dir() or not (output / MARKER).is_file())):
        raise ValueError(f"Refusing to replace an unmanaged output: {output}")
    # Never let a generated build replace source data or any of its ancestors.
    if source.resolve().is_relative_to(output.resolve()) or ROOT.is_relative_to(output.resolve()):
        raise ValueError("Output must not contain site sources or the archive")
    files = check_archive(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pm25-site-", dir=output.parent) as temporary:
        staged = Path(temporary) / "site"
        staged.mkdir()
        for asset in ASSETS:
            shutil.copyfile(ROOT / asset, staged / asset)
        for name in sorted(files):
            target = staged / "data" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(safe_file(source, name), target)
        (staged / MARKER).write_text("Generated PM2.5 historical website; safe to rebuild.\n")
        if output.exists():
            output.rename(Path(temporary) / "previous")
        staged.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA, help="Versioned historical JSON archive")
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="Public build directory; only managed builds are replaced")
    parser.add_argument("--serve", action="store_true", help="Serve the public build after validation/copying")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: local computer only)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        output = build(args.data_dir, args.output)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(f"Built historical site: {output}", flush=True)
    if args.serve:
        import functools
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(output))
        with http.server.ThreadingHTTPServer((args.host, args.port), handler) as server:
            print(f"Open http://{args.host}:{args.port}/ · Ctrl+C to stop", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
