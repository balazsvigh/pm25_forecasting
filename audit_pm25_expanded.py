#!/usr/bin/env python3
"""Read-only dataset/run audit. Streams NPZ members to temporary mmap files.

Outputs are created exclusively in a new directory. No training or network calls.
Persistence uses the latest originally observed finite history PM2.5, including
08:00 when observed; interpolated values never become baseline observations.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import mmap
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

import numpy as np
import pandas as pd


def require(condition, message):
    if not condition:
        raise ValueError(message)


@contextmanager
def mapped_npz(path, keys, scratch):
    with tempfile.TemporaryDirectory(prefix='pm25-audit-', dir=scratch) as tmp:
        arrays = {}
        with zipfile.ZipFile(path) as archive:
            needed = sum(archive.getinfo(k + '.npy').file_size for k in keys)
            require(shutil.disk_usage(tmp).free > needed * 1.1,
                    'Insufficient scratch disk for streamed NPY members')
            for key in keys:
                print(f'[audit] mapping {key}', flush=True)
                dest = Path(tmp) / (key + '.npy')
                with archive.open(key + '.npy') as src, dest.open('wb') as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                arrays[key] = np.load(dest, mmap_mode='r', allow_pickle=False)
        try:
            yield arrays
        finally:
            for array in arrays.values():
                array._mmap.close()


def release_pages(*arrays):
    """Release cached mmap pages on Linux; backing files remain readable."""
    if hasattr(mmap, "MADV_DONTNEED"):
        for array in arrays:
            array._mmap.madvise(mmap.MADV_DONTNEED)


def last_observed(hist, mask):
    good = (mask > 0) & np.isfinite(hist)
    positions = np.where(good, np.arange(hist.shape[1]), -1).max(axis=1)
    values = hist[np.arange(len(hist)), np.maximum(positions, 0)].copy()
    values[positions < 0] = np.nan
    age = np.where(positions >= 0, hist.shape[1] - 1 - positions, np.nan)
    return values, age


def metrics(y, p, valid):
    e = p[valid].astype(np.float64) - y[valid]
    if not len(e):
        return dict(n=0, mae=np.nan, rmse=np.nan, median_ae=np.nan, bias=np.nan)
    return dict(n=len(e), mae=np.abs(e).mean(), rmse=np.sqrt(np.square(e).mean()),
                median_ae=np.median(np.abs(e)), bias=e.mean())


def validate_run(z, d, rows):
    for key, expected in [('t0_test', d['t0'][rows]),
                          ('station_idx_test', d['station_idx'][rows]),
                          ('y_test', d['y'][rows]), ('y_test_mask', d['y_mask'][rows])]:
        require(np.array_equal(z[key], expected, equal_nan=True),
                f'Prediction alignment mismatch: {key}')
    require(z['pred_tcn'].shape == z['y_test'].shape, 'Prediction shape mismatch')


def manifest(path):
    st = path.stat()
    item = dict(path=str(path.resolve()), bytes=st.st_size, mtime_ns=st.st_mtime_ns)
    if st.st_size < 1024 * 1024:
        item['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    return item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-dir', type=Path, default=Path('datasets_2022_2026/europe_previous_runs_context'))
    parser.add_argument('--none-run', type=Path, default=Path('results/europe_2022_2026_tcn_none'))
    parser.add_argument('--static-run', type=Path, default=Path('results/europe_2022_2026_tcn_static'))
    parser.add_argument('--out-dir', type=Path, required=True, help='Must not already exist')
    parser.add_argument('--chunk-size', type=int, default=4096)
    parser.add_argument('--scratch-dir', type=Path, default=Path('/tmp'))
    args = parser.parse_args()
    require(args.chunk_size > 0, 'chunk-size must be positive')
    require(not args.out_dir.exists(), 'Output directory exists; choose a new path')
    proc = args.dataset_dir / 'processed'
    splits = [json.loads((r / 'split.json').read_text()) for r in (args.none_run, args.static_run)]
    require(splits[0] == splits[1], 'Saved model splits differ')
    split = splits[0]
    features = json.loads((proc / 'feature_names.json').read_text())
    index = pd.read_csv(proc / 'sample_index.csv')
    times = pd.to_datetime(index.decision_time_utc, utc=True)
    start = pd.to_datetime(index.target_start_utc, utc=True)
    end = pd.to_datetime(index.target_end_utc, utc=True)
    require((times.dt.hour == 8).all(), 'Issue hour differs from 08 UTC')
    require((start == times + pd.Timedelta(hours=1)).all(), 'Target start offset differs from 1h')
    require((end == times + pd.Timedelta(hours=24)).all(), 'Target end offset differs from 24h')
    require(not index.duplicated(['station_id', 'decision_time_utc']).any(), 'Duplicate station/issue keys')
    labels = np.full(len(index), '', dtype='U5')
    for name in ('train', 'val', 'test'):
        selected = (times >= pd.Timestamp(split[name + '_start'], tz='UTC')) & (times <= pd.Timestamp(split[name + '_end'], tz='UTC'))
        require((labels[selected] == '').all(), 'Overlapping issue-time splits')
        labels[selected] = name
        require(int(selected.sum()) == split[name + '_samples'], 'Saved split count mismatch')
    require((labels != '').all(), 'Unassigned samples')
    groups = [('split', s, np.flatnonzero(labels == s)) for s in ('train', 'val', 'test')]
    for dimension, values in [('country', index.country.astype(str).to_numpy()),
                              ('month', times.dt.strftime('%Y-%m').to_numpy()),
                              ('year', times.dt.year.astype(str).to_numpy())]:
        for s in ('train', 'val', 'test'):
            for value in sorted(set(values[labels == s])):
                groups.append((dimension, s + ':' + value, np.flatnonzero((labels == s) & (values == value))))
    keys = ['t0', 'target_start', 'station_idx', 'X_hist', 'X_hist_mask',
            'X_weather_fc', 'X_weather_fc_mask', 'y', 'y_mask']
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=False)
    coverage, distributions, missingness = [], [], []
    with mapped_npz(proc / 'samples_all_stations.npz', keys, args.scratch_dir) as d:
        require(all(len(a) == len(index) for a in d.values()), 'NPZ sample counts differ')
        require(np.array_equal(d['t0'], times.dt.tz_localize(None).to_numpy()), 'CSV/NPZ issue mismatch')
        require(np.array_equal(d['target_start'], start.dt.tz_localize(None).to_numpy()), 'CSV/NPZ target start mismatch')
        require(np.array_equal(d['station_idx'], index.station_idx_global.to_numpy()), 'Station index mapping mismatch')
        require(d['X_hist'].shape[1] == 48 and d['y'].shape[1] == 24, 'Unexpected history/horizon')
        for dimension, group, rows in groups:
            part = index.iloc[rows]
            ident = dict(dimension=dimension, group=group)
            coverage.append(dict(**ident, samples=len(rows), stations=part.station_id.nunique(),
                                 countries=part.country.nunique(), first_issue=times.iloc[rows].min(),
                                 last_issue=times.iloc[rows].max(), issue_days=times.iloc[rows].nunique(),
                                 history_missing_fraction=part.history_missing_fraction_raw.mean(),
                                 forecast_missing_fraction=part.future_weather_missing_fraction.mean(),
                                 target_valid_fraction=part.target_valid_hours.sum() / (len(rows)*24)))
            y, mask = d['y'][rows], d['y_mask'][rows]
            valid = (mask > 0) & np.isfinite(y)
            vals = y[valid]
            row = dict(**ident, valid_labels=len(vals), mean=float(vals.mean()),
                       maximum=float(vals.max()), negative_labels=int((vals < 0).sum()))
            for q in (0.5, 0.9, 0.95, 0.99, 0.999):
                row[f'q{q:g}'] = float(np.quantile(vals, q))
            for threshold in (15, 25, 35, 50):
                row[f'ge{threshold}_count'] = int((vals >= threshold).sum())
                row[f'ge{threshold}_fraction'] = float((vals >= threshold).mean())
            distributions.append(row)
            release_pages(d["y"], d["y_mask"])
            for value_key, mask_key, names in [('X_hist', 'X_hist_mask', features['history_features']),
                                                ('X_weather_fc', 'X_weather_fc_mask', features['future_weather_features'])]:
                observed = np.zeros(len(names), dtype=np.int64)
                finite = observed.copy(); conflicts = observed.copy(); absent_days = observed.copy()
                for offset in range(0, len(rows), args.chunk_size):
                    rr = rows[offset:offset + args.chunk_size]
                    a, m = d[value_key][rr], d[mask_key][rr] > 0
                    f = np.isfinite(a)
                    observed += m.sum(axis=(0, 1)); finite += f.sum(axis=(0, 1))
                    conflicts += (m & ~f).sum(axis=(0, 1)); absent_days += (~(m & f).any(axis=1)).sum(axis=0)
                    release_pages(d[value_key], d[mask_key])
                cells = len(rows) * d[value_key].shape[1]
                for j, feature in enumerate(names):
                    missingness.append(dict(**ident, array=value_key, feature=feature,
                        original_missing_fraction=1-observed[j]/cells, nonfinite_fraction=1-finite[j]/cells,
                        observed_nonfinite_count=conflicts[j], entirely_unobserved_days=int(absent_days[j])))
        print('[audit] checking test alignment and persistence', flush=True)
        test = np.flatnonzero(labels == 'test')
        runs = {}
        for name, path in [('none', args.none_run), ('static', args.static_run)]:
            with np.load(path / 'test_predictions.npz', allow_pickle=False) as z:
                validate_run(z, d, test)
                runs[name] = z['pred_tcn']
        y, ym = d['y'][test], d['y_mask'][test]
        baseline = np.full(len(test), np.nan, dtype=np.float32)
        age = np.full(len(test), np.nan)
        for offset in range(0, len(test), args.chunk_size):
            rr = test[offset:offset + args.chunk_size]
            baseline[offset:offset + len(rr)], age[offset:offset + len(rr)] = last_observed(
                d['X_hist'][rr, :, 0], d['X_hist_mask'][rr, :, 0])
            release_pages(d['X_hist'], d['X_hist_mask'])
        runs['persistence'] = np.broadcast_to(baseline[:, None], y.shape)
        common = (ym > 0) & np.isfinite(y)
        for p in runs.values():
            common &= np.isfinite(p)
        require(common.any(), 'No common valid labels')
        pd.DataFrame(dict(station_id=index.station_id.iloc[test].to_numpy(),
                          t0=times.iloc[test].to_numpy(), baseline=baseline,
                          observation_age_hours=age, common_labels=common.sum(axis=1))).to_csv(out / 'persistence_availability.csv', index=False)
        selectors = [('all', 'all', np.ones(y.shape, dtype=bool))]
        for h in range(24):
            selectors.append(('horizon', str(h+1), np.broadcast_to(np.arange(24) == h, y.shape)))
        for dim, values in [('country', index.country.iloc[test].to_numpy()),
                            ('month', times.iloc[test].dt.strftime('%Y-%m').to_numpy())]:
            for value in sorted(set(values)):
                selectors.append((dim, value, np.broadcast_to((values == value)[:, None], y.shape)))
        for low, high in zip([0, 5, 10, 15, 25, 35, 50], [5, 10, 15, 25, 35, 50, np.inf]):
            selectors.append(('concentration', f'{low}-{high}', (y >= low) & (y < high)))
        scores = []
        for dim, group, selector in selectors:
            valid = common & selector
            for name, p in runs.items():
                scores.append(dict(model=name, dimension=dim, group=group, **metrics(y, p, valid)))
        events = []
        for threshold in (15, 25, 35, 50):
            for kind, selector in [('all', np.ones_like(common)),
                                    ('pre_existing_high', np.broadcast_to((baseline >= threshold)[:, None], y.shape)),
                                    ('post_issue_crossing', np.broadcast_to((baseline < threshold)[:, None], y.shape))]:
                valid = common & selector
                truth = y[valid] >= threshold
                for name, p in runs.items():
                    predicted = p[valid] >= threshold
                    tp = int((truth & predicted).sum()); fp = int((~truth & predicted).sum()); fn = int((truth & ~predicted).sum())
                    events.append(dict(model=name, threshold=threshold, category=kind,
                        hourly_labels=int(valid.sum()), true_high_hours=int(truth.sum()), tp=tp, fp=fp, fn=fn,
                        precision=tp/(tp+fp) if tp+fp else np.nan,
                        recall=tp/(tp+fn) if tp+fn else np.nan,
                        **{'high_' + k: v for k, v in metrics(y, p, valid & (y >= threshold)).items()}))
        pd.DataFrame(scores).to_csv(out / 'model_comparisons.csv', index=False)
        pd.DataFrame(events).to_csv(out / 'threshold_comparisons.csv', index=False)
        audit = dict(alignment='exact NPZ row order, station index, issue time, targets and masks verified',
                     test_samples=len(test), target_labels=int(((ym > 0) & np.isfinite(y)).sum()),
                     common_labels=int(common.sum()), missing_persistence_samples=int(np.isnan(baseline).sum()),
                     stale_persistence_samples=int((age > 0).sum()), max_persistence_age_hours=float(np.nanmax(age)))
    for name, records in [('coverage', coverage), ('concentrations', distributions), ('feature_missingness', missingness)]:
        pd.DataFrame(records).to_csv(out / (name + '.csv'), index=False)
    station_sets = {s: set(index.station_id[labels == s]) for s in ('train', 'val', 'test')}
    audit['test_stations_unseen_in_train'] = sorted(station_sets['test'] - station_sets['train'])
    audit['temporal_boundaries'] = split
    # Histories may overlap across splits legitimately. Here target end equals the
    # following split's issue time: strict model availability must be reviewed.
    audit['previous_split_last_target_end'] = {s: str(pd.Timestamp(split[s+'_end']) + pd.Timedelta(hours=24)) for s in ('train', 'val')}
    audit['provenance'] = [manifest(proc / 'samples_all_stations.npz'), manifest(proc / 'sample_index.csv'), manifest(proc / 'feature_names.json'), manifest(Path(__file__))]
    for run in (args.none_run, args.static_run):
        audit['provenance'] += [manifest(run / f) for f in ('split.json', 'summary.json', 'test_predictions.npz')]
    audit['command'] = sys.argv
    audit['versions'] = dict(numpy=np.__version__, pandas=pd.__version__)
    (out / 'audit.json').write_text(json.dumps(audit, indent=2))
    global_scores = pd.DataFrame(scores).query("dimension == 'all'")
    text = 'PM2.5 expanded dataset audit\n\n' + json.dumps(audit, indent=2) + '\n\nGlobal comparison (common hourly labels):\n' + global_scores.to_string(index=False)
    text += '\n\nSplit concentration distributions:\n' + pd.DataFrame(distributions).query("dimension == 'split'").to_string(index=False)
    text += '\n\nDefinitions and limitations:\nPersistence: latest originally observed finite PM2.5 within the 48h history, ending at 08 UTC. Age is reported. All models use the intersection of valid target and finite prediction labels. High-event categories compare each target hour with the last-observed issue baseline; these are retrospective hourly crossings, not distinct episodes. Forecast missingness comes from forecast masks; historical masks describe original observations, whereas finite values may include short-gap interpolation. Source publication delays and weather run availability are not certified by this audit. Seasonal differences are descriptive, not a causal explanation of the validation/test gap. Target end at the next split issue time warrants an availability audit; overlapping observed histories alone do not imply leakage. Large NPZ identity uses size/mtime rather than a content hash; small metadata and script files use SHA256.\n'
    (out / 'report.txt').write_text(text)
    def table(frame):
        # No optional tabulate dependency.
        return '| ' + ' | '.join(map(str, frame.columns)) + ' |\n|' + '|'.join(['---'] * len(frame.columns)) + '|\n' + '\n'.join('| ' + ' | '.join(str(v) for v in row) + ' |' for row in frame.itertuples(index=False, name=None))
    c = pd.DataFrame(coverage).query("dimension == 'split'")
    dist = pd.DataFrame(distributions).query("dimension == 'split'")
    score = global_scores[['model', 'n', 'mae', 'rmse', 'median_ae', 'bias']].copy()
    for col in ['mae', 'rmse', 'median_ae', 'bias']:
        score[col] = score[col].round(4)
    md = '# Expanded PM2.5 dataset audit\n\nExact none/static prediction alignment passed. Existing runs were read only. No training or downloads.\n\n'
    md += '## Split coverage\n\n' + table(c[['group','samples','stations','first_issue','last_issue','target_valid_fraction']])
    md += '\n\n## Concentrations\n\n' + table(dist[['group','valid_labels','mean','q0.5','q0.95','q0.99','maximum','ge25_fraction','ge50_fraction']].round(4))
    md += '\n\n## Aligned comparison\n\n' + table(score)
    md += f"\n\n{audit['target_labels']:,} valid test labels; {audit['common_labels']:,} shared comparison labels. Persistence unavailable for {audit['missing_persistence_samples']} station-days, stale for {audit['stale_persistence_samples']}; maximum observation age {audit['max_persistence_age_hours']:g} hours. Unseen test stations: {audit['test_stations_unseen_in_train']}.\n"
    md += '\n## Feature missingness\n\n' + table(pd.DataFrame(missingness).query("dimension == 'split' and (original_missing_fraction > 0 or observed_nonfinite_count > 0)") [['group','feature','original_missing_fraction','nonfinite_fraction']].round(4))
    md += '\n\n## High pollution at 25 µg/m³\n\n' + table(pd.DataFrame(events).query('threshold == 25')[['model','category','hourly_labels','true_high_hours','precision','recall','high_mae']].round(4))
    md += '\n\n## Interpretation and next checks\n\nTest concentration tails are heavier than validation; this is a plausible contributor to the error gap, not proof of causation. Forecast feature coverage also changes across splits; inspect country/month missingness tables and acquisition column mappings before changing the model. Validate extreme observations against raw QC and neighboring stations. Check publication delays: the final target hour of each preceding split coincides with the next split issue time. Shared histories alone do not establish leakage.\n\nPersistence uses original observations, not interpolated values. Threshold comparisons are hourly and retrospectively conditioned, not distinct episodes or causal labels. This audit checks processed-file consistency, not raw-source validity or weather issuance availability. CSV files provide country/month/year detail. Full provenance and definitions are in audit.json and report.txt.\n'
    (out / 'report.md').write_text(md)
    print(global_scores.to_string(index=False), flush=True)
    print(f'[audit] complete: {out}', flush=True)


if __name__ == '__main__':
    main()
