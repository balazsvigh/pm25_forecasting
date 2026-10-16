"""Run actual trainer's eval-only development path using an untrained fixture.
No optimizer is allowed. Confirmation row is synthetic, never a real test label.
"""
import unittest,tempfile,json,sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
import torch
import train_pm25_tcn as trainer

class DevelopmentBoundaryTests(unittest.TestCase):
    def test_existing_output_rejected_before_dataset_loading(self):
        with tempfile.TemporaryDirectory() as root,patch.object(sys,'argv',['train','--fresh-output','--out-dir',root]),patch.object(trainer,'load_dataset',side_effect=AssertionError('Dataset should not load')):
            with self.assertRaises(ValueError):trainer.main()

    def test_development_only_never_predicts_test_or_creates_optimizer(self):
        source=Path('results/objective_experiment_prepared_20261010/smoke_dataset/processed')
        if not source.exists():self.skipTest('Prepare smoke samples first')
        torch.set_num_threads(2)
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);proc=root/'dataset'/'processed';proc.mkdir(parents=True);run=root/'run';run.mkdir()
            with np.load(source/'samples_all_stations.npz') as z:d={k:z[k] for k in z.files}
            split=json.loads(Path('results/objective_experiment_prepared_20261010/split.json').read_text())
            for key,value in list(d.items()):
                extra=np.zeros_like(value[:1]);
                if key=='t0':extra[:]=np.datetime64(split['test_start'])
                if key=='y':extra[:]=np.nan
                d[key]=np.concatenate([value,extra])
            np.savez_compressed(proc/'samples_all_stations.npz',**d)
            idx=pd.read_csv(source/'sample_index.csv');extra=idx.iloc[[0]].copy();extra.station_id='SYNTHETIC_CONFIRMATION';extra.decision_time_utc=split['test_start'];pd.concat([idx,extra],ignore_index=True).to_csv(proc/'sample_index.csv',index=False)
            split.update(train_samples=8,val_samples=8,test_samples=1);(root/'split.json').write_text(json.dumps(split))
            tr=np.arange(8);hm,hs,hc=trainer.fit_scaler(d['X_hist'],d['X_hist_mask'],tr);fm,fs,fc=trainer.fit_scaler(d['X_weather_fc'],d['X_weather_fc_mask'],tr);sm,ss=trainer.fit_static_scaler(d['X_static_context'],tr)
            scales=dict(history={f:dict(mean=float(hm[i]),std=float(hs[i]),observed_train_values=int(hc[i])) for i,f in enumerate(trainer.HIST_FEATURES)},forecast={f:dict(mean=float(fm[i]),std=float(fs[i]),observed_train_values=int(fc[i])) for i,f in enumerate(trainer.FC_FEATURES)},static_context=dict(mean=sm.tolist(),std=ss.tolist()))
            (run/'scalers.json').write_text(json.dumps(scales))
            model=trainer.PM25TCN(n_stations=int(d['station_idx'].max())+1,static_context_dim=d['X_static_context'].shape[1],channels=8,levels=2,kernel_size=3,dropout=.15)
            torch.save(model.state_dict(),run/'best_model.pt')
            args=['train','--dataset-dir',str(proc.parent),'--out-dir',str(run),'--split-file',str(root/'split.json'),'--eval-only','--development-only','--validation-diagnostics','--context-mode','static','--channels','8','--levels','2','--elevated-weight','2']
            with patch.object(sys,'argv',args),patch.object(torch.cuda,'is_available',return_value=False),patch.object(torch.optim,'AdamW',side_effect=AssertionError('Optimizer forbidden')),patch.object(trainer,'predict',wraps=trainer.predict) as prediction:
                trainer.main()
                self.assertEqual(prediction.call_count,1)
                self.assertEqual(len(prediction.call_args.args[1].dataset),8)
            summary=json.loads((run/'summary.json').read_text());self.assertFalse(summary['test_evaluated']);self.assertIsNone(summary['test'])
            self.assertFalse((run/'test_predictions.npz').exists());self.assertFalse((run/'training_history.csv').exists())
            self.assertTrue((run/'selected_validation_metrics.csv').exists())

if __name__=='__main__':unittest.main()
