#!/usr/bin/env python3
"""Validation-only ranking diagnostic. No fitting, training, test reads or downloads."""
import argparse,json,os
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,manifest,require
from replicate_pm25_event_enrichment import markdown_table

BUDGETS=[.001,.005,.01,.02,.05,.10]
MODELS=['baseline','weighted','persistence']


def ranked_curve(truth,scores):
    """All deterministic >= cutoffs, keeping tied scores together."""
    truth=np.asarray(truth,dtype=bool);scores=np.asarray(scores)
    require(truth.ndim==scores.ndim==1 and len(truth)==len(scores) and len(scores)>0,'Invalid curve inputs')
    require(np.isfinite(scores).all(),'Nonfinite scores')
    order=np.argsort(-scores,kind='stable');s=scores[order];t=truth[order]
    ends=np.r_[np.flatnonzero(s[:-1]!=s[1:]),len(s)-1]
    cumulative=np.cumsum(t,dtype=np.int64);tp=np.r_[0,cumulative[ends]];fp=np.r_[0,ends+1-cumulative[ends]]
    thresholds=np.r_[np.inf,s[ends]];positive=int(truth.sum());negative=len(truth)-positive
    recall=tp/positive if positive else np.full(len(tp),np.nan);fpr=fp/negative if negative else np.full(len(fp),np.nan)
    precision=np.divide(tp,tp+fp,out=np.ones(len(tp),float),where=(tp+fp)>0)
    auc=float(np.sum(np.diff(fpr)*(recall[1:]+recall[:-1])*.5)) if positive and negative else np.nan
    ap=float(np.sum(np.diff(recall)*precision[1:])) if positive else np.nan
    return dict(threshold=thresholds,tp=tp,fp=fp,recall=recall,fpr=fpr,precision=precision,positive=positive,negative=negative,roc_auc=auc,average_precision=ap)


def operating_point(curve,budget,max_fp=None):
    require(0<=budget<=1,'False-alarm budget outside[0,1]')
    if max_fp is None:max_fp=int(np.floor(budget*curve['negative']+1e-9))
    i=int(np.searchsorted(curve['fp'],max_fp,side='right')-1)
    return dict(score_cutoff=float(curve['threshold'][i]),tp=int(curve['tp'][i]),fp=int(curve['fp'][i]),recall=float(curve['recall'][i]),precision=float(curve['precision'][i]),achieved_fpr=float(curve['fpr'][i]),max_fp=int(max_fp))


