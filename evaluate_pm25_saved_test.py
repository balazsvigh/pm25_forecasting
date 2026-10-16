"""Strict saved-test evaluation for enriched station-days; no model execution."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,release_pages,require,last_observed,validate_run


def test_positions(test_rows,requested):
    test_rows=np.asarray(test_rows);requested=np.asarray(requested)
    require(len(test_rows)>0 and np.all(np.diff(test_rows)>0),'Test row indices must be nonempty, sorted and unique')
    require(len(np.unique(requested))==len(requested),'Duplicate requested dataset rows')
    pos=np.searchsorted(test_rows,requested)
    require(np.all(pos<len(test_rows)),'Requested row is outside saved test split')
    require(np.array_equal(test_rows[pos],requested),'Requested row is outside saved test split')
    return pos


def hourly_counts(y,p,valid,threshold):
    valid=valid&np.isfinite(y)&np.isfinite(p)
    truth=y>=threshold;forecast=p>=threshold
    return dict(tp=int((valid&truth&forecast).sum()),fp=int((valid&~truth&forecast).sum()),
                fn=int((valid&truth&~forecast).sum()),tn=int((valid&~truth&~forecast).sum()))


def saved_test_evaluation(all_days,dataset,run,out):
    split=json.loads((run/'split.json').read_text())
    idx=pd.read_csv(dataset/'processed'/'sample_index.csv',usecols=['station_id','decision_time_utc'])
    issue=pd.to_datetime(idx.decision_time_utc,utc=True)
    test_rows=np.flatnonzero(((issue>=pd.Timestamp(split['test_start'],tz='UTC'))&(issue<=pd.Timestamp(split['test_end'],tz='UTC'))).to_numpy())
    require(len(test_rows)==split['test_samples'],'Saved split sample count mismatch')
    selected=all_days.dataset_row.to_numpy(dtype=np.int64);pos=test_positions(test_rows,selected)
    require(np.array_equal(idx.station_id.iloc[selected].to_numpy(),all_days.station_id.to_numpy()),'Selected station mismatch')
    require(np.array_equal(issue.iloc[selected].to_numpy(),pd.to_datetime(all_days.decision_time_utc,utc=True).to_numpy()),'Selected issue mismatch')
    keys=['t0','station_idx','y','y_mask','X_hist','X_hist_mask']
    with mapped_npz(dataset/'processed'/'samples_all_stations.npz',keys,Path('/tmp')) as d:
        require(np.array_equal(d['t0'][test_rows],issue.dt.tz_localize(None).to_numpy()[test_rows]),'Dataset CSV/NPZ test issue mismatch')
        stations=pd.read_csv(dataset/'processed'/'stations.csv',usecols=['station_id','station_idx_global'])
        require(not stations.station_id.duplicated().any(),'Duplicate global station IDs')
        expected=idx.station_id.iloc[test_rows].map(stations.set_index('station_id').station_idx_global)
        require(expected.notna().all() and np.array_equal(expected.to_numpy(),d['station_idx'][test_rows]),'Dataset CSV/NPZ global station mapping mismatch')
        with np.load(run/'test_predictions.npz',allow_pickle=False) as z:
            # Certify the entire saved test file, not only chosen case peaks.
            validate_run(z,d,test_rows)
            y=z['y_test'][pos];mask=z['y_test_mask'][pos];prediction=z['pred_tcn'][pos]
        base=np.full(len(selected),np.nan,dtype=np.float32);age=np.full(len(selected),np.nan)
        for begin in range(0,len(selected),2048):
            rows=selected[begin:begin+2048]
            base[begin:begin+len(rows)],age[begin:begin+len(rows)]=last_observed(d['X_hist'][rows,:,0],d['X_hist_mask'][rows,:,0])
            release_pages(d['X_hist'],d['X_hist_mask'])
    persistence=np.broadcast_to(base[:,None],y.shape)
    common=(mask>0)&np.isfinite(y)&np.isfinite(prediction)&np.isfinite(persistence)
    rows=[]
    for i,(_,source) in enumerate(all_days.iterrows()):
        peak=int(source.peak_lead_h)-1
        require(common[i,peak],'Missing prediction/target/persistence at source peak')
        require(np.isclose(y[i,peak],source.peak_pm25,atol=.002,rtol=1e-5),'Saved peak differs from source')
        if 'tcn_static_pred_at_true_peak' in source and np.isfinite(source.tcn_static_pred_at_true_peak):
            require(np.isclose(prediction[i,peak],source.tcn_static_pred_at_true_peak,atol=.002,rtol=1e-5),'Source model peak prediction mismatch')
        rec=dict(dataset_row=int(source.dataset_row),model_split='test',common_target_hours=int(common[i].sum()),
                 persistence_baseline=float(base[i]),persistence_age_hours=float(age[i]))
        for name,p in [('tcn',prediction),('persistence',persistence)]:
            error=p[i,common[i]].astype(float)-y[i,common[i]]
            rec[name+'_sample_mae']=float(np.abs(error).mean());rec[name+'_absolute_error_sum']=float(np.abs(error).sum())
            rec[name+'_squared_error_sum']=float(np.square(error).sum());rec[name+'_error_sum']=float(error.sum())
            rec[name+'_peak_underprediction']=float(y[i,peak]-p[i,peak]);rec[name+'_peak_under_by10']=float(y[i,peak]-p[i,peak]>=10)
            for threshold in [15,25,35,50]:
                rec.update({f'{name}_{key}_{threshold}':value for key,value in hourly_counts(y[i],p[i],common[i],threshold).items()})
        rec['paired_sample_mae_difference']=rec['tcn_sample_mae']-rec['persistence_sample_mae']
        rec['paired_peak_underprediction_difference']=rec['tcn_peak_underprediction']-rec['persistence_peak_underprediction']
        rows.append(rec)
    result=pd.DataFrame(rows);result.to_csv(out/'saved_test_model_errors.csv',index=False)
    np.savez_compressed(out/'aligned_test_predictions.npz',dataset_row=selected,y=y,y_mask=mask,common_mask=common,pred_tcn=prediction,persistence_baseline=base,persistence_age_hours=age)
    alignment=dict(entire_saved_test_verified=True,saved_test_samples=len(test_rows),selected_station_days=len(selected),
        original_valid_labels=int(((mask>0)&np.isfinite(y)).sum()),common_labels=int(common.sum()),
        missing_persistence_station_days=int(np.isnan(base).sum()),stale_persistence_station_days=int((age>0).sum()),
        source='saved test_predictions.npz; no checkpoint inference or training',persistence='last originally observed finite history PM2.5 at/before 08 UTC, excluding interpolation')
    (out/'test_alignment.json').write_text(json.dumps(alignment,indent=2))
    return result


def write_test_comparisons(all_days,rises,out,interval,replicates,block_days,seed):
    """All-case metrics include non-rises; rise/spatial strata are hindsight subsets."""
    scores=[];paired=[];thresholds=[]
    groups=[]
    for case,g in all_days.groupby('case',sort=True):groups.append((case,'all','all',g))
    for (case,bin_),g in rises.groupby(['case','rise_bin'],sort=True):groups.append((case,bin_,'all',g))
    for (case,status),g in rises.groupby(['case','spatial_50km'],sort=True):groups.append((case,'all_rises',status,g))
    for (case,bin_,status),g in rises.groupby(['case','rise_bin','spatial_50km'],sort=True):groups.append((case,bin_,status,g))
    for case,bin_,status,g in groups:
        n=int(g.common_target_hours.sum())
        for name in ['tcn','persistence']:
            scores.append(dict(case=case,rise_bin=bin_,spatial_group=status,model=name,station_days=len(g),valid_hours=n,
                hourly_mae=float(g[name+'_absolute_error_sum'].sum()/n),hourly_rmse=float(np.sqrt(g[name+'_squared_error_sum'].sum()/n)),
                hourly_bias=float(g[name+'_error_sum'].sum()/n),mean_peak_underprediction=float(g[name+'_peak_underprediction'].mean()),
                peak_under_by10_fraction=float(g[name+'_peak_under_by10'].mean())))
        paired.append(dict(case=case,rise_bin=bin_,spatial_group=status,
            **interval(g,'paired_sample_mae_difference',np.random.default_rng(seed),replicates,block_days)))
        if bin_=='all' and status=='all':
            for name in ['tcn','persistence']:
                for threshold in [15,25,35,50]:
                    counts={key:int(g[f'{name}_{key}_{threshold}'].sum()) for key in ['tp','fp','fn','tn']}
                    tp,fp,fn,tn=[counts[k] for k in ['tp','fp','fn','tn']]
                    thresholds.append(dict(case=case,model=name,threshold=threshold,**counts,
                        precision=tp/(tp+fp) if tp+fp else np.nan,recall=tp/(tp+fn) if tp+fn else np.nan,
                        f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else np.nan,false_alarm_rate=fp/(fp+tn) if fp+tn else np.nan))
    pd.DataFrame(scores).to_csv(out/'tcn_vs_persistence.csv',index=False)
    pd.DataFrame(paired).to_csv(out/'paired_model_comparisons.csv',index=False)
    pd.DataFrame(thresholds).to_csv(out/'all_case_threshold_metrics.csv',index=False)
    from plot_pm25_heldout import plot_heldout
    plot_heldout(out)
    return pd.DataFrame(scores),pd.DataFrame(paired)
