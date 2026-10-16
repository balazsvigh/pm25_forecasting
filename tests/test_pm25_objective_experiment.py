import unittest
import numpy as np
import pandas as pd
import torch
from train_pm25_tcn import masked_loss
from pm25_objective_metrics import validation_diagnostics
from prepare_pm25_objective_experiment import experiment_split
from compare_pm25_objective_experiment import decision_gates

class ObjectiveExperimentTests(unittest.TestCase):
    def test_weighted_normalization_and_default_gradient(self):
        y=torch.tensor([10.,25.,100.,999.]);p=torch.zeros(4,requires_grad=True);mask=torch.tensor([1.,1.,1.,0.])
        a=masked_loss(p,y,mask);self.assertAlmostEqual(a.item(),(9.5+24.5+99.5)/3,places=5)
        b=masked_loss(p,y,mask,elevated_weight=2);self.assertAlmostEqual(b.item(),(9.5+2*24.5+2*99.5)/5,places=5)
        b.backward();np.testing.assert_allclose(p.grad.numpy(),[-.2,-.4,-.4,0],rtol=1e-6)

    def test_all_masked_loss_is_finite_zero(self):
        p=torch.zeros(2,requires_grad=True);a=masked_loss(p,torch.full((2,),float('nan')),torch.zeros(2),elevated_weight=2)
        self.assertEqual(a.item(),0);a.backward();np.testing.assert_array_equal(p.grad.numpy(),[0,0])

    def test_seasons_onsets_peak_missingness(self):
        y=np.array([[10.,30.],[30.,50.],[20.,100.]])
        pred=np.array([[11.,20.],[31.,40.],[21.,np.nan]])
        mask=np.array([[1.,1.],[1.,1.],[1.,0.]])
        d=validation_diagnostics(y,pred,mask,np.array(['2025-01-01','2025-07-01','2025-10-01'],dtype='datetime64[D]'),np.array([10.,30.,np.nan])).set_index(['dimension','group'])
        a=d.loc[('all','all')];self.assertEqual(a.valid_hours,5);self.assertEqual(a.tp_25,2);self.assertEqual(a.fn_25,1)
        self.assertEqual(a.post_issue_high_hours_25,1);self.assertEqual(a.post_issue_recall_25,0)
        self.assertEqual(d.loc[('season','winter'),'recall_25'],0);self.assertEqual(d.loc[('season','summer'),'recall_25'],1)
        self.assertTrue(np.isnan(d.loc[('season','spring'),'mae']))
        self.assertEqual(a.peak_days,3);self.assertEqual(a.missing_issue_baselines,1)

    def test_split_keeps_confirmation_and_covers_year(self):
        times=pd.to_datetime(['2024-12-31T08:00Z','2025-01-01T08:00Z','2025-07-01T08:00Z','2025-12-19T08:00Z'])
        original=dict(train_start='2022-01-01T08:00:00',val_end='2025-12-18T08:00:00',test_start='2025-12-19T08:00:00',test_end='2026-09-01T08:00:00',test_samples=1)
        s,phase=experiment_split(times,original);self.assertEqual(list(phase),['train','val','val','test']);self.assertEqual(s['test_samples'],1)

    def test_gates_reject_recall_regression_and_missing_season(self):
        columns=dict(dimension=['all','season','season'],group=['all','winter','summer'],mae=[4.,4.,4.],high_mae_25=[10.,10.,10.],false_alarm_rate_25=[.1,.1,.1],recall_25=[.5,.5,.5])
        a=pd.DataFrame(columns);b=a.copy();b.high_mae_25=8.;b.mae=4.1;b.false_alarm_rate_25=.105
        b.loc[0,'recall_25']=.56
        criteria=dict(pooled_recall25_absolute_gain_min=.05,pooled_high25_mae_relative_improvement_min=.1,global_mae_relative_increase_max=.05,false_alarm_rate25_absolute_increase_max=.01)
        self.assertTrue(decision_gates(a,b,criteria)['passed_all'])
        b.loc[2,'recall_25']=.4;self.assertFalse(decision_gates(a,b,criteria)['passed_all'])
        b.loc[2,'recall_25']=np.nan;self.assertFalse(decision_gates(a,b,criteria)['passed_all'])

if __name__=='__main__':unittest.main()
