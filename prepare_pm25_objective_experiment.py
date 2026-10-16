#!/usr/bin/env python3
"""Prepare a frozen development split and real-data forward smoke; no training."""
import argparse,json
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,manifest,require


def experiment_split(times,original):
    times=pd.DatetimeIndex(times)
    if times.tz is not None:times=times.tz_convert('UTC').tz_localize(None)
    boundaries=dict(train_start=original['train_start'],train_end='2024-12-31T08:00:00.000000',val_start='2025-01-01T08:00:00.000000',val_end=original['val_end'],test_start=original['test_start'],test_end=original['test_end'])
    assigned=np.zeros(len(times),int);phases=np.full(len(times),'',dtype=object)
    for phase in ['train','val','test']:
        m=(times>=pd.Timestamp(boundaries[phase+'_start']))&(times<=pd.Timestamp(boundaries[phase+'_end']))
        require(m.any(),'Empty '+phase+' split');assigned+=m;phases[m]=phase;boundaries[phase+'_samples']=int(m.sum())
    require(np.all(assigned==1),'Split overlap or unassigned samples')
    require(boundaries['test_samples']==original['test_samples'],'Changed confirmation cohort')
    return boundaries,phases


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose new directory');out=args.out_dir;out.mkdir(parents=True)
    proc=Path('datasets_2022_2026/europe_previous_runs_context/processed');original_path=Path('results/europe_2022_2026_tcn_static/split.json')
    index=pd.read_csv(proc/'sample_index.csv');times=pd.to_datetime(index.decision_time_utc,utc=True)
    split,phase=experiment_split(times,json.loads(original_path.read_text()));(out/'split.json').write_text(json.dumps(split,indent=2))
    protocol=dict(dataset=str(proc.parent),split=split,arms={'baseline':1.0,'weighted':2.0},target_threshold=25.0,huber_delta=1.0,
      loss='sum(valid target weights * Huber)/sum(valid target weights); weight2 at >=25, otherwise1',
      seed=42,architecture='static TCN channels64 levels4 kernel3 dropout.15; identical architecture, batches, inputs, optimizer and train-only scaler policy',
      selection='unchanged global validation MAE, min improvement1e-4, patience15; no tail-based checkpoint picking',
      decision_gates=dict(pooled_high25_mae_relative_improvement_min=.10,pooled_recall25_absolute_gain_min=.05,global_mae_relative_increase_max=.05,false_alarm_rate25_absolute_increase_max=.01,winter_and_summer_recall25_no_decrease=True),
      interpretation='Development screening thresholds are proposed engineering tolerances, not scientifically established optimal values. Both arms must be retrained on the new split. No guarantee of success.',
      replication='Single paired seed is exploratory; favorable results require another preregistered paired seed before a strong conclusion.',
      confirmation='Development-only launcher never predicts test. 2026 has been repeatedly inspected and is not untouched; no confirmation access until development choices fixed and separately authorized.',
      availability='Retrospective ERA5 history and forecast/EEA delivery timing remain operational limitations. Objective gains alone do not certify an operational forecast.',
      rise_definition='Retrospective station-day peak rise >=max(3,.25*max(last originally observed issue PM25,1)); separate from earlier06–08 median event definition. Threshold onset means issue baseline<threshold and future target>=threshold.',
      no_training_or_downloads_during_preparation=True)
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    # Only training/development labels are summarized. Test labels are not selected.
    coverage=[]
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask'],Path('/tmp')) as d:
        for name in ['train','val']:
            for month in sorted(times[phase==name].dt.strftime('%Y-%m').unique()):
                rows=np.flatnonzero((phase==name)&(times.dt.strftime('%Y-%m').to_numpy()==month));n=0;high={t:0 for t in [15,25,35,50]}
                for begin in range(0,len(rows),4096):
                    r=rows[begin:begin+4096];y=d['y'][r];good=(d['y_mask'][r]>.5)&np.isfinite(y);n+=int(good.sum())
                    for threshold in high:high[threshold]+=int((good&(y>=threshold)).sum())
                coverage.append(dict(split=name,issue_month=month,station_days=len(rows),valid_hours=n,**{f'hours_ge{t}':v for t,v in high.items()}))
    pd.DataFrame(coverage).to_csv(out/'development_label_coverage.csv',index=False)
    selected=np.concatenate([np.flatnonzero(phase==s)[np.linspace(0,(phase==s).sum()-1,8,dtype=int)] for s in ['train','val']])
    smoke=out/'smoke_dataset'/'processed';smoke.mkdir(parents=True)
    arrays={};keys=['X_hist','X_hist_mask','X_weather_fc','X_weather_fc_mask','X_static_context','y','y_mask','station_idx','t0']
    # One streamed member at a time bounds scratch use; retained arrays have16 rows.
    for key in keys:
        with mapped_npz(proc/'samples_all_stations.npz',[key],Path('/tmp')) as d:arrays[key]=np.array(d[key][selected])
    require(np.array_equal(arrays['t0'],times.dt.tz_localize(None).to_numpy()[selected]),'Smoke time alignment mismatch')
    np.savez_compressed(smoke/'samples_all_stations.npz',**arrays);index.iloc[selected].to_csv(smoke/'sample_index.csv',index=False)
    tiny=split.copy()
    for s in ['train','val','test']:tiny[s+'_samples']=int((phase[selected]==s).sum())
    # Smoke has no test rows and is never accepted by the full launcher.
    (smoke/'smoke_only.json').write_text(json.dumps(dict(smoke_only=True,selected_source_rows=selected.tolist(),test_rows_selected=0),indent=2))
    result=forward_smoke(arrays,phase[selected]);(out/'smoke_results.json').write_text(json.dumps(result,indent=2))
    provenance=[manifest(proc/'samples_all_stations.npz'),manifest(proc/'sample_index.csv'),manifest(original_path),manifest(Path(__file__)),manifest(Path('train_pm25_tcn.py')),manifest(Path('pm25_objective_metrics.py')),manifest(Path('run_pm25_objective_experiment.sh')),manifest(Path('compare_pm25_objective_experiment.py')),manifest(out/'protocol.json'),manifest(out/'split.json')]
    (out/'manifest.json').write_text(json.dumps(dict(provenance=provenance,smoke_only=False,prepared=True),indent=2))
    print('[prepared]',out,split,flush=True)


