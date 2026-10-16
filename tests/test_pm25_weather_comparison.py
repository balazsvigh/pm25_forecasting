import sys
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from train_pm25_tcn import forecast_ablation, saved_split
from prepare_pm25_weather_comparison import eligible_weather
import tempfile
import json

class ComparisonTests(unittest.TestCase):
    def test_ablation_preserves_temperature_and_source(self):
        v=np.arange(144,dtype=np.float32).reshape(1,24,6);m=np.ones_like(v)
        a,b=forecast_ablation(v,m,'temperature_only')
        np.testing.assert_array_equal(a[...,0],v[...,0])
        self.assertTrue(np.isnan(a[...,1:]).all());self.assertTrue((b[...,1:]==0).all())
        self.assertTrue(np.isfinite(v).all());self.assertTrue((m==1).all())
    def test_completeness_needs_values_and_masks(self):
        v=np.ones((3,24,6));m=np.ones_like(v);v[1,0,1]=np.nan;m[2,0,5]=0
        np.testing.assert_array_equal(eligible_weather(v,m),[True,False,False])
    def test_saved_split_rejects_wrong_counts(self):
        idx=pd.DataFrame({'decision_time':pd.to_datetime(['2024-01-20T08','2025-04-08T08','2025-12-19T08'])})
        data={}
        for i,s in enumerate(['train','val','test']):
            data.update({s+'_start':str(idx.decision_time[i]),s+'_end':str(idx.decision_time[i]),s+'_samples':1})
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'split.json';path.write_text(json.dumps(data))
            tr,va,te,_=saved_split(idx,path)
            self.assertEqual([tr.sum(),va.sum(),te.sum()],[1,1,1])
            data['test_samples']=2;path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):saved_split(idx,path)

if __name__=='__main__':unittest.main()
