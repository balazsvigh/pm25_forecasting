#!/usr/bin/env python3
"""Compare matched future-weather ablations with original-observation persistence.
Strict row alignment, common labels, date-cluster bootstrap and conditional metrics.
"""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz, release_pages, require, last_observed, metrics, validate_run, manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset-dir',type=Path,required=True)
    p.add_argument('--runs-dir',type=Path,required=True)
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--bootstrap-replicates',type=int,default=1000)
    p.add_argument('--seed',type=int,default=42)
    a=p.parse_args();require(not a.out_dir.exists(),'Output exists; choose a new directory')
    require(a.bootstrap_replicates>0,'bootstrap-replicates must be positive')
    proc=a.dataset_dir/'processed';idx=pd.read_csv(proc/'sample_index.csv')
    times=pd.to_datetime(idx.decision_time_utc,utc=True)
    split=json.loads((proc/'split.json').read_text())
    rows=np.flatnonzero(((times>=pd.Timestamp(split['test_start'],tz='UTC')) & (times<=pd.Timestamp(split['test_end'],tz='UTC'))).to_numpy())
    predictions={}; configs={}
    for name in ('temperature_only','full'):
        path=a.runs_dir/name
        require(json.loads((path/'split.json').read_text())==split,'Run split differs from cohort')
        configs[name]=json.loads((path/'summary.json').read_text())['config']
        require(configs[name]['forecast_inputs']==name,'Run forecast variant is mislabeled')
    other_keys=set(configs['full'])-{'forecast_inputs','out_dir'}
    require(all(configs['full'][k]==configs['temperature_only'].get(k) for k in other_keys),'Run configurations differ beyond ablation/output path')
    with mapped_npz(proc/'samples_all_stations.npz',['t0','station_idx','y','y_mask','X_hist','X_hist_mask'],Path('/tmp')) as d:
        for name in ('temperature_only','full'):
            with np.load(a.runs_dir/name/'test_predictions.npz',allow_pickle=False) as z:
                validate_run(z,d,rows);predictions[name]=z['pred_tcn']
        y=d['y'][rows].copy();mask=d['y_mask'][rows].copy()
        baseline=np.full(len(rows),np.nan,dtype=np.float32);age=np.full(len(rows),np.nan)
        for start in range(0,len(rows),2048):
            rr=rows[start:start+2048]
            baseline[start:start+len(rr)],age[start:start+len(rr)]=last_observed(d['X_hist'][rr,:,0],d['X_hist_mask'][rr,:,0])
            release_pages(d['X_hist'],d['X_hist_mask'])
    predictions['persistence']=np.broadcast_to(baseline[:,None],y.shape)
    common=(mask>0)&np.isfinite(y)
    for pred in predictions.values():common &= np.isfinite(pred)
    selectors=[('all','all',np.ones(y.shape,dtype=bool))]
    for h in range(24):selectors.append(('horizon',str(h+1),np.broadcast_to((np.arange(24)==h),y.shape)))
    for dim,values in [('country',idx.country.iloc[rows].to_numpy()),('month',times.iloc[rows].dt.strftime('%Y-%m').to_numpy())]:
        for value in sorted(set(values)):selectors.append((dim,value,np.broadcast_to((values==value)[:,None],y.shape)))
    for low,high in zip([0,5,10,15,25,35,50],[5,10,15,25,35,50,np.inf]):
        selectors.append(('concentration',f'{low}-{high}',(y>=low)&(y<high)))
    scores=[];events=[]
    for dim,group,selected in selectors:
        for name,pred in predictions.items():scores.append(dict(model=name,dimension=dim,group=group,**metrics(y,pred,common&selected)))
    for threshold in (15,25,35,50):
        for category,selected in [('all',np.ones_like(common)),('pre_existing_high',np.broadcast_to((baseline>=threshold)[:,None],y.shape)),('post_issue_crossing',np.broadcast_to((baseline<threshold)[:,None],y.shape))]:
            valid=common&selected;truth=y[valid]>=threshold
            for name,pred in predictions.items():
                forecast=pred[valid]>=threshold
                tp=int((truth&forecast).sum());fp=int((~truth&forecast).sum());fn=int((truth&~forecast).sum())
                events.append(dict(model=name,threshold=threshold,category=category,n=int(valid.sum()),true_high_hours=int(truth.sum()),tp=tp,fp=fp,fn=fn,
                    precision=tp/(tp+fp) if tp+fp else np.nan,recall=tp/(tp+fn) if tp+fn else np.nan,
                    **{'high_'+k:v for k,v in metrics(y,pred,valid&(y>=threshold)).items()}))
    # Paired resampling of issue dates keeps all stations and 24 horizons together.
    difference=np.where(common,np.abs(predictions['full'].astype(float)-y)-np.abs(predictions['temperature_only'].astype(float)-y),0).sum(axis=1)
    daily=pd.DataFrame({'date':times.iloc[rows].dt.strftime('%Y-%m-%d').to_numpy(),'difference_sum':difference,'labels':common.sum(axis=1)}).groupby('date').sum()
    rng=np.random.default_rng(a.seed);boot=[]
    for _ in range(a.bootstrap_replicates):
        chosen=rng.integers(0,len(daily),len(daily));sample=daily.iloc[chosen]
        boot.append(sample.difference_sum.sum()/sample.labels.sum())
    require(common.any(),'No common labels')
    result=dict(common_labels=int(common.sum()),test_samples=len(rows),missing_persistence_samples=int(np.isnan(baseline).sum()),
        stale_persistence_samples=int((age>0).sum()),paired_mae_full_minus_temperature_only=float(difference.sum()/common.sum()),
        date_cluster_bootstrap_ci95=list(np.quantile(boot,[.025,.975])),bootstrap_replicates=a.bootstrap_replicates,
        caveat='Date-cluster interval does not capture training-seed variability or long multi-day dependence. Single-seed comparison.',
        smoke_only=json.loads((proc/'cohort_manifest.json').read_text())['smoke_only'],
        provenance=[manifest(proc/'cohort_manifest.json'),manifest(Path(__file__))]+[manifest(a.runs_dir/n/'test_predictions.npz') for n in ('full','temperature_only')])
    a.out_dir.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(scores).to_csv(a.out_dir/'metrics.csv',index=False);pd.DataFrame(events).to_csv(a.out_dir/'threshold_metrics.csv',index=False)
    (a.out_dir/'comparison.json').write_text(json.dumps(result,indent=2))
    text='# Matched forecast-weather comparison\n\n'
    if result['smoke_only']:text+='**SMOKE TEST ONLY: tiny models and samples; not scientific performance evidence.**\n\n'
    text+='```text\n'+pd.DataFrame(scores).query("dimension == 'all'").to_string(index=False)+'\n```\n\n'
    text+=json.dumps(result,indent=2)+'\n\nPersistence uses the last original finite observation, including 08 UTC when observed. All scores use common target labels. Threshold categories are retrospective hourly crossings, not distinct episodes. Both variants retain identical historical weather and AQ, static context, six forecast channels, splits, hyperparameters and seed; temperature-only disables five future forecast values and masks. Full-weather cohort eligibility is a retrospective availability condition, not all-case deployment coverage.\n'
    (a.out_dir/'report.md').write_text(text)
    print(pd.DataFrame(scores).query("dimension == 'all'").to_string(index=False))


if __name__=='__main__':main()