def conditional_intervals(truth,valid,scores,points,times,stations,replicates):
    """Paired station/block CIs at fixed full-cohort selected cutoffs, not reoptimized."""
    budgets=sorted(set(p['budget_name'] for p in points));lookup={(p['model'],p['budget_name']):p for p in points};n=len(truth)
    positive=(truth&valid).sum(1).astype(float);negative=(~truth&valid).sum(1).astype(float)
    counts=np.zeros((n,len(budgets),3,2),float)
    for j,budget in enumerate(budgets):
        for k,model in enumerate(MODELS):
            alarm=scores[model]>=lookup[model,budget]['score_cutoff']
            counts[:,j,k,0]=(alarm&valid&truth).sum(1);counts[:,j,k,1]=(alarm&valid&~truth).sum(1)
    _,si=np.unique(stations,return_inverse=True);raw=(pd.DatetimeIndex(times)-pd.Timestamp('2025-01-01')).total_seconds()//(86400*3);_,bi=np.unique(raw,return_inverse=True)
    ns=int(si.max()+1);nd=int(bi.max()+1);rows=[];samples=[];rng=np.random.default_rng(42)
    if ns>=5 and nd>=5:
        flat=counts.reshape(n,-1)
        for _ in range(replicates):
            sw=np.bincount(rng.integers(0,ns,ns),minlength=ns);dw=np.bincount(rng.integers(0,nd,nd),minlength=nd);w=sw[si]*dw[bi]
            den=np.array([w@positive,w@negative]);total=(w@flat).reshape(len(budgets),3,2)
            values=np.divide(total,den,out=np.full_like(total,np.nan),where=den>0);samples.append(values[:,1:]-values[:,0,None])
    draws=np.asarray(samples)
    for j,budget in enumerate(budgets):
        for k,model in enumerate(MODELS[1:]):
            p=lookup[model,budget];base=lookup['baseline',budget]
            rec=dict(budget_name=budget,comparison=model+' minus baseline',recall_difference=p['recall']-base['recall'],fpr_difference=p['achieved_fpr']-base['achieved_fpr'],stations=ns,date_blocks=nd)
            for axis,name in [(0,'recall'),(1,'fpr')]:
                vals=draws[:,j,k,axis] if len(draws) else np.array([]);vals=vals[np.isfinite(vals)];rec[name+'_valid_replicates']=len(vals)
                rec[name+'_ci_low'],rec[name+'_ci_high']=map(float,np.quantile(vals,[.025,.975])) if len(vals)>=.8*replicates else (np.nan,np.nan)
            rows.append(rec)
    return pd.DataFrame(rows)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--replicates',type=int,default=500)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose a new path');require(args.replicates>=100,'At least100 bootstrap draws')
    out=args.out_dir;out.mkdir(parents=True);(out/'curves').mkdir()
    definition=dict(truth_threshold=25,budgets=BUDGETS,extra_budget='baseline native25 empirical FPR in each cohort',tie_policy='deterministic score>=cutoff, keep all ties, no interpolation/randomization; maximum attainable recall under same FP-count ceiling',
       cohorts=['all','winter','spring','summer','autumn'],scores='unscaled concentration forecasts and last originally observed history PM25; not probabilities',
       limits='Retrospective in-sample validation ranking, with checkpoints already selected by these validation labels. Cohort-specific cutoffs chosen on the same data are descriptive/optimistic, not calibrated deployment thresholds. Original frozen point25 screen remains failed. Common labels for all3 models exclude missing persistence baselines. Single paired seed; no test evaluation. Conditional station/3-day-block CIs fix full-cohort selected cutoffs; cutoffs are NOT reselected and FPRs need not stay matched in resamples. No confidence intervals for AUC/AP or oracle matched-budget maxima. No calibration/model fitting or new weight/checkpoint search.')
    (out/'diagnostic_definition.json').write_text(json.dumps(definition,indent=2))
    root=Path('results/objective_experiment_runs_20261010');prepared=Path('results/objective_experiment_prepared_20261010');previous=Path('results/objective_prediction_changes_20261014')
    # Reuse independently certified issue observations only if all prior inputs are unchanged.
    certification=json.loads((previous/'metadata.json').read_text())
    for entry in certification['provenance']:
        path=Path(entry['path']);st=path.stat();require(st.st_size==entry['bytes'] and st.st_mtime_ns==entry['mtime_ns'],'Prior observation certification stale: '+str(path))
    arrays={};configs=[];provenance=[manifest(Path(__file__)),manifest(out/'diagnostic_definition.json'),manifest(previous/'metadata.json')]
    for model in ['baseline','weighted']:
        run=root/model;summary=json.loads((run/'summary.json').read_text());configs.append(summary['config'])
        require(summary['test_evaluated'] is False and summary['test'] is None,'Confirmation evaluated')
        with np.load(run/'validation_predictions.npz',allow_pickle=False) as z:arrays[model]={k:z[k] for k in z.files}
        provenance.extend([manifest(run/f) for f in ['summary.json','split.json','scalers.json','validation_predictions.npz']])
    require({k for k in set(configs[0])|set(configs[1]) if configs[0].get(k)!=configs[1].get(k)}<= {'out_dir','elevated_weight'},'Uncontrolled model configs')
    require((root/'baseline'/'scalers.json').read_bytes()==(root/'weighted'/'scalers.json').read_bytes(),'Scalers differ')
    a=arrays['baseline'];b=arrays['weighted']
    for k in a:
        if k!='pred_tcn':require(np.array_equal(a[k],b[k],equal_nan=True),'Arm mismatch: '+k)
    y=a['y_val'];mask=a['y_val_mask'];times=a['t0_val'];stations=a['station_idx_val'];issue=a['issue_pm25']
    require(y.shape==mask.shape==a['pred_tcn'].shape==b['pred_tcn'].shape and y.shape[1]==24,'Shape mismatch')
    require(np.isfinite(a['pred_tcn']).all() and np.isfinite(b['pred_tcn']).all(),'Nonfinite model scores')
    split=json.loads((prepared/'split.json').read_text());require(json.loads((root/'baseline'/'split.json').read_text())==split==json.loads((root/'weighted'/'split.json').read_text()),'Split mismatch')
    proc=Path(configs[0]['dataset_dir'])/'processed';index=pd.read_csv(proc/'sample_index.csv',usecols=['decision_time_utc']);it=pd.to_datetime(index.decision_time_utc,utc=True).dt.tz_localize(None).to_numpy()
    selected=np.flatnonzero((it>=np.datetime64(split['val_start']))&(it<=np.datetime64(split['val_end'])))
    require(len(selected)==len(y)==split['val_samples'] and np.array_equal(times,it[selected]),'Validation time alignment')
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask','t0','station_idx'],Path('/tmp')) as d:
        for key,expected in [('y',y),('y_mask',mask),('t0',times),('station_idx',stations)]:require(np.array_equal(d[key][selected],expected,equal_nan=True),'Source mismatch: '+key)
    original=(mask>.5)&np.isfinite(y);valid=original&np.isfinite(issue[:,None]);truth=y>=25
    season=np.array(['winter' if m in [12,1,2] else 'spring' if m in [3,4,5] else 'summer' if m in [6,7,8] else 'autumn' for m in pd.DatetimeIndex(times).month])
    scores=dict(baseline=a['pred_tcn'],weighted=b['pred_tcn'],persistence=np.broadcast_to(issue[:,None],y.shape))
    coverage=[];metrics=[];allpoints=[];intervals=[];shifts=[]
    for cohort,rows in [('all',np.ones(len(y),bool))]+[(s,season==s) for s in ['winter','spring','summer','autumn']]:
        print('[ranking] '+cohort,flush=True)
        vv=valid[rows];tt=truth[rows];active=vv.any(1);yy=y[rows];n=int(vv.sum());positive=int((vv&tt).sum());negative=n-positive
        coverage.append(dict(cohort=cohort,station_days=int(rows.sum()),common_station_days=int(active.sum()),original_valid_hours=int(original[rows].sum()),common_hours=n,excluded_hours=int(original[rows].sum()-n),positive_hours=positive,negative_hours=negative,prevalence=positive/n,missing_persistence_days=int((~np.isfinite(issue[rows])).sum()),stale_persistence_days=int((a['issue_age_hours'][rows]>0).sum())))
        basealarm=scores['baseline'][rows]>=25;native_fp=int((basealarm&vv&~tt).sum());points=[]
        local_scores={model:score[rows] for model,score in scores.items()}
        for model,score in local_scores.items():
            curve=ranked_curve(tt[vv],score[vv]);alarm=score>=25;tp=int((alarm&vv&tt).sum());fp=int((alarm&vv&~tt).sum())
            metrics.append(dict(cohort=cohort,model=model,positive_hours=positive,negative_hours=negative,prevalence=positive/n,roc_auc=curve['roc_auc'],average_precision=curve['average_precision'],native25_tp=tp,native25_fp=fp,native25_recall=tp/positive,native25_fpr=fp/negative,native25_precision=tp/(tp+fp) if tp+fp else np.nan))
            np.savez_compressed(out/'curves'/f'{cohort}_{model}.npz',score_cutoff=curve['threshold'],tp=curve['tp'],fp=curve['fp'],positive=np.array(positive),negative=np.array(negative))
            for budget in BUDGETS:
                points.append(dict(cohort=cohort,model=model,budget_name=f'fpr_{budget:g}',fpr_budget=budget,**operating_point(curve,budget)))
            points.append(dict(cohort=cohort,model=model,budget_name='baseline_native25_fpr',fpr_budget=native_fp/negative,**operating_point(curve,native_fp/negative,max_fp=native_fp)))
            del curve
        allpoints.extend(points)
        intervals.append(conditional_intervals(tt[active],vv[active],{k:v[active] for k,v in local_scores.items()},points,times[rows][active],stations[rows][active],args.replicates).assign(cohort=cohort))
        shift=local_scores['weighted'].astype(float)-local_scores['baseline'];shifts.append(dict(cohort=cohort,mean_shift=float(shift[vv].mean()),median_shift=float(np.median(shift[vv])),fraction_raised=float((shift[vv]>0).mean()),mean_shift_true_high=float(shift[vv&tt].mean()),mean_shift_true_low=float(shift[vv&~tt].mean())))
    c=pd.DataFrame(coverage);m=pd.DataFrame(metrics);o=pd.DataFrame(allpoints);ci=pd.concat(intervals,ignore_index=True)
    c.to_csv(out/'common_coverage.csv',index=False);m.to_csv(out/'ranking_metrics.csv',index=False);o.to_csv(out/'matched_fpr_points.csv',index=False);ci.to_csv(out/'fixed_cutoff_paired_intervals.csv',index=False);pd.DataFrame(shifts).to_csv(out/'score_shifts.csv',index=False)
    delta=o.pivot(index=['cohort','budget_name','fpr_budget'],columns='model',values='recall').reset_index();delta['weighted_minus_baseline']=delta.weighted-delta.baseline;delta['persistence_minus_baseline']=delta.persistence-delta.baseline;delta.to_csv(out/'matched_recall_differences.csv',index=False)
    provenance.extend([manifest(proc/f) for f in ['samples_all_stations.npz','sample_index.csv']]);provenance.extend([manifest(prepared/'protocol.json'),manifest(prepared/'split.json'),manifest(root/'comparison'/'decision.json')]);(out/'metadata.json').write_text(json.dumps(dict(definition=definition,provenance=provenance,issue_baseline_verification='Reused Oct14 independent original-history-mask certification, with every certified input unchanged; y/mask/times/stations rechecked directly here.'),indent=2))
    plot(out,m)
    report='# Validation discrimination diagnostic\n\n## Common coverage\n\n'+markdown_table(c.round(6))+'\n\n## Ranking metrics and native score25 points\n\n'+markdown_table(m.round(5))+'\n\n## Recall at baseline native25 false-alarm ceiling\n\n'+markdown_table(o[o.budget_name=='baseline_native25_fpr'][['cohort','model','fpr_budget','achieved_fpr','score_cutoff','recall','precision']].round(5))+'\n\n## Matched-budget recall differences\n\n'+markdown_table(delta.round(5))+'\n\n## Interpretation limits\n\n'+definition['limits']+'\n\nAverage precision uses non-interpolated recall increments. ROC AUC uses trapezoids through complete tied-score groups. Exact attainable deterministic cutoffs can leave some budget unused, especially persistence; achieved FPR is reported. Cohorts share identical labels across all3 models. Seasons use issue-month UTC; hourly observations are dependent, not independent episodes. Full exact TP/FP/score curves are saved; plotting is thinned only for rendering. There is no probability calibration and concentration scores are not exceedance probabilities.\n\n[ROC curves](roc_curves.png) (FPR0–15% view), [precision–recall curves](precision_recall_curves.png). Circles mark native score25; PR dashed lines show cohort prevalence.\n'
    (out/'report.md').write_text(report);print('[ranking] complete '+str(out/'report.md'),flush=True)


