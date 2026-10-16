import sys
from pathlib import Path
import tempfile
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from enrich_pm25_events import ratio,correlation,distance_km,longest_run,load_window

class EnrichmentTests(unittest.TestCase):
    def test_ratio_invalid_and_missing(self):
        self.assertTrue(np.isnan(ratio(1,0)))
        self.assertTrue(np.isnan(ratio(1,-1)))
        self.assertTrue(np.isnan(ratio(np.nan,1)))
        self.assertEqual(ratio(2,4),.5)
    def test_correlation_requires_overlap_and_variation(self):
        a=np.arange(24,dtype=float);b=a*2
        self.assertAlmostEqual(correlation(a,b),1)
        b[:13]=np.nan;self.assertTrue(np.isnan(correlation(a,b)))
        self.assertTrue(np.isnan(correlation(a,np.ones(24))))
    def test_distance_and_gap_broken_run(self):
        self.assertEqual(distance_km(50,20,50,20),0)
        self.assertAlmostEqual(distance_km(0,0,0,1),111.195,places=2)
        self.assertEqual(longest_run([True,True,False,True]),2)
    def test_utc_window_and_duplicate_rejection(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'data.parquet';ts=pd.date_range('2026-01-01T08:00Z',periods=3,freq='h')
            pd.DataFrame({'timestamp':ts,'pm2_5':[1,np.nan,3]}).to_parquet(p)
            f=load_window(p,['timestamp','pm2_5'],ts[0],ts[2])
            self.assertEqual(len(f),3);self.assertTrue(pd.isna(f.loc[ts[1],'pm2_5']))
            pd.DataFrame({'timestamp':[ts[0],ts[0]],'pm2_5':[1,2]}).to_parquet(p)
            with self.assertRaisesRegex(ValueError,'Duplicate'):load_window(p,['timestamp','pm2_5'],ts[0],ts[2])

if __name__=='__main__':unittest.main()
