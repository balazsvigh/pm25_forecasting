import unittest
import numpy as np
import pandas as pd
from summarize_pm25_alarm_timing import timing_category
from audit_pm25_prediction_changes import transitions,baseline_status,onset_rows,ratio_intervals,TRANSITIONS

class PredictionChangeTests(unittest.TestCase):
    def test_all_transitions_partition_and_threshold_equality(self):
        y=np.array([[25.]*4+[24.]*4]);a=np.array([[30,0,30,0,30,0,30,0]]);b=np.array([[30,30,0,0,30,30,0,0]])
        valid=np.ones(y.shape,bool);t=transitions(y,a,b,valid,25)
        self.assertEqual(list(t),TRANSITIONS);self.assertTrue(all(v.sum()==1 for v in t.values()))
        np.testing.assert_array_equal(sum(v.astype(int) for v in t.values()),valid.astype(int))
        valid[0,1]=False;t=transitions(y,a,b,valid,25);self.assertEqual(t['rescued_high'].sum(),0)

    def test_unknown_baselines_and_uncertain_crossings(self):
        self.assertEqual(list(baseline_status(np.array([24.,25.,np.nan]),25)),['below_threshold','already_high','unknown'])
        y=np.array([[20.,30.,40.],[20.,30.,40.],[20.,30.,40.]])
        a=np.full(y.shape,20.);b=np.array([[24.,26.,30.]]*3);valid=np.ones(y.shape,bool);valid[0,0]=False
        r=onset_rows(y,a,b,valid,np.array([10.,30.,np.nan]),np.array([0.,0.,np.nan]),25)
        self.assertEqual(len(r),1);self.assertEqual(r[0]['first_observed_high_h'],2);self.assertFalse(r[0]['complete_labels_through_first_high'])
        self.assertFalse(r[0]['baseline_high_at_first_observed_high']);self.assertTrue(r[0]['weighted_high_at_first_observed_high']);self.assertEqual(r[0]['weighted_onset_timing_error_h'],0)
        self.assertTrue(np.isnan(r[0]['baseline_first_predicted_high_h']))

    def test_false_alarm_timing_partition(self):
        y=np.array([[0.,25.,20.,30.,0.],[10.,10.,10.,10.,10.]])
        valid=np.ones_like(y,bool)
        labels=timing_category(y,valid,[0,0,0,1],[1,3,5,2])
        self.assertEqual(list(labels),['before_first_high','between_observed_highs','after_last_high','no_observed_high'])

    def test_cluster_ratios_are_exact_and_reproducible(self):
        rows=[]
        for station in range(6):
            for day in range(6):rows.append(dict(station_id=str(station),t0=pd.Timestamp('2025-01-01')+pd.Timedelta(days=day*4),season='winter',delta_tp=1,true_high_hours=2,delta_fp=1,true_low_hours=10,new_fp_already_high=1,new_false_alarm=2,rescued_below_issue=2,rescued_high=3))
        d=pd.DataFrame(rows);a=ratio_intervals(d,100);b=ratio_intervals(d,100);pd.testing.assert_frame_equal(a,b)
        g=a[a.group=='all'].set_index('metric');self.assertEqual(g.loc['recall_difference','estimate'],.5);self.assertEqual(g.loc['recall_difference','ci_low'],.5);self.assertEqual(g.loc['recall_difference','ci_high'],.5)
        empty=a[a.group=='summer'];self.assertTrue(empty.ci_low.isna().all())

if __name__=='__main__':unittest.main()
