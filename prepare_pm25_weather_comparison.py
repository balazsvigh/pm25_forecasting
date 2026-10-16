#!/usr/bin/env python3
"""Create one immutable, complete-forecast cohort for paired TCN ablations.
Streams NPZ members through temporary mmap files; preserves keys and station IDs.
Use --smoke-samples-per-split only for disposable pipeline verification.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

import numpy as np
import pandas as pd

from audit_pm25_expanded import mapped_npz, release_pages, require, manifest


def eligible_weather(values, masks):
    return ((masks > 0) & np.isfinite(values)).all(axis=(1, 2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset-dir', type=Path, default=Path('datasets_2022_2026/europe_previous_runs_context'))
    p.add_argument('--reference-split', type=Path, default=Path('results/europe_2022_2026_tcn_static/split.json'))
    p.add_argument('--start-date', default='2024-01-20', help='UTC issue-date lower bound')
    p.add_argument('--out-dir', type=Path, required=True, help='New dataset parent; must not exist')
    p.add_argument('--chunk-size', type=int, default=2048)
    p.add_argument('--scratch-dir', type=Path, default=Path('/tmp'))
    p.add_argument('--smoke-samples-per-split', type=int, help='Deterministic small subset, NOT a research result')
    a = p.parse_args()
    require(a.chunk_size > 0, 'chunk-size must be positive')
    require(a.smoke_samples_per_split is None or a.smoke_samples_per_split > 0, 'smoke count must be positive')
    require(not a.out_dir.exists(), 'Output exists; choose a new directory')
    proc = a.dataset_dir / 'processed'; source = proc / 'samples_all_stations.npz'
    idx = pd.read_csv(proc / 'sample_index.csv'); times = pd.to_datetime(idx.decision_time_utc, utc=True)
    reference = json.loads(a.reference_split.read_text())
    date_ok = (times >= pd.Timestamp(a.start_date, tz='UTC')).to_numpy()
    good = np.zeros(len(idx), dtype=bool)
    with mapped_npz(source, ['X_weather_fc', 'X_weather_fc_mask'], a.scratch_dir) as d:
        require(d['X_weather_fc'].shape == (len(idx),24,6), 'Unexpected forecast schema')
        for begin in range(0, len(idx), a.chunk_size):
            stop = begin + a.chunk_size
            good[begin:stop] = eligible_weather(d['X_weather_fc'][begin:stop], d['X_weather_fc_mask'][begin:stop])
            release_pages(*d.values())
    selected, split, summary = [], {}, []
    for name in ('train','val','test'):
        bounds = (times >= pd.Timestamp(reference[name+'_start'], tz='UTC')) & (times <= pd.Timestamp(reference[name+'_end'], tz='UTC'))
        dated = bounds.to_numpy() & date_ok
        rows = np.flatnonzero(dated & good)
        n_complete = len(rows)
        if a.smoke_samples_per_split and len(rows) > a.smoke_samples_per_split:
            rows = rows[np.linspace(0, len(rows)-1, a.smoke_samples_per_split, dtype=int)]
        require(len(rows) > 0, f'No selected {name} samples')
        selected.extend(rows.tolist())
        split.update({name+'_start':str(times.iloc[rows].min().tz_localize(None)),
                      name+'_end':str(times.iloc[rows].max().tz_localize(None)), name+'_samples':len(rows)})
        summary.append(dict(split=name, eligible_by_date=int(dated.sum()), full_weather_samples=n_complete,
                            excluded_missing_forecasts=int(dated.sum())-n_complete, selected_samples=len(rows)))
    rows = np.array(sorted(selected), dtype=np.int64)
    out = a.out_dir / 'processed'; out.mkdir(parents=True, exist_ok=False)
    subset = idx.iloc[rows].copy(); subset.to_csv(out/'sample_index.csv', index=False)
    np.save(out/'source_row_indices.npy', rows)
    (out/'split.json').write_text(json.dumps(split, indent=2))
    shapes = {}
    # np.savez with an eager dict would hold all filtered tensors simultaneously.
    with zipfile.ZipFile(source) as archive:
        keys = [Path(n).stem for n in archive.namelist() if n.endswith('.npy')]
    with zipfile.ZipFile(out/'samples_all_stations.npz', 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as dest:
        for key in keys:
            print(f'[cohort] copying {key}: {len(rows):,} rows', flush=True)
            with mapped_npz(source, [key], a.scratch_dir) as d, tempfile.TemporaryDirectory(dir=a.scratch_dir) as temp:
                src = d[key]
                require(len(src) == len(idx), f'{key}: sample count mismatch')
                target = Path(temp)/'subset.npy'
                shape = (len(rows),) + src.shape[1:]; shapes[key] = list(shape)
                require(shutil.disk_usage(temp).free > np.prod(shape)*src.dtype.itemsize*1.1, 'Insufficient scratch disk')
                dst = np.lib.format.open_memmap(target, mode='w+', dtype=src.dtype, shape=shape)
                for begin in range(0,len(rows),a.chunk_size):
                    rr = rows[begin:begin+a.chunk_size]
                    dst[begin:begin+len(rr)] = src[rr]
                    dst.flush(); release_pages(src,dst)
                dst._mmap.close()
                with target.open('rb') as inp, dest.open(key+'.npy','w',force_zip64=True) as member:
                    shutil.copyfileobj(inp,member,length=1024*1024)
    for name in ['stations.csv','feature_names.json','context_feature_names.json']:
        shutil.copyfile(proc/name,out/name)
    for name in ['context_metadata.json','multicountry_metadata.json']:
        data = json.loads((proc/name).read_text()); data['n_samples'] = len(rows)
        data['source_cohort'] = str(a.dataset_dir.resolve())
        if name == 'context_metadata.json':
            data['X_static_context_shape'] = shapes['X_static_context']
            data['X_calendar_fc_shape'] = shapes['X_calendar_fc']
        else:
            data['observed_target_labels'] = int(subset.target_valid_hours.sum())
            data['n_observed_stations'] = subset.station_id.nunique()
            # Full station mapping retained even for a smoke subset.
        (out/name).write_text(json.dumps(data,indent=2))
    report = dict(definition='Issue dates >= start-date and all 24x6 forecast values finite and observed; same cohort for both arms',
        start_date=a.start_date, smoke_only=bool(a.smoke_samples_per_split), splits=summary,
        source=[manifest(source),manifest(a.reference_split),manifest(Path(__file__))],
        arrays=shapes, future_weather_ablation='Temperature-only is applied at training runtime; histories and architecture unchanged',
        caveat='Retrospective completeness filtering measures performance with available forecasts; not all-case operational coverage')
    (out/'cohort_manifest.json').write_text(json.dumps(report,indent=2))
    pd.DataFrame(summary).to_csv(out/'selection_summary.csv',index=False)
    print(pd.DataFrame(summary).to_string(index=False))


if __name__ == '__main__':
    main()
