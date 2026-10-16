import unittest
import numpy as np
from audit_pm25_discrimination import ranked_curve,operating_point,conditional_intervals

class DiscriminationTests(unittest.TestCase):
    def test_exact_ties_auc_and_average_precision(self):
        c=ranked_curve([1,0,1,0],np.array([.9,.8,.8,.1]))
        np.testing.assert_array_equal(c['tp'],[0,1,2,2]);np.testing.assert_array_equal(c['fp'],[0,0,1,2])
        self.assertAlmostEqual(c['roc_auc'],.875);self.assertAlmostEqual(c['average_precision'],5/6)
        p=operating_point(c,.5);self.assertEqual((p['tp'],p['fp']),(2,1));self.assertEqual(p['score_cutoff'],.8)

    def test_constant_score_cannot_split_ties_to_fill_budget(self):
        c=ranked_curve([1,0,1,0],np.ones(4)*10)
        self.assertEqual(c['roc_auc'],.5);self.assertEqual(c['average_precision'],.5)
        p=operating_point(c,.49);self.assertEqual(p['fp'],0);self.assertEqual(p['tp'],0);self.assertTrue(np.isinf(p['score_cutoff']))

    def test_additive_shift_does_not_change_discrimination(self):
        truth=np.array([1,0,1,0]);score=np.array([3.,2.,2.,1.]);a=ranked_curve(truth,score);b=ranked_curve(truth,score+7.25)
        for key in ['tp','fp','recall','precision','fpr']:np.testing.assert_array_equal(a[key],b[key])
        self.assertEqual(a['roc_auc'],b['roc_auc']);self.assertEqual(a['average_precision'],b['average_precision'])
        x=operating_point(a,.5);y=operating_point(b,.5);self.assertEqual(x['recall'],y['recall']);self.assertEqual(y['score_cutoff']-x['score_cutoff'],7.25)

    def test_invalid_scores_rejected_and_native_integer_ceiling_exact(self):
        with self.assertRaises(ValueError):ranked_curve([True],[np.nan])
        c=ranked_curve([1,0,1,0],[4,3,2,1]);p=operating_point(c,.01,max_fp=1)
        self.assertEqual(p['fp'],1);self.assertEqual(p['tp'],2)
        with self.assertRaises(ValueError):operating_point(c,1.1)

    def test_fixed_cutoff_paired_bootstrap_preserves_identical_models(self):
        n=36;truth=np.tile([True,False],(n,1));valid=np.ones_like(truth);score=np.tile([30.,10.],(n,1));scores={m:score for m in ['baseline','weighted','persistence']}
        points=[dict(model=m,budget_name='fixed',score_cutoff=25.,recall=1.,achieved_fpr=0.) for m in scores]
        times=np.array([np.datetime64('2025-01-01')+np.timedelta64(4*d,'D') for s in range(6) for d in range(6)]);stations=np.repeat(np.arange(6),6)
        a=conditional_intervals(truth,valid,scores,points,times,stations,100)
        self.assertTrue((a.recall_ci_low==0).all() and (a.recall_ci_high==0).all());self.assertTrue((a.fpr_ci_low==0).all())

if __name__=='__main__':unittest.main()
