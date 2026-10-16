#!/usr/bin/env python3
"""Bounded-memory audit of labels, equal-weight loss and saved checkpoint selection.
No model execution, training, checkpoint loading or network access.
"""
import argparse,json,os
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,release_pages,require,validate_run,manifest
from replicate_pm25_event_enrichment import markdown_table
THRESHOLDS=[15,25,35,50]
BANDS=[('below15',-np.inf,15),('15-25',15,25),('25-35',25,35),('35-50',35,50),('50plus',50,np.inf)]


def label_summary(y,mask,station):
    good=(mask>.5)&np.isfinite(y);n=int(good.sum());days=len(y)
    result=dict(station_days=days,valid_hours=n,missing_target_hours=int(y.size-n),mean_pm25=float(y[good].mean()) if n else np.nan,
                min_valid_hours_per_day=int(good.sum(1).min()),max_valid_hours_per_day=int(good.sum(1).max()))
    for threshold in THRESHOLDS:
        high=good&(y>=threshold);any_=high.any(1)
        result.update({f'hours_ge{threshold}':int(high.sum()),f'days_ge{threshold}':int(any_.sum()),f'stations_ge{threshold}':int(np.unique(station[any_]).size)})
    for name,low,high in BANDS:result['band_'+name]=int((good&(y>=low)&(y<high)).sum())
    return result


def huber_values(error,delta=1):
    error=np.abs(np.asarray(error,dtype=float))
    return np.where(error<=delta,.5*error**2,delta*(error-.5*delta))


