import sys
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from replicate_pm25_event_enrichment import spatial_status,cluster_interval

class ReplicationTests(unittest.TestCase):
    def test_unknown_is_not_isolated(self):
        result=spatial_status([0,1,2,2,3,2],[np.nan,0,0,.5,1,.25])
        self.assertEqual(result.tolist(),['unknown_insufficient_neighbors','unknown_insufficient_neighbors','no_neighbor_rise','shared_majority','shared_majority','partial_support'])
    def test_bootstrap_reproducible_constant_and_missing(self):
        date=pd.date_range('2025-01-01T08:00Z',periods=30,freq='D')
        f=pd.DataFrame({'station_id':np.repeat(['A','B','C','D','E','F'],30),'decision_time_utc':np.tile(date,6),'value':2.})
        f.loc[0,'value']=np.nan
        a=cluster_interval(f,'value',np.random.default_rng(42),200,3)
        b=cluster_interval(f,'value',np.random.default_rng(42),200,3)
        self.assertEqual(a,b);self.assertEqual(a['n'],179);self.assertEqual(a['ci_low'],2);self.assertEqual(a['ci_high'],2)
        f['control_time']=pd.to_datetime(f.decision_time_utc)-pd.Timedelta(days=1)
        c=cluster_interval(f,'value',np.random.default_rng(42),200,3,'control_time')
        self.assertEqual(c['mean'],2);self.assertEqual(c['ci_low'],2)
    def test_sparse_clusters_have_no_interval(self):
        f=pd.DataFrame({'station_id':['A']*10,'decision_time_utc':pd.date_range('2025-01-01T08:00Z',periods=10,freq='D'),'value':np.arange(10)})
        a=cluster_interval(f,'value',np.random.default_rng(42))
        self.assertTrue(np.isnan(a['ci_low']));self.assertEqual(a['stations'],1)

if __name__=='__main__':unittest.main()