def plot(out,metrics):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for kind,filename in [('roc','roc_curves.png'),('pr','precision_recall_curves.png')]:
        fig,axes=plt.subplots(2,3,figsize=(15,9))
        fig.subplots_adjust(left=.065,right=.985,bottom=.075,top=.90,wspace=.27,hspace=.32)
        for ax,cohort in zip(axes.flat,['all','winter','spring','summer','autumn']):
            for model in MODELS:
                with np.load(out/'curves'/f'{cohort}_{model}.npz') as z:tp=z['tp'];fp=z['fp'];positive=int(z['positive']);negative=int(z['negative'])
                r=tp/positive;f=fp/negative;p=np.divide(tp,tp+fp,out=np.ones(len(tp),float),where=tp+fp>0)
                idx=np.unique(np.r_[0,np.linspace(0,len(tp)-1,min(5000,len(tp)),dtype=int),len(tp)-1]);row=metrics[(metrics.cohort==cohort)&(metrics.model==model)].iloc[0]
                if kind=='roc':ax.plot(f[idx],r[idx],label=f"{model} AUC={row.roc_auc:.3f}");ax.scatter(row.native25_fpr,row.native25_recall,s=20);ax.set(xlim=(0,.15),xlabel='False-alarm rate',ylabel='Recall')
                else:ax.plot(r[idx],p[idx],label=f"{model} AP={row.average_precision:.3f}");ax.scatter(row.native25_recall,row.native25_precision,s=20);ax.set(xlim=(0,1),xlabel='Recall',ylabel='Precision')
            if kind=='pr':ax.axhline(row.prevalence,color='gray',ls=':')
            ax.set(title=cohort,ylim=(0,1.02));ax.legend(fontsize=8)
        axes.flat[-1].axis('off');fig.suptitle('Validation ≥25 ranking; shared observed hours; descriptive, not calibrated probabilities')
        fig.savefig(out/filename,dpi=150);plt.close(fig)

if __name__=='__main__':main()
