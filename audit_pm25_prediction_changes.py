#!/usr/bin/env python3
"""Read-only paired validation threshold transitions; no fitting or test evaluation."""
import argparse,json,os
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,release_pages,last_observed,manifest,require
from replicate_pm25_event_enrichment import markdown_table

TRANSITIONS=['both_correct_high','rescued_high','lost_high','both_missed_high','both_false_alarm','new_false_alarm','removed_false_alarm','both_correct_low']


def transitions(y,a,b,valid,threshold):
    truth=y>=threshold;aa=a>=threshold;bb=b>=threshold
    masks=[truth&aa&bb,truth&~aa&bb,truth&aa&~bb,truth&~aa&~bb,~truth&aa&bb,~truth&~aa&bb,~truth&aa&~bb,~truth&~aa&~bb]
    return {name:valid&m for name,m in zip(TRANSITIONS,masks)}


def baseline_status(base,threshold):
    return np.where(~np.isfinite(base),'unknown',np.where(base>=threshold,'already_high','below_threshold'))


def onset_rows(y,a,b,valid,base,age,threshold):
    high=valid&(y>=threshold);has=high.any(1)&np.isfinite(base)&(base<threshold);ix=np.flatnonzero(has)
    first=np.argmax(high,axis=1)[ix];rows=[]
    for i,h in zip(ix,first):
        record=dict(local_row=int(i),first_observed_high_h=int(h+1),complete_labels_through_first_high=bool(valid[i,:h+1].all()),issue_age_hours=float(age[i]))
        for name,p in [('baseline',a),('weighted',b)]:
            warning=np.flatnonzero(p[i]>=threshold)
            lead=int(warning[0]+1) if len(warning) else np.nan
            record.update({name+'_first_predicted_high_h':lead,name+'_high_at_first_observed_high':bool(p[i,h]>=threshold),name+'_onset_timing_error_h':lead-(h+1)})
        rows.append(record)
    return rows


