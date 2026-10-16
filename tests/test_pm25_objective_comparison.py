import unittest,tempfile,json,sys,io
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import numpy as np
import pandas as pd
import compare_pm25_objective_experiment as comparison

class ComparisonIntegrationTests(unittest.TestCase):
    def test_full_comparison_and_alignment_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prepared=root/'prepared';prepared.mkdir();dataset=root/'data';proc=dataset/'processed';proc.mkdir(parents=True);runs=root/'runs';runs.mkdir()
            times=np.array(['2025-01-01T08:00','2025-04-01T08:00','2025-07-01T08:00','2025-10-01T08:00'],dtype='datetime64[us]')
            y=np.tile([10.,35.],(4,1));mask=np.ones_like(y);stations=np.array([0,1,0,1]);baseline=np.full(4,10.)
            np.savez_compressed(proc/'samples_all_stations.npz',y=y,y_mask=mask,t0=times,station_idx=stations)
            pd.DataFrame(dict(decision_time_utc=times)).to_csv(proc/'sample_index.csv',index=False)
            split=dict(val_start='2025-01-01T08:00:00',val_end='2025-12-18T08:00:00',val_samples=4)
            gates=dict(pooled_high25_mae_relative_improvement_min=.1,pooled_recall25_absolute_gain_min=.05,global_mae_relative_increase_max=.05,false_alarm_rate25_absolute_increase_max=.01)
            protocol=dict(dataset=str(dataset),arms=dict(baseline=1.,weighted=2.),target_threshold=25.,huber_delta=1.,seed=42,decision_gates=gates)
            (prepared/'protocol.json').write_text(json.dumps(protocol));(prepared/'split.json').write_text(json.dumps(split))
            for arm,weight in protocol['arms'].items():
                run=runs/arm;run.mkdir();config=dict(elevated_weight=weight,elevated_threshold=25.,development_only=True,out_dir=str(run),seed=42,loss='huber',huber_delta=1.,context_mode='static',forecast_inputs='full',dataset_dir=str(dataset))
                (run/'summary.json').write_text(json.dumps(dict(config=config,test=None,test_evaluated=False)))
                (run/'split.json').write_text(json.dumps(split));(run/'scalers.json').write_text('{}')
                pred=np.tile([10.,20. if arm=='baseline' else 29.],(4,1))
                np.savez_compressed(run/'validation_predictions.npz',y_val=y,y_val_mask=mask,pred_tcn=pred,t0_val=times,station_idx_val=stations,issue_pm25=baseline,issue_age_hours=np.zeros(4))
            args=['compare','--prepared-dir',str(prepared),'--runs-dir',str(runs),'--out-dir',str(root/'comparison')]
            with patch.object(sys,'argv',args),redirect_stdout(io.StringIO()):comparison.main()
            self.assertTrue(json.loads((root/'comparison'/'decision.json').read_text())['passed_all'])
            path=runs/'weighted'/'validation_predictions.npz'
            with np.load(path) as z:a={k:z[k] for k in z.files}
            a['y_val'][0,1]+=1;np.savez_compressed(path,**a);args[-1]=str(root/'bad_comparison')
            with patch.object(sys,'argv',args),redirect_stdout(io.StringIO()):
                with self.assertRaises(ValueError):comparison.main()
            self.assertFalse((root/'bad_comparison').exists())

if __name__=='__main__':unittest.main()
