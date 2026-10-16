import sys
from pathlib import Path
import unittest
import pandas as pd,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pm25_replication_uncertainty import seasonal_interval

class SeasonalTests(unittest.TestCase):
    def make_frame(self,month,value):
        dates=pd.date_range(month+'-01T08:00Z',periods=30,freq='D')
        f=pd.DataFrame({'station_id':np.repeat(list('ABCDEF'),30),'decision_time_utc':np.tile(dates,6),'value':value})
        f['control_time']=pd.to_datetime(f.decision_time_utc)+pd.Timedelta(days=1)
        return f
    def test_shared_station_constant_difference(self):
        a=self.make_frame('2025-01',2);b=self.make_frame('2025-07',6)
        result=seasonal_interval(a,b,'value',np.random.default_rng(42),200)
        self.assertEqual(result['summer_minus_winter'],4)
        self.assertEqual(result['ci_low'],4);self.assertEqual(result['ci_high'],4)
    def test_missing_season_has_no_contrast(self):
        a=self.make_frame('2025-01',2);b=self.make_frame('2025-07',np.nan)
        result=seasonal_interval(a,b,'value',np.random.default_rng(42),200)
        self.assertEqual(result['summer_n'],0);self.assertTrue(np.isnan(result['ci_low']))

if __name__=='__main__':unittest.main()