def selection_history(history,patience=15,minimum_improvement=1e-4):
    require(history.epoch.is_unique and np.array_equal(history.epoch.to_numpy(),np.arange(1,len(history)+1)),'History epochs incomplete/duplicated')
    require(np.isfinite(history[['train_loss','val_mae','val_rmse','lr']]).all().all(),'Nonfinite history')
    best=np.inf;chosen=None;remaining=patience;stop=None
    for row in history.itertuples():
        if row.val_mae<best-minimum_improvement:best=row.val_mae;chosen=int(row.epoch);remaining=patience
        else:remaining-=1
        if remaining==0:stop=int(row.epoch);break
    return dict(reconstructed_best_epoch=chosen,reconstructed_best_val_mae=float(best),reconstructed_stop_epoch=stop,
        history_min_mae_epoch=int(history.loc[history.val_mae.idxmin(),'epoch']),history_min_rmse_epoch=int(history.loc[history.val_rmse.idxmin(),'epoch']))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dataset-dir',type=Path,default=Path('datasets_2022_2026/europe_previous_runs_context'))
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--chunk-size',type=int,default=4096)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose a new directory');require(args.chunk_size>0,'Chunk must be positive')
    out=args.out_dir;out.mkdir(parents=True);proc=args.dataset_dir/'processed'
    runs={m:Path('results/europe_2022_2026_tcn_'+m) for m in ['none','static']}
    splits=[json.loads((r/'split.json').read_text()) for r in runs.values()];require(splits[0]==splits[1],'Model splits differ');split=splits[0]
    index=pd.read_csv(proc/'sample_index.csv',usecols=['station_id','country','decision_time_utc'])
    issue=pd.to_datetime(index.decision_time_utc,utc=True);phase=np.full(len(index),'',dtype=object)
    for name in ['train','val','test']:
        match=(issue>=pd.Timestamp(split[name+'_start'],tz='UTC'))&(issue<=pd.Timestamp(split[name+'_end'],tz='UTC'))
        require(int(match.sum())==split[name+'_samples'] and np.all(phase[match]=='') ,'Split counts/overlap mismatch');phase[match]=name
    require(np.all(phase!=''),'Unassigned samples')
    months=issue.dt.strftime('%Y-%m').to_numpy();country=index.country.to_numpy();groups={};tails=[];weights=[];mask_counts={};conditional=[]
    summaries={m:json.loads((r/'summary.json').read_text()) for m,r in runs.items()}
    histories=[];history_records=[];provenance=[manifest(Path(__file__)),manifest(Path('train_pm25_tcn.py')),manifest(proc/'samples_all_stations.npz'),manifest(proc/'sample_index.csv')]
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask','t0','station_idx'],Path('/tmp')) as d:
        require(len(d['y'])==len(index) and d['y'].shape==d['y_mask'].shape,'Dataset shape mismatch')
        require(np.array_equal(d['t0'],issue.dt.tz_localize(None).to_numpy()),'Dataset/index issue mismatch')
        stations=pd.read_csv(proc/'stations.csv').set_index('station_id');expected=index.station_id.map(stations.station_idx_global)
        require(expected.notna().all() and np.array_equal(expected.to_numpy(),d['station_idx']),'Station mapping mismatch')
        for begin in range(0,len(index),args.chunk_size):
            end=min(begin+args.chunk_size,len(index));y=d['y'][begin:end];mask=d['y_mask'][begin:end];sid=d['station_idx'][begin:end]
            require(np.isfinite(mask).all(),'Nonfinite target mask')
            for val,n in zip(*np.unique(mask,return_counts=True)):mask_counts[str(float(val))]=mask_counts.get(str(float(val)),0)+int(n)
            require(np.isin(mask,[0,1]).all(),'Nonbinary target mask: training/evaluation selection differs')
            for name in ['train','val','test']:
                selected=np.flatnonzero(phase[begin:end]==name)
                if not len(selected):continue
                # Accumulate exact valid-label counts; never duplicate full tensors.
                partitions=[('split','all',selected)]
                for dimension,values in [('country',country[begin:end]),('issue_month',months[begin:end])]:
                    for value in np.unique(values[selected]):partitions.append((dimension,str(value),selected[values[selected]==value]))
                for dim,value,ix in partitions:
                    k=(name,dim,value);s=label_summary(y[ix],mask[ix],sid[ix]);g=groups.setdefault(k,dict(station_days=0,valid_hours=0,missing_target_hours=0,target_sum=0,min_valid_hours_per_day=24,max_valid_hours_per_day=0,stations=set()))
                    g['target_sum']+=float(y[ix][(mask[ix]>.5)&np.isfinite(y[ix])].astype(float).sum())
                    g['stations'].update(sid[ix].tolist());g['min_valid_hours_per_day']=min(g['min_valid_hours_per_day'],s['min_valid_hours_per_day']);g['max_valid_hours_per_day']=max(g['max_valid_hours_per_day'],s['max_valid_hours_per_day'])
                    for field,v in s.items():
                        if field in ['mean_pm25','min_valid_hours_per_day','max_valid_hours_per_day'] or field.startswith('stations_'):continue
                        g[field]=g.get(field,0)+v
                    for threshold in THRESHOLDS:
                        any_=((mask[ix]>.5)&np.isfinite(y[ix])&(y[ix]>=threshold)).any(1)
                        g.setdefault(f'stations_ge{threshold}',set()).update(sid[ix][any_].tolist())
            release_pages(*d.values())
        test_rows=np.flatnonzero(phase=='test')
        for mode,run in runs.items():
            config=summaries[mode]['config'];require(config['loss']=='huber','Unexpected loss config');delta=float(config['huber_delta'])
            with np.load(run/'test_predictions.npz',allow_pickle=False) as z:
                validate_run(z,d,test_rows);y=z['y_test'];mask=z['y_test_mask'];pred=z['pred_tcn']
            valid=(mask>.5)&np.isfinite(y)&np.isfinite(pred);error=pred.astype(float)-y;loss=huber_values(error,delta);grad=np.minimum(np.abs(error),delta)
            total_loss=float(loss[valid].sum());total_grad=float(grad[valid].sum());total_ae=float(np.abs(error[valid]).sum())
            for band,low,high in [('all',-np.inf,np.inf)]+BANDS+[(f'ge{t}',t,np.inf) for t in THRESHOLDS]:
                good=valid&(y>=low)&(y<high);n=int(good.sum());truth=y>=low;warning=pred>=low
                tp=int((valid&truth&warning).sum());fp=int((valid&~truth&warning).sum());fn=int((valid&truth&~warning).sum())
                tails.append(dict(model=mode,group=band,valid_hours=n,label_fraction=n/int(valid.sum()),
                    mae=float(np.abs(error[good]).mean()) if n else np.nan,rmse=float(np.sqrt(np.square(error[good]).mean())) if n else np.nan,bias=float(error[good].mean()) if n else np.nan,
                    huber_loss_sum=float(loss[good].sum()),huber_loss_share=float(loss[good].sum()/total_loss),absolute_error_share=float(np.abs(error[good]).sum()/total_ae),
                    saturated_error_fraction=float((np.abs(error[good])>=delta).mean()) if n else np.nan,
                    output_gradient_magnitude_sum=float(grad[good].sum()),output_gradient_magnitude_share=float(grad[good].sum()/total_grad),
                    threshold_tp=tp if band.startswith('ge') else None,threshold_fp=fp if band.startswith('ge') else None,threshold_fn=fn if band.startswith('ge') else None,
                    threshold_recall=tp/(tp+fn) if band.startswith('ge') and tp+fn else np.nan,threshold_precision=tp/(tp+fp) if band.startswith('ge') and tp+fp else np.nan))
            for dimension,values in [('issue_month',months[test_rows]),('country',country[test_rows])]:
                for value in np.unique(values):
                    ix=values==value;v=valid[ix];yy=y[ix];pp=pred[ix];ee=error[ix]
                    for threshold in THRESHOLDS:
                        truth=yy>=threshold;warning=pp>=threshold
                        tp=int((v&truth&warning).sum());fp=int((v&~truth&warning).sum());fn=int((v&truth&~warning).sum());tn=int((v&~truth&~warning).sum());high=v&truth
                        conditional.append(dict(model=mode,dimension=dimension,group=value,threshold=threshold,valid_hours=int(v.sum()),true_high_hours=int(high.sum()),tp=tp,fp=fp,fn=fn,tn=tn,
                            recall=tp/(tp+fn) if tp+fn else np.nan,precision=tp/(tp+fp) if tp+fp else np.nan,false_alarm_rate=fp/(fp+tn) if fp+tn else np.nan,
                            high_mae=float(np.abs(ee[high]).mean()) if high.any() else np.nan,high_bias=float(ee[high].mean()) if high.any() else np.nan))
            h=pd.read_csv(run/'training_history.csv');sel=selection_history(h,int(config['patience']))
            require(sel['reconstructed_best_epoch']==summaries[mode]['best_epoch'] and np.isclose(sel['reconstructed_best_val_mae'],summaries[mode]['best_val_mae']),'Saved/history selection differs')
            best=h[h.epoch==sel['reconstructed_best_epoch']].iloc[0];rmsebest=h[h.epoch==sel['history_min_rmse_epoch']].iloc[0]
            history_records.append(dict(model=mode,**sel,epochs_recorded=len(h),selected_val_rmse=float(best.val_rmse),min_val_rmse=float(rmsebest.val_rmse),mae_at_min_rmse=float(rmsebest.val_mae),selected_train_loss=float(best.train_loss),last_train_loss=float(h.iloc[-1].train_loss),lr_reductions=int((h.lr.diff()<0).sum()),
                available_epoch_tail_metrics=False,available_full_validation_predictions=False,checkpoints=[f.name for f in run.glob('*.pt')]))
            h['model']=mode;h['selected_epoch']=h.epoch==sel['reconstructed_best_epoch'];histories.append(h)
            provenance.extend([manifest(run/f) for f in ['summary.json','split.json','training_history.csv','test_predictions.npz']])
            logfile=run.with_name(run.name+'_training.log')
            if logfile.exists():provenance.append(manifest(logfile))
    rows=[]
    for (name,dim,value),g in sorted(groups.items()):
        g=g.copy();g['mean_pm25']=g.pop('target_sum')/g['valid_hours'];g['stations']=len(g['stations'])
        for t in THRESHOLDS:
            g[f'stations_ge{t}']=len(g[f'stations_ge{t}']);g[f'fraction_ge{t}']=g[f'hours_ge{t}']/g['valid_hours']
        rows.append(dict(split=name,dimension=dim,group=value,**g))
    coverage=pd.DataFrame(rows);coverage.to_csv(out/'label_coverage.csv',index=False)
    full=coverage[coverage.dimension=='split']
    for row in full.itertuples():
        for band,_,_ in BANDS:
            n=int(full.loc[full.split==row.split,'band_'+band].iloc[0])
            weights.append(dict(split=row.split,band=band,hours=n,label_fraction=n/row.valid_hours,equal_weight_fraction=n/row.valid_hours,
                expected_hours_per_128_sample_batch=128*n/row.station_days))
    pd.DataFrame(weights).to_csv(out/'nominal_loss_weights.csv',index=False)
    tail=pd.DataFrame(tails);tail.to_csv(out/'saved_test_loss_decomposition.csv',index=False)
    conditional=pd.DataFrame(conditional);conditional.to_csv(out/'saved_test_thresholds_by_month_country.csv',index=False)
    pd.DataFrame(history_records).to_json(out/'checkpoint_selection.json',orient='records',indent=2);pd.concat(histories).to_csv(out/'training_histories.csv',index=False)
    contract=dict(loss='Huber delta1 in unscaled PM25 units; mean of finite masked labels within each minibatch',per_label_gradient='sign(error)*min(abs(error),delta)/valid_batch_labels; target concentration does not directly multiply weight',
      weighting='uniform sample shuffle; no class/severity/sample weights, no special elevated or onset loss. Equal-label weights within a batch; exact epoch weights depend on shuffled batch valid-label denominators.',selection='global finite-label validation MAE; save if improvement >1e-4, patience15; LR ReduceLROnPlateau MAE patience5 factor0.5; train loss logged as mean batch means',
      limits='Test loss/output-gradient decomposition is retrospective for saved best checkpoints, not actual training gradients or parameter gradients. Unknown training error distribution prevents reconstructing actual training gradient/loss mass. Loss gradient magnitude does not give direction, parameter sensitivity, shared-parameter cancellation or optimizer update. Histories save only train_loss, val_mae, val_rmse, lr; no per-epoch thresholds or full validation predictions. Cannot establish another epoch improved tail recall, that loss caused misses, or that reweighting would improve skill. A change of loss/selection must be tested using development data; inspected test data cannot be used for tuning.',mask_counts=mask_counts,provenance=provenance)
    (out/'objective_contract.json').write_text(json.dumps(contract,indent=2))
    report='# Training objective and checkpoint audit\n\n## Elevated-label coverage\n\n'+markdown_table(full[['split','station_days','valid_hours','hours_ge15','fraction_ge15','hours_ge25','fraction_ge25','hours_ge35','fraction_ge35','hours_ge50','fraction_ge50']].round(5))+'\n\n'
    report+='## Code and saved configuration\n\n'+contract['loss']+'. '+contract['per_label_gradient']+'. '+contract['weighting']+'\n\n'+contract['selection']+'\n\n'
    report+='## Saved best-checkpoint test concentration decomposition\n\n'+markdown_table(tail[tail.group.isin(['all','ge25','ge35','ge50'])][['model','group','valid_hours','label_fraction','mae','bias','huber_loss_share','output_gradient_magnitude_share','threshold_recall','threshold_precision']].round(5))+'\n\n'
    report+='## Checkpoint evidence\n\n'+markdown_table(pd.DataFrame(history_records)[['model','reconstructed_best_epoch','reconstructed_stop_epoch','history_min_rmse_epoch','selected_val_rmse','min_val_rmse','selected_train_loss','last_train_loss']].round(5))+'\n\n'
    report+='## Static full-test monthly ≥25 detection\n\n'+markdown_table(conditional[(conditional.model=='static')&(conditional.dimension=='issue_month')&(conditional.threshold==25)][['group','true_high_hours','tp','fp','fn','recall','precision','false_alarm_rate','high_mae']].round(5))+'\n\nThese use all countries in the original test split and differ from the earlier PL/DE/CZ event-enrichment subset.\n\n'
    report+='## Interpretation\n\n'+contract['limits']+'\n\nCountry and issue-month coverage are in label_coverage.csv. Month is the issue month; targets can cross into the following month. Labels are hourly observations, not unique pollution episodes. Nominal loss fractions are counts under equal weights, not measured training-error shares. Expected elevated labels per batch is an expectation under uniform station-day sampling, not independent event probabilities. Full saved test files have exact time/station/target/mask alignment. Existing outputs preserved; no checkpoint loading, inference, training or downloads.\n'
    (out/'report.md').write_text(report);plot(out,pd.concat(histories),full)
    print('[objective audit] complete '+str(out/'report.md'),flush=True)


def plot(out,history,coverage):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(1,2,figsize=(12,4),layout='constrained')
    for mode,g in history.groupby('model'):
        ax[0].plot(g.epoch,g.val_mae,label=mode);s=g[g.selected_epoch];ax[0].scatter(s.epoch,s.val_mae,s=60)
    ax[0].set(title='Validation MAE and selected checkpoints',xlabel='Epoch',ylabel='MAE (µg/m³)');ax[0].legend()
    c=coverage.set_index('split').reindex(['train','val','test']);x=np.arange(3)
    for i,t in enumerate(THRESHOLDS):ax[1].bar(x+(i-1.5)*.18,c[f'fraction_ge{t}']*100,.18,label=f'≥{t}')
    ax[1].set_xticks(x,['train','validation','test']);ax[1].set(title='Observed elevated-label frequency',ylabel='% of valid hourly targets');ax[1].legend()
    fig.savefig(out/'objective_audit.png',dpi=150);plt.close(fig)
    with (out/'report.md').open('a') as f:f.write('\n[Coverage and selection figure](objective_audit.png)\n')

if __name__=='__main__':main()
