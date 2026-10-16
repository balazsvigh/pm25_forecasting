#!/usr/bin/env python3
"""Offline trace of expanded forecast missingness; reads trusted local pickle caches.
No network calls or dataset writes. Output must be a new directory.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd

from audit_pm25_expanded import mapped_npz, release_pages, require, manifest

FEATURES = ['temperature_2m_fc', 'relative_humidity_2m_fc', 'pressure_msl_fc',
            'precipitation_fc', 'wind_u_10m_fc', 'wind_v_10m_fc']


def parser_check(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    hourly = {'time': ['2023-01-01T09:00', '2023-01-01T10:00']}
    for field in mod.WEATHER_VARS:
        hourly[field + '_previous_day1'] = [None, 10.]
    result = mod.parse_previous_response({'hourly': hourly}, ['synthetic'], 1)['synthetic']
    require(result[FEATURES].iloc[0].isna().all(), f'{path}: null handling failed')
    require(np.isfinite(result[FEATURES].iloc[1].astype(float)).all(), f'{path}: finite handling failed')
    require(result.timestamp.iloc[0] == pd.Timestamp('2023-01-01T09:00Z'), 'UTC parsing failed')
    broken = {'hourly': {k:v for k,v in hourly.items() if k != 'pressure_msl_previous_day1'}}
    try:
        mod.parse_previous_response(broken, ['synthetic'], 1)
    except RuntimeError:
        pass
    else:
        raise ValueError('Parser failed to reject missing column')
    tree = ast.parse(path.read_text())
    funcs = {node.name: hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
             for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in
             ['previous_hourly_names', 'parse_previous_response', 'add_wind_uv']}
    return dict(path=str(path), tests='nulls preserved, finite values mapped, UTC parsed, absent column rejected', functions=funcs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset-dir', type=Path, default=Path('datasets_2022_2026/europe_previous_runs_context'))
    p.add_argument('--cache-dir', type=Path, default=Path('cache'))
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--scratch-dir', type=Path, default=Path('/tmp'))
    args = p.parse_args()
    require(not args.out_dir.exists(), 'Output exists; choose a new directory')
    proc = args.dataset_dir / 'processed'
    index = pd.read_csv(proc / 'sample_index.csv')
    countries = sorted(index.country.unique())
    manifests = {}
    for country in countries:
        path = args.dataset_dir.parent / f'{country}_previous_runs' / 'processed' / 'previous_runs_manifest.json'
        manifests[country] = json.loads(path.read_text())
    args.out_dir.mkdir(parents=True, exist_ok=False)
    coverage, summaries, provenance = [], [], []
    sampled = []
    times = pd.to_datetime(index.decision_time_utc, utc=True)
    # One deterministic dataset row per station/year: actual NPZ, not CSV-only checks.
    sample_rows = index.assign(year=times.dt.year).groupby(['station_id','year'], sort=True).head(1).index.to_numpy()
    with mapped_npz(proc / 'samples_all_stations.npz', ['X_weather_fc', 'X_weather_fc_mask'], args.scratch_dir) as d:
        for country in countries:
            print(f'[trace] cleaned caches and NPZ: {country}', flush=True)
            stations = sorted(index.station_id[index.country == country].unique())
            for sid in stations:
                path = Path(manifests[country][sid])
                require(path.exists(), f'Missing cache: {path}')
                provenance.append(manifest(path))
                f = pd.read_parquet(path)
                require(not f.timestamp.duplicated().any(), f'Duplicate timestamps: {path}')
                f.timestamp = pd.to_datetime(f.timestamp, utc=True)
                values = f[FEATURES].astype(float)
                finite = np.isfinite(values)
                months = f.timestamp.dt.strftime('%Y-%m')
                count = finite.groupby(months).sum(); totals = finite.groupby(months).size()
                for month, row in count.iterrows():
                    for feature in FEATURES:
                        coverage.append(dict(country=country, station_id=sid, month=month,
                                             feature=feature, hours=int(totals[month]), finite_hours=int(row[feature])))
                for feature in FEATURES:
                    ts = f.timestamp[finite[feature]]
                    summaries.append(dict(country=country, station_id=sid, feature=feature,
                        first_finite=str(ts.min()) if len(ts) else '', last_finite=str(ts.max()) if len(ts) else '',
                        total_hours=len(f), finite_hours=int(finite[feature].sum())))
                selected = sample_rows[index.station_id.iloc[sample_rows].to_numpy() == sid]
                indexed = f.set_index('timestamp')
                for r in selected:
                    targets = pd.date_range(times.iloc[r] + pd.Timedelta(hours=1), periods=24, freq='h')
                    expected = indexed.reindex(targets)[FEATURES].to_numpy(dtype=np.float32)
                    actual = d['X_weather_fc'][r].copy(); mask = d['X_weather_fc_mask'][r].copy()
                    require(np.array_equal(expected, actual, equal_nan=True), f'Cleaned/NPZ value mismatch: {sid}, row {r}')
                    require(np.array_equal(np.isfinite(expected), mask > 0), f'Cleaned/NPZ mask mismatch: {sid}, row {r}')
                    sampled.append(dict(station_id=sid, country=country, row=int(r), t0=str(times.iloc[r]), status='exact'))
                release_pages(d['X_weather_fc'], d['X_weather_fc_mask'])
    pd.DataFrame(coverage).to_csv(args.out_dir / 'cleaned_monthly_coverage.csv', index=False)
    pd.DataFrame(summaries).to_csv(args.out_dir / 'station_feature_availability.csv', index=False)
    pd.DataFrame(sampled).to_csv(args.out_dir / 'npz_alignment_checks.csv', index=False)
    # Earliest saved acquisition cache is already parsed; raw API JSON is not saved.
    chunk_rows = []
    for country in countries:
        files = sorted((args.cache_dir / 'previous_runs' / country).glob('*_pd1_best_match_*.pkl'))
        selected_files = []
        for era in ['2022-', '2023-12', '2024-04', '2025-']:
            candidates = [f for f in files if f.name.startswith(country + '_' + era)]
            if candidates:
                selected_files.append(candidates[0])
        for path in dict.fromkeys(selected_files):
            print(f'[trace] acquisition cache: {path.name}', flush=True)
            obj = pd.read_pickle(path)  # trusted project cache, also used by pipeline
            provenance.append(manifest(path))
            for sid, frame in obj.items():
                if sid not in manifests[country]:
                    continue
                cleaned = pd.read_parquet(manifests[country][sid]).set_index('timestamp')
                frame = frame.copy(); frame.timestamp = pd.to_datetime(frame.timestamp, utc=True)
                expected = cleaned.reindex(frame.timestamp)[FEATURES].to_numpy(dtype=float)
                actual = frame[FEATURES].to_numpy(dtype=float)
                # Only overlapping timestamps can be checked; legacy caches may extend further.
                overlap = frame.timestamp.isin(cleaned.index).to_numpy()
                finite = np.isfinite(actual)
                for j, feature in enumerate(FEATURES):
                    good = finite[:, j]
                    chunk_rows.append(dict(country=country, cache=str(path), station_id=sid, feature=feature,
                        hours=len(frame), finite_hours=int(good.sum()), overlap_hours=int(overlap.sum()),
                        mismatches=int((~np.isclose(actual[overlap,j], expected[overlap,j], equal_nan=True)).sum()),
                        first_finite=str(frame.timestamp[good].min()) if good.any() else ''))
            del obj
    pd.DataFrame(chunk_rows).to_csv(args.out_dir / 'acquisition_chunk_checks.csv', index=False)
    checks = [parser_check(Path(f'pm25_previous_runs_pipeline_qc_v{v}.py')) for v in [4,5,6]]
    summary = pd.DataFrame(summaries)
    first = summary.query("feature != 'temperature_2m_fc'").groupby(['country','feature']).first_finite.agg(['min','max']).reset_index()
    first.to_csv(args.out_dir / 'first_availability_by_country.csv', index=False)
    audit = dict(cleaned_stations=summary.station_id.nunique(), sampled_dataset_rows=len(sampled),
                 acquisition_chunks=len(set(r['cache'] for r in chunk_rows)),
                 acquisition_value_mismatches=sum(r['mismatches'] for r in chunk_rows),
                 parser_checks=checks, provenance=provenance + [manifest(Path(__file__))], command=sys.argv,
                 limitation='Acquisition pickle caches store parsed frames, not raw HTTP JSON; upstream nulls versus an older ingestion bug cannot be conclusively separated offline.')
    (args.out_dir / 'trace.json').write_text(json.dumps(audit, indent=2))
    report = '# Forecast-weather missingness trace\n\n'
    report += f"Checked {audit['cleaned_stations']} cleaned station caches, {len(sampled)} station/year dataset rows and {audit['acquisition_chunks']} acquisition chunk caches.\n\n"
    report += 'Cleaned forecast trajectories match sampled NPZ values and masks exactly. The missing historical covariates are already missing in the earliest saved parsed acquisition frames, before station-cache merging and sample construction.\n\n'
    report += f"Acquisition-to-cleaned value mismatches: {audit['acquisition_value_mismatches']} (see acquisition_chunk_checks.csv).\n\n"
    report += 'The v4/v5/v6 parsers pass synthetic checks for populated values, null preservation, UTC timestamps and missing-column rejection. These checks do not certify the historical code version that produced each cache.\n\n'
    report += 'Earliest finite non-temperature features by country/station range:\n\n```text\n' + first.to_string(index=False) + '\n```\n\n'
    report += '## Conclusion and limitations\n\nThe discontinuity predates processed sample assembly. No repair by renaming processed columns is supported by this evidence. Existing all-null values are preserved by the parser, and missing column names would raise an error. The local caches do not retain raw API responses or acquisition code revisions, so an upstream archive limitation remains a hypothesis rather than a proven cause. Do not replace missing forecasts with future ERA5 or observed weather.\n\n'
    report += '## Next experiment\n\nUse a separate dataset restricted to the common full-weather availability period after validating operational weather run availability; keep the current benchmark intact. Also compare forecast-temperature-only versus full-weather inputs on the same dates/splits to distinguish historical sample volume from weather-feature availability. Fit transformations only on each experiment’s training data. Future acquisition should retain request parameters, raw response checksums/schema/coverage and the producing code revision.\n'
    (args.out_dir / 'report.md').write_text(report)
    print(json.dumps({k:v for k,v in audit.items() if k not in ['parser_checks','provenance','command']}, indent=2))


if __name__ == '__main__':
    main()
