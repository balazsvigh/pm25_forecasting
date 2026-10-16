import sys
from pathlib import Path
import tempfile
import json
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evaluate_pm25_saved_test import test_positions,hourly_counts,saved_test_evaluation

class SavedTestTests(unittest.TestCase):
    def test_requested_rows_cannot_leave_test_or_duplicate(self):
        np.testing.assert_array_equal(test_positions([3,5,7],[7,3]),[2,0])
        for rows in [[2],[4],[8],[3,3]]:
            with self.subTest(rows=rows),self.assertRaises(ValueError):test_positions([3,5,7],rows)
    def test_threshold_and_mask_counts(self):
        result=hourly_counts(np.array([24.,25.,35.,np.nan]),np.array([25.,24.,35.,100.]),np.array([True,True,False,True]),25)
        self.assertEqual(result,dict(tp=0,fp=1,fn=1,tn=0))
    def test_saved_alignment_and_original_observation_persistence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);proc=root/'dataset'/'processed';proc.mkdir(parents=True);run=root/'run';run.mkdir();out=root/'out';out.mkdir()
            times=np.array(['2025-12-18T08','2025-12-19T08','2026-01-01T08','2026-07-01T08'],dtype='datetime64[us]')
            station=np.array([0,1,1,2]);y=np.full((4,24),10.,dtype=np.float32);ym=np.ones_like(y);ym[2,1]=0;y[2,1]=np.nan
            h=np.full((4,48,10),2.,dtype=np.float32);hm=np.ones_like(h);hm[2,-1,0]=0;h[2,-1,0]=100
            np.savez_compressed(proc/'samples_all_stations.npz',t0=times,station_idx=station,y=y,y_mask=ym,X_hist=h,X_hist_mask=hm)
            pd.DataFrame({'station_id':['a','b','b','c'],'decision_time_utc':pd.to_datetime(times,utc=True)}).to_csv(proc/'sample_index.csv',index=False)
            pd.DataFrame({'station_id':['a','b','c'],'station_idx_global':[0,1,2]}).to_csv(proc/'stations.csv',index=False)
            (run/'split.json').write_text(json.dumps(dict(test_start='2025-12-19T08:00',test_end='2026-09-01T08:00',test_samples=3)))
            np.savez_compressed(run/'test_predictions.npz',t0_test=times[1:],station_idx_test=station[1:],y_test=y[1:],y_test_mask=ym[1:],pred_tcn=np.full((3,24),8.,dtype=np.float32))
            days=pd.DataFrame({'dataset_row':[2,3],'station_id':['b','c'],'decision_time_utc':pd.to_datetime(times[2:],utc=True),'peak_lead_h':[1,1],'peak_pm25':[10.,10.],'tcn_static_pred_at_true_peak':[8.,8.]})
            result=saved_test_evaluation(days,proc.parent,run,out)
            self.assertEqual(result.persistence_baseline.tolist(),[2.,2.]);self.assertEqual(result.persistence_age_hours.tolist(),[1.,0.])
            self.assertEqual(result.common_target_hours.tolist(),[23,24]);self.assertEqual(result.paired_sample_mae_difference.tolist(),[-6.,-6.])
            # Reject a station mismatch even though time and targets could coincide.
            days.loc[0,'station_id']='wrong'
            with self.assertRaisesRegex(ValueError,'station mismatch'):saved_test_evaluation(days,proc.parent,run,out)

if __name__=='__main__':unittest.main()
