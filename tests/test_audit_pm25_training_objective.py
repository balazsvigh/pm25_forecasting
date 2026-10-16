import unittest
import numpy as np
import pandas as pd
from audit_pm25_training_objective import label_summary,huber_values,selection_history,BANDS

class ObjectiveAuditTests(unittest.TestCase):
    def test_masked_counts_threshold_equality_and_unique_stations(self):
        y=np.array([[14,15,25,35,50,np.nan],[50,25,0,0,0,0]],float)
        mask=np.ones(y.shape);mask[1,0]=0
        s=label_summary(y,mask,np.array([7,7]))
        self.assertEqual(s['valid_hours'],10)
        self.assertEqual(s['hours_ge25'],4);self.assertEqual(s['days_ge25'],2);self.assertEqual(s['stations_ge25'],1)
        self.assertEqual(sum(s['band_'+name] for name,_,_ in BANDS),10)
        self.assertEqual(s['hours_ge50'],1)

    def test_huber_formula_matches_actual_masked_loss(self):
        import torch
        from train_pm25_tcn import masked_loss
        y=torch.tensor([0.,10.,100.,float('nan'),500.])
        p=torch.tensor([.5,0.,0.,0.,0.],requires_grad=True);mask=torch.tensor([1.,1.,1.,1.,0.])
        loss=masked_loss(p,y,mask,kind='huber',huber_delta=1)
        self.assertAlmostEqual(loss.item(),float(huber_values([.5,-10,-100]).mean()),places=5)
        loss.backward()
        np.testing.assert_allclose(p.grad.numpy(),np.array([.5,-1,-1,0,0])/3,rtol=1e-6)

    def test_selection_uses_improvement_tolerance_and_patience(self):
        h=pd.DataFrame(dict(epoch=[1,2,3],train_loss=[3,2,1],val_mae=[1,.99995,.99994],val_rmse=[2,1.9,1.8],lr=[.001]*3))
        s=selection_history(h,patience=2)
        self.assertEqual(s['reconstructed_best_epoch'],1);self.assertEqual(s['reconstructed_stop_epoch'],3)
        self.assertEqual(s['history_min_mae_epoch'],3);self.assertEqual(s['history_min_rmse_epoch'],3)

    def test_incomplete_history_rejected(self):
        h=pd.DataFrame(dict(epoch=[1,3],train_loss=[2,1],val_mae=[2,1],val_rmse=[2,1],lr=[.001]*2))
        with self.assertRaises(ValueError):selection_history(h)

if __name__=='__main__':unittest.main()
