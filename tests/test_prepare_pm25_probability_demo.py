import unittest,copy,tempfile,sys,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from prepare_pm25_probability_demo import partitions,choose_demo_rows,forecast_document,validate_forecast,main

class ProbabilityDemoPreparationTests(unittest.TestCase):
    def doc(self):
        station=dict(station_id='ABC_1',name='Example',country='AT',lat=48.,lon=16.)
        pred=np.arange(24,dtype=float);pred[0]=-1
        y=np.arange(24,dtype=float);mask=np.ones(24);mask[1]=0;y[2]=np.nan
        return forecast_document(station,'2025-02-15T08:00:00',pred,y,mask,'calibration','fixture-untrained')

    def test_temporal_blocks_and_target_boundary_no_overlap(self):
        t=['2025-06-30T08:00:00','2025-07-01T08:00:00','2025-09-30T08:00:00','2025-10-01T08:00:00']
        self.assertEqual(list(partitions(t)),['calibration','policy_selection','policy_selection','development_evaluation'])
        self.assertEqual(pd.Timestamp(t[0])+pd.Timedelta(hours=24),pd.Timestamp(t[1]))
        with self.assertRaises(ValueError):partitions(['2026-01-01T08:00:00'])

    def test_mask_null_probability_and_negative_forecast(self):
        d=self.doc();self.assertEqual(d['hours'][0]['observed_pm25'],0.)
        self.assertIsNone(d['hours'][1]['observed_pm25']);self.assertIsNone(d['hours'][2]['observed_pm25'])
        self.assertEqual(d['hours'][0]['predicted_pm25'],-1);self.assertTrue(d['hours'][0]['negative_prediction'])
        self.assertTrue(all(h['exceedance_probability'] is None for h in d['hours']))
        self.assertEqual(d['target_start_utc'],'2025-02-15T09:00:00Z');self.assertEqual(d['target_end_utc'],'2025-02-16T08:00:00Z')
        json.dumps(d,allow_nan=False)

    def test_invalid_timing_masks_or_probability_rejected(self):
        for field,value in [('target_time_utc','2025-02-15T10:00:00Z'),('observation_status','missing'),('exceedance_probability',.5)]:
            d=self.doc();d['hours'][0][field]=value
            with self.assertRaises(ValueError):validate_forecast(d)

    def test_demo_selection_is_by_identity_and_coverage_only(self):
        rows=pd.DataFrame(dict(prediction_row=[0,1,2,3,4],station_id=['B','B','A','A','C'],issue_time_utc=['2025-02-15T08:00Z','2025-08-15T08:00Z','2025-02-15T08:00Z','2025-08-15T08:00Z','2025-02-15T08:00Z'],forecast_error=[0,0,999,999,0]))
        stations=pd.DataFrame(dict(station_id=['A','B','C','D'],country=['AT','AT','DE','FR'],lat=[48.,49.,50.,51.],lon=[16.,16.,15.,2.]))
        selected,omitted=choose_demo_rows(rows,stations,['2025-02-15','2025-08-15'])
        self.assertEqual(selected,[2,3]);self.assertEqual(len(omitted),2)
        rows.forecast_error=0;self.assertEqual(choose_demo_rows(rows,stations,['2025-02-15','2025-08-15'])[0],selected)

    def test_unsafe_station_paths_rejected(self):
        station=dict(station_id='../../other',name='x',country='AT',lat=48.,lon=16.)
        with self.assertRaises(ValueError):forecast_document(station,'2025-02-15T08:00:00',np.zeros(24),np.zeros(24),np.ones(24),'calibration','fixture')

    def test_existing_output_rejected_before_source_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'existing';output.mkdir();demo=Path(tmp)/'demo'
            with patch.object(sys,'argv',['prepare','--out-dir',str(output),'--demo-dir',str(demo)]):
                with self.assertRaises(ValueError):main()
            self.assertFalse(demo.exists())

if __name__=='__main__':unittest.main()