def forward_smoke(d,phase):
    import torch
    from torch.utils.data import DataLoader
    from train_pm25_tcn import PMDataset,PM25TCN,calendar_features,fit_scaler,fit_static_scaler,masked_loss
    from audit_pm25_expanded import last_observed
    from pm25_objective_metrics import validation_diagnostics
    torch.set_num_threads(2);torch.manual_seed(42);rows=np.flatnonzero(phase=='train');val=np.flatnonzero(phase=='val')
    hm,hs,_=fit_scaler(d['X_hist'],d['X_hist_mask'],rows);fm,fs,_=fit_scaler(d['X_weather_fc'],d['X_weather_fc_mask'],rows);sm,ss=fit_static_scaler(d['X_static_context'],rows)
    ds=PMDataset(val,d['X_hist'],d['X_hist_mask'],d['X_weather_fc'],d['X_weather_fc_mask'],d['station_idx'],calendar_features(d['t0']),d['X_static_context'],None,d['y'],d['y_mask'],hm,hs,fm,fs,sm,ss)
    model=PM25TCN(n_stations=int(d['station_idx'].max())+1,static_context_dim=d['X_static_context'].shape[1],channels=64,levels=4,kernel_size=3,dropout=.15);model.eval()
    batch=next(iter(DataLoader(ds,batch_size=8,num_workers=0)))
    with torch.no_grad():
        pred=model(*batch[:8]);base,_=last_observed(d['X_hist'][val,:,0],d['X_hist_mask'][val,:,0])
        table=validation_diagnostics(batch[8].numpy(),pred.numpy(),batch[9].numpy(),d['t0'][val],base)
        losses={name:float(masked_loss(pred,batch[8],batch[9],elevated_weight=w)) for name,w in [('baseline',1),('weighted',2)]}
    require(pred.shape==(8,24) and torch.isfinite(pred).all() and all(np.isfinite(v) for v in losses.values()),'Smoke failed')
    return dict(status='passed',device='CPU',train_samples=8,val_samples=8,test_samples=0,forward_shape=list(pred.shape),losses=losses,diagnostic_groups=len(table),optimizer_steps=0,checkpoint_loaded=False,scientific_performance=False,cuda_available=torch.cuda.is_available())

if __name__=='__main__':main()
