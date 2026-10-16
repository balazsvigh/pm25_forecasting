#!/usr/bin/env python3
"""Describe false-alarm timing relative to observed high hours; no thresholds fitted."""
import argparse,json
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import require,manifest


def timing_category(y,valid,positions,leads):
    high=valid&(y>=25);any_=high.any(1);first=np.argmax(high,axis=1)+1;last=y.shape[1]-np.argmax(high[:,::-1],axis=1)
    pos=np.asarray(positions);leads=np.asarray(leads)
    return np.where(~any_[pos],'no_observed_high',np.where(leads<first[pos],'before_first_high',np.where(leads>last[pos],'after_last_high','between_observed_highs')))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--audit-dir',type=Path,required=True);args=p.parse_args();out=args.audit_dir
    require(not (out/'false_alarm_timing.csv').exists(),'Timing output exists')
    changes=pd.read_csv(out/'changed_hours_25.csv');days=pd.read_csv(out/'station_day_changes.csv')
    source=Path('results/objective_experiment_runs_20261010/baseline/validation_predictions.npz')
    with np.load(source,allow_pickle=False) as z:y=z['y_val'];mask=z['y_val_mask'];times=z['t0_val']
    require(len(days)==len(y) and np.all(np.diff(days.dataset_row)>0),'Day alignment mismatch')
    require(np.array_equal(pd.to_datetime(days.t0).to_numpy(),times),'Issue times differ')
    f=changes[changes.transition=='new_false_alarm'].copy();pos=np.searchsorted(days.dataset_row.to_numpy(),f.dataset_row.to_numpy());require(np.array_equal(days.dataset_row.to_numpy()[pos],f.dataset_row),'Changed-row alignment mismatch')
    valid=(mask>.5)&np.isfinite(y);lead=f.lead_h.to_numpy(int)
    require(np.array_equal(y[pos,lead-1],f.true_pm25.to_numpy(dtype=y.dtype)),'Changed target mismatch')
    f['timing_category']=timing_category(y,valid,pos,lead);f['full_horizon_observed']=valid[pos].all(1);f['fresh_issue']=f.issue_age_hours==0
    rows=[]
    for cohort,g in [('all',f),('fresh_issue_and_full_horizon',f[f.fresh_issue&f.full_horizon_observed])]:
        for dimension,values in [('all',np.full(len(g),'all')),('season',g.season.to_numpy()),('issue_status',g.issue_status.to_numpy())]:
            for group in np.unique(values):
                part=g[values==group]
                for timing,h in part.groupby('timing_category'):
                    rows.append(dict(cohort=cohort,dimension=dimension,group=group,timing_category=timing,hours=len(h),cohort_group_hours=len(part),fraction=len(h)/len(part),true_mean=float(h.true_pm25.mean()),predicted_mean=float(h.weighted_pred.mean())))
    pd.DataFrame(rows).to_csv(out/'false_alarm_timing.csv',index=False)
    f.to_csv(out/'new_false_alarm_timing_hours.csv',index=False)
    (out/'timing_provenance.json').write_text(json.dumps(dict(provenance=[manifest(Path(__file__)),manifest(source),manifest(out/'changed_hours_25.csv'),manifest(out/'station_day_changes.csv')],limits='Before/between/after refer only to observed high target hours in this24h window. Missing target intervals and out-of-window pollution can obscure event boundaries. Complete-horizon/fresh-issue sensitivity is separate. These are false-alarm hours, not episode counts.'),indent=2))
    print(pd.DataFrame(rows).query("dimension == 'all'").to_string(index=False))

if __name__=='__main__':main()