def ratio_intervals(days,replicates=500):
    """Crossed station/3-day UTC block bootstrap for exact pooled ratios."""
    pairs=[('recall_difference','delta_tp','true_high_hours'),('false_alarm_rate_difference','delta_fp','true_low_hours'),('new_false_alarm_already_high_share','new_fp_already_high','new_false_alarm'),('rescued_high_below_issue_share','rescued_below_issue','rescued_high')]
    result=[]
    for group,g in [('all',days)]+[(s,days[days.season==s]) for s in ['winter','spring','summer','autumn']]:
        station,si=np.unique(g.station_id,return_inverse=True)
        blocks=((pd.to_datetime(g.t0,utc=True)-pd.Timestamp('2025-01-01',tz='UTC')).dt.total_seconds()//(86400*3)).to_numpy(int)
        unique,bi=np.unique(blocks,return_inverse=True);ns=len(station);nd=len(unique)
        for name,numerator,denominator in pairs:
            n=g[numerator].to_numpy(float);d=g[denominator].to_numpy(float);support=d>0;total=d.sum()
            r=dict(group=group,metric=name,denominator=int(total),estimate=float(n.sum()/total) if total else np.nan,ci_low=np.nan,ci_high=np.nan,valid_replicates=0,support_stations=g.loc[support,'station_id'].nunique(),support_blocks=len(np.unique(blocks[support])))
            if r['support_stations']>=5 and r['support_blocks']>=5:
                rng=np.random.default_rng(42);values=[]
                for _ in range(replicates):
                    sw=np.bincount(rng.integers(0,ns,ns),minlength=ns);dw=np.bincount(rng.integers(0,nd,nd),minlength=nd);w=sw[si]*dw[bi];den=np.dot(w,d)
                    if den:values.append(float(np.dot(w,n)/den))
                r['valid_replicates']=len(values)
                if len(values)>=.8*replicates:r['ci_low'],r['ci_high']=map(float,np.quantile(values,[.025,.975]))
            result.append(r)
    return pd.DataFrame(result)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--replicates',type=int,default=500)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose new directory');require(args.replicates>=100,'At least100 replicates')
    out=args.out_dir;out.mkdir(parents=True);root=Path('results/objective_experiment_runs_20261010');prepared=Path('results/objective_experiment_prepared_20261010')
    protocol=json.loads((prepared/'protocol.json').read_text());split=json.loads((prepared/'split.json').read_text());proc=Path(protocol['dataset'])/'processed'
    arrays={};configs=[];provenance=[manifest(Path(__file__)),manifest(prepared/'protocol.json'),manifest(prepared/'split.json'),manifest(root/'comparison'/'decision.json')]
    for arm,weight in [('baseline',1),('weighted',2)]:
        run=root/arm;s=json.loads((run/'summary.json').read_text());cfg=s['config'];configs.append(cfg)
        require(s['test_evaluated'] is False and s['test'] is None and not (run/'test_predictions.npz').exists(),'Confirmation was evaluated')
        require(cfg['development_only'] and cfg['elevated_weight']==weight and cfg['elevated_threshold']==25 and cfg['seed']==42,'Unexpected arm')
        require(json.loads((run/'split.json').read_text())==split,'Split mismatch')
        with np.load(run/'validation_predictions.npz',allow_pickle=False) as z:arrays[arm]={k:z[k] for k in z.files}
        provenance.extend([manifest(run/f) for f in ['summary.json','split.json','scalers.json','validation_predictions.npz']])
    require({k for k in configs[0] if configs[0].get(k)!=configs[1].get(k)}<= {'out_dir','elevated_weight'},'Uncontrolled config differences')
    require((root/'baseline'/'scalers.json').read_bytes()==(root/'weighted'/'scalers.json').read_bytes(),'Scaler mismatch')
    a=arrays['baseline'];b=arrays['weighted']
    for key in a:
        if key!='pred_tcn':require(np.array_equal(a[key],b[key],equal_nan=True),'Arm alignment: '+key)
    y=a['y_val'];mask=a['y_val_mask'];pa=a['pred_tcn'];pb=b['pred_tcn'];times=a['t0_val'];base=a['issue_pm25'];age=a['issue_age_hours']
    require(y.shape==pa.shape==pb.shape==mask.shape and y.shape[1]==24,'Shape mismatch');require(np.isfinite(pa).all() and np.isfinite(pb).all(),'Nonfinite predictions')
    valid=(mask>.5)&np.isfinite(y);n=len(y)
    index=pd.read_csv(proc/'sample_index.csv',usecols=['station_id','country','decision_time_utc']);it=pd.to_datetime(index.decision_time_utc,utc=True).dt.tz_localize(None).to_numpy()
    selected=np.flatnonzero((it>=np.datetime64(split['val_start']))&(it<=np.datetime64(split['val_end'])))
    require(len(selected)==n==split['val_samples'] and np.array_equal(it[selected],times),'Validation index alignment')
    stations=pd.read_csv(proc/'stations.csv').set_index('station_id');expected=index.station_id.iloc[selected].map(stations.station_idx_global).to_numpy()
    require(np.array_equal(expected,a['station_idx_val']),'Global station mapping mismatch')
    countries=index.country.iloc[selected].to_numpy();station_ids=index.station_id.iloc[selected].to_numpy();month=pd.DatetimeIndex(times).month.to_numpy();seasons=np.array(['winter' if m in [12,1,2] else 'spring' if m in [3,4,5] else 'summer' if m in [6,7,8] else 'autumn' for m in month])
    aggregates={};day_records=[];onsets=[];examples=[];changed_path=out/'changed_hours_25.csv'
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask','t0','station_idx','X_hist','X_hist_mask'],Path('/tmp')) as d:
        for begin in range(0,n,4096):
            end=min(begin+4096,n);r=selected[begin:end];sl=slice(begin,end);yy=y[sl];aa=pa[sl];bb=pb[sl];vv=valid[sl];bs=base[sl];ag=age[sl]
            for key,other in [('y',yy),('y_mask',mask[sl]),('t0',times[sl]),('station_idx',a['station_idx_val'][sl])]:require(np.array_equal(d[key][r],other,equal_nan=True),'Source alignment: '+key)
            observed,observed_age=last_observed(d['X_hist'][r,:,0],d['X_hist_mask'][r,:,0])
            require(np.array_equal(observed,bs,equal_nan=True) and np.array_equal(observed_age,ag,equal_nan=True),'Source issue observation mismatch')
            any_high=(vv&(yy>=25)).any(1)
            first_high=np.argmax(vv&(yy>=25),axis=1)+1
            for threshold in [15,25,35,50]:
                trans=transitions(yy,aa,bb,vv,threshold);status=baseline_status(bs,threshold)
                dimensions=[('all','all',np.ones(yy.shape,bool))]
                for dimension,values in [('season',seasons[sl]),('country',countries[sl]),('issue_status',status),('country_season',np.char.add(np.char.add(countries[sl].astype(str),'_'),seasons[sl].astype(str))),('issue_age',np.where(~np.isfinite(ag),'unknown',np.where(ag==0,'current','stale')))]:
                    for value in np.unique(values):dimensions.append((dimension,str(value),np.broadcast_to((values==value)[:,None],yy.shape)))
                for h in range(24):dimensions.append(('lead_h',str(h+1),np.broadcast_to(np.arange(24)==h,yy.shape)))
                for label,lo,hi in [('below10',-np.inf,10),('10-15',10,15),('15-20',15,20),('20-25',20,25),('25-35',25,35),('35-50',35,50),('50plus',50,np.inf)]:dimensions.append(('true_concentration',label,(yy>=lo)&(yy<hi)))
                for label,lo,hi in [('decline5plus',-np.inf,-5),('within5',-5,5),('rise5plus',5,np.inf)]:dimensions.append(('change_from_issue',label,np.isfinite(bs[:,None])&(yy-bs[:,None]>=lo)&(yy-bs[:,None]<hi)))
                for dimension,group,select in dimensions:
                    available=vv&select
                    for name,t in trans.items():
                        use=t&select;count=int(use.sum())
                        if not count:continue
                        key=(threshold,dimension,group,name);g=aggregates.setdefault(key,dict(hours=0,station_days=0,true_sum=0.,baseline_pred_sum=0.,weighted_pred_sum=0.,issue_sum=0.,known_issue_hours=0,baseline_ae_sum=0.,weighted_ae_sum=0.))
                        g['hours']+=count;g['station_days']+=int(use.any(1).sum());g['true_sum']+=float(yy[use].astype(float).sum());g['baseline_pred_sum']+=float(aa[use].astype(float).sum());g['weighted_pred_sum']+=float(bb[use].astype(float).sum());g['baseline_ae_sum']+=float(np.abs(aa[use].astype(float)-yy[use]).sum());g['weighted_ae_sum']+=float(np.abs(bb[use].astype(float)-yy[use]).sum())
                        known=use&np.isfinite(bs[:,None]);g['issue_sum']+=float(np.broadcast_to(bs[:,None],yy.shape)[known].astype(float).sum());g['known_issue_hours']+=int(known.sum())
                if threshold!=25:continue
                changed=np.zeros(yy.shape,bool)
                for name in ['rescued_high','lost_high','new_false_alarm','removed_false_alarm']:changed|=trans[name]
                ii,hh=np.where(changed);labels=np.full(yy.shape,'',dtype=object)
                for name,t in trans.items():labels[t]=name
                frame=pd.DataFrame(dict(dataset_row=r[ii],station_id=station_ids[sl][ii],country=countries[sl][ii],season=seasons[sl][ii],issue_time_utc=times[sl][ii],lead_h=hh+1,true_pm25=yy[ii,hh],baseline_pred=aa[ii,hh],weighted_pred=bb[ii,hh],issue_pm25=bs[ii],issue_age_hours=ag[ii],issue_status=status[ii],transition=labels[ii,hh],any_observed_high_in_horizon=any_high[ii],before_first_observed_high=any_high[ii]&((hh+1)<first_high[ii])))
                frame.to_csv(changed_path,mode='w' if begin==0 else 'a',header=(begin==0),index=False)
                for i in range(len(yy)):
                    record=dict(dataset_row=int(r[i]),station_id=station_ids[begin+i],country=countries[begin+i],season=seasons[begin+i],t0=str(times[begin+i]),issue_pm25=float(bs[i]),issue_age_hours=float(ag[i]),true_high_hours=int((vv[i]&(yy[i]>=25)).sum()),true_low_hours=int((vv[i]&(yy[i]<25)).sum()))
                    for name,t in trans.items():record[name]=int(t[i].sum())
                    record.update(delta_tp=record['rescued_high']-record['lost_high'],delta_fp=record['new_false_alarm']-record['removed_false_alarm'],new_fp_already_high=record['new_false_alarm'] if status[i]=='already_high' else 0,rescued_below_issue=record['rescued_high'] if status[i]=='below_threshold' else 0)
                    day_records.append(record)
                for rec in onset_rows(yy,aa,bb,vv,bs,ag,25):
                    i=rec.pop('local_row');rec.update(dataset_row=int(r[i]),station_id=station_ids[begin+i],season=seasons[begin+i],country=countries[begin+i]);onsets.append(rec)
            release_pages(*d.values())
            print(f'[changes] verified {end}/{n}',flush=True)
    rows=[]
    for (threshold,dimension,group,name),g in sorted(aggregates.items()):
        count=g['hours'];rows.append(dict(threshold=threshold,dimension=dimension,group=group,transition=name,**g,true_mean=g['true_sum']/count,baseline_pred_mean=g['baseline_pred_sum']/count,weighted_pred_mean=g['weighted_pred_sum']/count,issue_mean=g['issue_sum']/g['known_issue_hours'] if g['known_issue_hours'] else np.nan,baseline_mae=g['baseline_ae_sum']/count,weighted_mae=g['weighted_ae_sum']/count))
    summaries=pd.DataFrame(rows);summaries.to_csv(out/'transition_summary.csv',index=False)
    days=pd.DataFrame(day_records);days.to_csv(out/'station_day_changes.csv',index=False)
    onset=pd.DataFrame(onsets);onset.to_csv(out/'post_issue_onset_timing.csv',index=False)
    ci=ratio_intervals(days,args.replicates);ci.to_csv(out/'paired_uncertainty.csv',index=False)
    changes=pd.read_csv(changed_path);detail=[]
    for name,g in changes.groupby('transition'):
        detail.append(dict(transition=name,hours=len(g),station_days=g.dataset_row.nunique(),stations=g.station_id.nunique(),true_median=float(g.true_pm25.median()),baseline_pred_median=float(g.baseline_pred.median()),weighted_pred_median=float(g.weighted_pred.median()),issue_median=float(g.issue_pm25.median()),issue_known=int(g.issue_pm25.notna().sum()),already_high_hours=int((g.issue_status=='already_high').sum()),below_issue_hours=int((g.issue_status=='below_threshold').sum()),true_20_to25_hours=int(((g.true_pm25>=20)&(g.true_pm25<25)).sum()),later_observed_high_hours=int(g.before_first_observed_high.sum())))
    detail=pd.DataFrame(detail);detail.to_csv(out/'changed_hour_details.csv',index=False)
    onset_summary=[]
    for group,g in [('all',onset)]+[(s,onset[onset.season==s]) for s in ['winter','spring','summer','autumn']]:
        for restriction,h in [('all_observed_first_crossings',g),('complete_prefix_and_current_issue',g[g.complete_labels_through_first_high&(g.issue_age_hours==0)])]:
            rec=dict(season=group,cohort=restriction,station_days=len(h))
            for arm in ['baseline','weighted']:
                rec[arm+'_recall_at_first_observed_high']=float(h[arm+'_high_at_first_observed_high'].mean())
                vals=h[arm+'_onset_timing_error_h'];rec[arm+'_predicted_crossings']=int(vals.notna().sum());rec[arm+'_median_timing_error_h']=float(vals.median()) if vals.notna().any() else np.nan
            onset_summary.append(rec)
    pd.DataFrame(onset_summary).to_csv(out/'onset_summary.csv',index=False)
    provenance.extend([manifest(proc/f) for f in ['samples_all_stations.npz','sample_index.csv','stations.csv']]);(out/'metadata.json').write_text(json.dumps(dict(source='saved selected-checkpoint validation predictions only',thresholds=[15,25,35,50],primary_threshold=25,replicates=args.replicates,provenance=provenance,limits='Hourly targets and station-days are not independent episodes. Strata use observed future targets; not deployment classifiers. Crossed station/3-day block intervals are approximate, conditional on this single seed; no seed variability. Timing errors condition on predicted crossings. Later actual highs do not erase earlier false-alarm hours. Test predictions never read. Frozen protocol/gates unchanged.'),indent=2))
    plot_examples(out,days,y,pa,pb,valid,base,times)
    report='# Paired validation prediction changes\n\n'+markdown_table(detail.round(3))+'\n\n## Threshold25 transition counts\n\n'+markdown_table(summaries[(summaries.threshold==25)&(summaries.dimension=='all')][['transition','hours','station_days','true_mean','baseline_mae','weighted_mae']].round(3))+'\n\n## Approximate paired uncertainty\n\n'+markdown_table(ci.round(5))+'\n\n## First observed high hour on post-issue days\n\n'+markdown_table(pd.DataFrame(onset_summary).round(4))+'\n\n'
    report+='Countries, seasons, country×season, all24 lead hours, issue status/age, true concentration and change from issue are in transition_summary.csv. Full primary changed hours retain sample/station/time identity. A station-day can contain multiple transition classes. Unknown issue values remain unknown. Stale baselines are explicitly recorded. Forecasts are all issued at08UTC: an earlier predicted crossing is a timing forecast, not a forecast issued earlier. Missing intervening observations make first crossings uncertain; the complete-prefix/current-issue cohort is separate. Hourly false alarms before a later observed high remain false alarms under the frozen hourly criterion.\n\nSingle-seed validation associations and approximate crossed station/three-day block intervals do not establish causes or generalization. No weight/threshold/checkpoint search, fitting, training, downloads or test inference. Frozen failed gates remain unchanged. Existing outputs preserved.\n\n[Illustrative changed station-days](examples.png) are chosen near the75th percentile of changed-hour counts in each category, not independent atmospheric episodes.\n'
    (out/'report.md').write_text(report);print('[changes] complete '+str(out/'report.md'),flush=True)


