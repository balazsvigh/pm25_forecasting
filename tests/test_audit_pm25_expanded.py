import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit_pm25_expanded import last_observed, metrics, validate_run


class AuditTests(unittest.TestCase):
    def test_persistence_ignores_interpolation_and_nan(self):
        h = np.array([[1., 2., 3.], [4., np.nan, 6.], [np.nan]*3])
        m = np.array([[1, 1, 0], [1, 1, 0], [0, 0, 0]])
        v, age = last_observed(h, m)
        np.testing.assert_allclose(v, [2, 4, np.nan], equal_nan=True)
        np.testing.assert_allclose(age, [1, 2, np.nan], equal_nan=True)

    def test_alignment_rejects_station_swap(self):
        d = dict(t0=np.array([1, 2]), station_idx=np.array([0, 1]),
                 y=np.ones((2, 24)), y_mask=np.ones((2, 24)))
        z = dict(t0_test=d['t0'], station_idx_test=np.array([1, 0]),
                 y_test=d['y'], y_test_mask=d['y_mask'], pred_tcn=d['y'])
        with self.assertRaisesRegex(ValueError, 'station_idx_test'):
            validate_run(z, d, np.arange(2))

    def test_masked_metrics(self):
        r = metrics(np.array([2., np.nan]), np.array([3., 99.]), np.array([True, False]))
        self.assertEqual(r['n'], 1)
        self.assertEqual(r['mae'], 1)

    def test_end_to_end_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); proc = root / 'dataset' / 'processed'; proc.mkdir(parents=True)
            t = np.array(['2025-01-01T08', '2025-01-02T08', '2025-01-03T08'], dtype='datetime64[us]')
            h = np.ones((3, 48, 1), dtype=np.float32) * 2
            y = np.ones((3, 24), dtype=np.float32) * 4
            arrays = dict(t0=t, target_start=t + np.timedelta64(1, 'h'), station_idx=np.zeros(3, dtype=np.int32),
                          X_hist=h, X_hist_mask=np.ones_like(h), X_weather_fc=np.ones((3,24,1)),
                          X_weather_fc_mask=np.ones((3,24,1)), y=y, y_mask=np.ones_like(y))
            np.savez_compressed(proc / 'samples_all_stations.npz', **arrays)
            pd.DataFrame(dict(station_id=['A']*3, decision_time_utc=pd.to_datetime(t, utc=True),
                target_start_utc=pd.to_datetime(t+np.timedelta64(1,'h'), utc=True),
                target_end_utc=pd.to_datetime(t+np.timedelta64(24,'h'), utc=True), country=['XX']*3,
                station_idx_global=[0]*3, history_missing_fraction_raw=[0]*3,
                future_weather_missing_fraction=[0]*3, target_valid_hours=[24]*3)).to_csv(proc/'sample_index.csv', index=False)
            (proc/'feature_names.json').write_text(json.dumps(dict(history_features=['pm2_5'], future_weather_features=['wind_fc'])))
            split = {}
            for i, name in enumerate(['train','val','test']):
                split.update({name+'_start':str(t[i]), name+'_end':str(t[i]), name+'_samples':1})
            for name in ['none','static']:
                run=root/name;run.mkdir()
                (run/'split.json').write_text(json.dumps(split)); (run/'summary.json').write_text('{}')
                np.savez_compressed(run/'test_predictions.npz', t0_test=t[2:], station_idx_test=np.array([0]),
                    y_test=y[2:], y_test_mask=np.ones_like(y[2:]), pred_tcn=y[2:])
            cmd=[sys.executable, str(Path(__file__).resolve().parents[1]/'audit_pm25_expanded.py'),
                 '--dataset-dir',str(root/'dataset'),'--none-run',str(root/'none'),
                 '--static-run',str(root/'static'),'--out-dir',str(root/'out'),'--chunk-size','1']
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(json.loads((root/'out'/'audit.json').read_text())['common_labels'],24)
            scores=pd.read_csv(root/'out'/'model_comparisons.csv')
            self.assertEqual(scores.query("model == 'persistence' and dimension == 'all'").mae.iloc[0],2)
            result=subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Output directory exists',result.stderr)


if __name__ == '__main__':
    unittest.main()