def plot_examples(out,days,y,a,b,valid,base,times):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    choices=[]
    for title,column,restrict in [('Rescued highs, below issue','rescued_high',days.issue_pm25<25),('New false alarms, already high','new_false_alarm',days.issue_pm25>=25),('New false alarms, below issue','new_false_alarm',days.issue_pm25<25),('Lost highs','lost_high',np.ones(len(days),bool))]:
        g=days[restrict&(days[column]>0)].copy()
        if g.empty:continue
        target=g[column].quantile(.75);i=(g[column]-target).abs().idxmin();choices.append((title,i))
    fig,axes=plt.subplots(2,2,figsize=(13,8),layout='constrained');records=[]
    for ax,(title,i) in zip(axes.flat,choices):
        h=np.arange(1,25);ax.plot(h,np.where(valid[i],y[i],np.nan),'k.-',label='Observed');ax.plot(h,a[i],label='Baseline');ax.plot(h,b[i],label='Weighted');ax.axhline(25,color='gray',ls=':');ax.scatter(0,base[i],c='black',marker='s');ax.set(title=title+'\n'+days.iloc[i].station_id+' '+str(times[i])[:10],xlabel='Target lead hour (UTC issue08)',ylabel='PM2.5 (µg/m³)');ax.legend();records.append(dict(category=title,**days.iloc[i].to_dict()))
    fig.savefig(out/'examples.png',dpi=150);plt.close(fig);pd.DataFrame(records).to_csv(out/'examples.csv',index=False)

if __name__=='__main__':main()
