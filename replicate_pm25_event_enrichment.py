#!/usr/bin/env python3
"""Offline six-case seasonal replication with crossed station/date-block intervals.
Only checkpoint inference is performed; no training or downloads. 2025 January
errors are training diagnostics and 2025 July errors are validation diagnostics.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz, release_pages, require, manifest


def spatial_status(usable, fraction, minimum_neighbors=2):
    """Avoid calling sparse or partly supporting neighborhoods isolated."""
    usable=np.asarray(usable);fraction=np.asarray(fraction)
    result=np.full(len(usable),'unknown_insufficient_neighbors',dtype=object)
    known=(usable>=minimum_neighbors)&np.isfinite(fraction)
    result[known&(fraction>=.5)]='shared_majority'
    result[known&(fraction==0)]='no_neighbor_rise'
    result[known&(fraction>0)&(fraction<.5)]='partial_support'
    return result


def cluster_interval(frame,column,rng,replicates=500,block_days=3,control_date=None):
    """Crossed station and UTC date-block bootstrap of an available-case mean.
    A matched pair is retained only when both event/control blocks are sampled;
    same-block pairs receive that block's weight once. Reused controls therefore
    share their block and station weights. This is an approximate descriptive CI.
    """
    f=frame[np.isfinite(frame[column])].copy()
    if f.empty:return dict(n=0,mean=np.nan,median=np.nan,ci_low=np.nan,ci_high=np.nan,stations=0,date_blocks=0,valid_replicates=0)
    dates=pd.to_datetime(f.decision_time_utc,utc=True)
    origin=dates.min().normalize().replace(day=1)
    eb=((dates-origin).dt.total_seconds()//(86400*block_days)).to_numpy(dtype=int)
    cb=eb.copy() if control_date is None else ((pd.to_datetime(f[control_date],utc=True)-origin).dt.total_seconds()//(86400*block_days)).to_numpy(dtype=int)
    _,si=np.unique(f.station_id.astype(str),return_inverse=True)
    unique_dates=np.unique(np.concatenate([eb,cb]));di=np.searchsorted(unique_dates,eb);ci=np.searchsorted(unique_dates,cb)
    ns=int(si.max()+1);nd=len(unique_dates);values=f[column].to_numpy(dtype=float)
    result=dict(n=len(f),mean=float(values.mean()),median=float(np.median(values)),stations=ns,date_blocks=nd,ci_low=np.nan,ci_high=np.nan,valid_replicates=0)
    if ns<5 or nd<5:return result
    estimates=[]
    for _ in range(replicates):
        sw=np.bincount(rng.integers(0,ns,ns),minlength=ns)
        dw=np.bincount(rng.integers(0,nd,nd),minlength=nd)
        weights=sw[si]*dw[di]
        if control_date is not None:weights=weights*np.where(di==ci,1,dw[ci])
        if weights.sum():estimates.append(np.average(values,weights=weights))
    result['valid_replicates']=len(estimates)
    if len(estimates)>=int(.8*replicates):result['ci_low'],result['ci_high']=map(float,np.quantile(estimates,[.025,.975]))
    return result


def diagnostic_predictions(all_days,dataset,run,out):
    import torch
    from torch.utils.data import DataLoader
    from train_pm25_tcn import PMDataset,PM25TCN,calendar_features,HIST_FEATURES,FC_FEATURES
    torch.set_num_threads(2)
    summary=json.loads((run/'summary.json').read_text());config=summary['config']
    require(summary['context_mode']=='static','Replication inference currently requires static context')
    scalers=json.loads((run/'scalers.json').read_text());split=json.loads((run/'split.json').read_text())
    indices=all_days.dataset_row.to_numpy(dtype=np.int64)
    keys=['X_hist','X_hist_mask','X_weather_fc','X_weather_fc_mask','X_static_context','y','y_mask','t0','station_idx']
    rows=[]
    with mapped_npz(dataset/'processed'/'samples_all_stations.npz',keys,Path('/tmp')) as d:
        # Private writable mmap views avoid read-only NumPy tensor warnings;
        # inference never mutates inputs or the original NPZ.
        for key,array in list(d.items()):
            private=np.load(array.filename,mmap_mode='c',allow_pickle=False)
            array._mmap.close();d[key]=private
        source_index=pd.read_csv(dataset/'processed'/'sample_index.csv',usecols=['station_id'])
        require(np.array_equal(source_index.station_id.iloc[indices].to_numpy(),all_days.station_id.to_numpy()),'Source row station mismatch')
        require(np.array_equal(d['t0'][indices],pd.to_datetime(all_days.decision_time_utc,utc=True).dt.tz_localize(None).to_numpy()),'Source row timestamp mismatch')
        cal=calendar_features(d['t0'])
        params=[]
        for group,names in [('history',HIST_FEATURES),('forecast',FC_FEATURES)]:
            params.extend([np.array([scalers[group][n][stat] for n in names],dtype=np.float32) for stat in ('mean','std')])
        sm=np.array(scalers['static_context']['mean'],dtype=np.float32);ss=np.array(scalers['static_context']['std'],dtype=np.float32)
        ds=PMDataset(indices,d['X_hist'],d['X_hist_mask'],d['X_weather_fc'],d['X_weather_fc_mask'],d['station_idx'],cal,d['X_static_context'],None,d['y'],d['y_mask'],*params,sm,ss)
        state=torch.load(run/'best_model.pt',map_location='cpu',weights_only=True)
        model=PM25TCN(n_stations=state['station_emb.weight'].shape[0],static_context_dim=summary['static_context_dim'],calendar_fc_dim=0,
            channels=config['channels'],levels=config['levels'],kernel_size=config['kernel_size'],station_emb_dim=config['station_emb_dim'],dropout=config['dropout'])
        model.load_state_dict(state);model.eval()
        offset=0;preds=[]
        with torch.inference_mode():
            for batch in DataLoader(ds,batch_size=128,num_workers=0,shuffle=False):
                prediction=model(*batch[:8]).numpy();target=batch[8].numpy();mask=batch[9].numpy()
                for j in range(len(prediction)):
                    source=all_days.iloc[offset+j];peak=int(source.peak_lead_h)-1
                    require(np.isclose(target[j,peak],source.peak_pm25,atol=.002,rtol=1e-5),'Inference peak differs from source')
                    valid=(mask[j]>0)&np.isfinite(target[j])&np.isfinite(prediction[j])
                    issue=pd.Timestamp(source.decision_time_utc)
                    phase=next((name for name in ['train','val','test'] if pd.Timestamp(split[name+'_start'],tz='UTC')<=issue<=pd.Timestamp(split[name+'_end'],tz='UTC')),None)
                    require(phase is not None,'Unassigned inference split')
                    rows.append(dict(dataset_row=int(source.dataset_row),model_split=phase,
                        diagnostic_sample_mae=float(np.abs(prediction[j,valid]-target[j,valid]).mean()),
                        diagnostic_peak_underprediction=float(target[j,peak]-prediction[j,peak]),
                        diagnostic_peak_under_by10=float(target[j,peak]-prediction[j,peak]>=10)))
                preds.append(prediction);offset+=len(prediction);release_pages(*d.values())
        np.savez_compressed(out/'diagnostic_predictions.npz',dataset_row=indices,pred_tcn=np.concatenate(preds))
    result=pd.DataFrame(rows);result.to_csv(out/'diagnostic_model_errors.csv',index=False)
    return result


def markdown_table(frame):
    return '| '+' | '.join(map(str,frame.columns))+' |\n|'+'|'.join(['---']*len(frame.columns))+'|\n'+'\n'.join('| '+' | '.join(map(str,r))+' |' for r in frame.itertuples(index=False,name=None))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--countries',nargs='+',default=['PL','DE','CZ'])
    p.add_argument('--months',nargs='+',default=['2025-01','2025-07'])
    p.add_argument('--dataset-root',type=Path,default=Path('datasets_2022_2026'))
    p.add_argument('--events',type=Path,default=Path('results/europe_2022_2026_event_causes/events.csv'))
    p.add_argument('--prediction-source',choices=['checkpoint','saved_test'],default='checkpoint',help='saved_test requires exact held-out alignment and also compares persistence')
    p.add_argument('--existing-case',action='append',default=[],metavar='NAME=PATH',help='Read a completed case without overwriting it')
    p.add_argument('--model-run',type=Path,default=Path('results/europe_2022_2026_tcn_static'))
    p.add_argument('--replicates',type=int,default=500);p.add_argument('--block-days',type=int,default=3)
    p.add_argument('--minimum-neighbors',type=int,default=2);p.add_argument('--seed',type=int,default=42)
    p.add_argument('--reuse-case-root',type=Path,help='Reuse completed immutable case outputs; skip subprocesses')
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose a new path')
    require(args.replicates>=100 and args.block_days>=1 and args.minimum_neighbors>=1,'Invalid uncertainty/spatial parameters')
    out=args.out_dir;out.mkdir(parents=True,exist_ok=False)
    days=[];matches=[];coverage=[];provenance=[]
    existing=dict(spec.split('=',1) for spec in args.existing_case)
    reference_definition=None
    for country in args.countries:
        for month in args.months:
            name=country+'_'+month.replace('-','')
            case=Path(existing[name]) if name in existing else (args.reuse_case_root or out/'cases')/name
            if not args.reuse_case_root and name not in existing:
                case.parent.mkdir(exist_ok=True)
                print(f'[replication] starting {name}',flush=True)
                command=[sys.executable,'enrich_pm25_events.py','--country',country,'--month',month,'--dataset-root',str(args.dataset_root),'--events',str(args.events),'--out-dir',str(case)]
                with (out/(name+'.log')).open('x') as log:subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
            meta=json.loads((case/'metadata.json').read_text())
            require(meta['country']==country and meta['month']==month,'Reused case labels mismatch')
            require(meta['neighbor_definition']['radii_km']==[25,50,100] and meta['neighbor_definition']['peak_window_hours']==2,'Unexpected reused spatial definition')
            definitions=[meta[k] for k in ['source_event_definition','neighbor_definition','control_definition']]
            if reference_definition is None:reference_definition=definitions
            require(definitions==reference_definition,'Case definitions differ; comparison is not controlled')
            e=pd.read_csv(case/'enriched_station_days.csv');e['case']=name;e['month']=month
            e.decision_time_utc=pd.to_datetime(e.decision_time_utc,utc=True)
            # Replication requires >=12 paired observed hours per usable neighbor.
            # Preserve pilot counts; add separate well-observed counts for inference.
            neighbor_pairs=pd.read_csv(case/'neighbor_pairs.csv')
            usable=neighbor_pairs[np.isfinite(neighbor_pairs.neighbor_delta)&(neighbor_pairs.overlapping_future_hours>=12)].copy()
            usable['support']=((usable.neighbor_delta>=3)&(usable.neighbor_delta/np.maximum(usable.neighbor_baseline,1)>=.25)).astype(float)
            for radius in [25,50,100]:
                stat=usable[usable.distance_km<=radius].groupby('dataset_row').support.agg(['size','mean'])
                e[f'well_observed_{radius}km_usable']=e.dataset_row.map(stat['size']).fillna(0).astype(int)
                e[f'well_observed_{radius}km_fraction']=e.dataset_row.map(stat['mean'])
            require((e.cause_attribution=='unknown').all(),'Unexpected cause attribution')
            c=pd.read_csv(case/'matched_controls.csv')
            if len(c):
                linked=c.merge(e[['dataset_row','decision_time_utc','month','rise_bin']].rename(columns={'dataset_row':'event_row'}),on='event_row',validate='one_to_one')
                linked=linked.merge(e[['dataset_row','decision_time_utc']].rename(columns={'dataset_row':'control_row','decision_time_utc':'control_time'}),on='control_row',validate='many_to_one')
                linked['case']=name;linked['country']=country;matches.append(linked)
            index=pd.read_csv(args.dataset_root/f'{country}_previous_runs'/'processed'/'sample_index.csv')
            source_month=index[index.decision_time_utc.str.startswith(month)]
            coverage.append(dict(case=name,country=country,month=month,prepared_days=len(source_month),enriched_days=len(e),missing_source_days=len(source_month)-len(e),rises=int(e.is_rise_event.sum()),stations=e.station_id.nunique(),matched_rises=len(c)))
            days.append(e);provenance.append(manifest(case/'metadata.json'))
            print(f'[replication] finished {name}: {len(e)} days, {e.is_rise_event.sum()} rises',flush=True)
    all_days=pd.concat(days,ignore_index=True)
    require(not all_days.dataset_row.duplicated().any(),'Duplicated source rows across cases')
    if args.prediction_source=='saved_test':
        from evaluate_pm25_saved_test import saved_test_evaluation
        print('[replication] verifying saved held-out predictions and persistence',flush=True)
        errors=saved_test_evaluation(all_days,args.dataset_root/'europe_previous_runs_context',args.model_run,out)
        metrics=['tcn_sample_mae','persistence_sample_mae','paired_sample_mae_difference','tcn_peak_underprediction','persistence_peak_underprediction','paired_peak_underprediction_difference','tcn_peak_under_by10','persistence_peak_under_by10']
    else:
        print('[replication] reconstructing checkpoint predictions (train/validation diagnostics)',flush=True)
        errors=diagnostic_predictions(all_days,args.dataset_root/'europe_previous_runs_context',args.model_run,out)
        metrics=['diagnostic_sample_mae','diagnostic_peak_underprediction','diagnostic_peak_under_by10']
    all_days=all_days.merge(errors,on='dataset_row',validate='one_to_one')
    rises=all_days[all_days.is_rise_event].copy();matched=pd.concat(matches,ignore_index=True) if matches else pd.DataFrame()
    spatial=[];contrasts=[];features=[];model=[]
    for case,g in rises.groupby('case',sort=True):
        for radius in [25,50,100]:
            status=spatial_status(g[f'well_observed_{radius}km_usable'].to_numpy(),g[f'well_observed_{radius}km_fraction'].to_numpy(),args.minimum_neighbors)
            rises.loc[g.index,f'spatial_{radius}km']=status
            for label in ['unknown_insufficient_neighbors','shared_majority','no_neighbor_rise','partial_support']:
                gg=g.copy();gg['indicator']=(status==label).astype(float)
                seed=args.seed+int(hashlib.sha256((case+str(radius)+label).encode()).hexdigest()[:7],16)
                stat=cluster_interval(gg,'indicator',np.random.default_rng(seed),args.replicates,args.block_days)
                spatial.append(dict(case=case,radius_km=radius,status=label,count=int((status==label).sum()),all_rises=len(g),**stat))
        for feature in ['pm10','no2','o3']:
            column='obs_aq_'+feature+'_change_to_pm25_peak'
            stat=cluster_interval(g,column,np.random.default_rng(args.seed),args.replicates,args.block_days)
            features.append(dict(case=case,feature=feature,**stat))
        stat=cluster_interval(g,'obs_era5_relative_humidity_2m_change_to_peak',np.random.default_rng(args.seed),args.replicates,args.block_days)
        features.append(dict(case=case,feature='relative_humidity_2m',**stat))
    for (case,bin_),g in rises.groupby(['case','rise_bin'],sort=True):
        for column in metrics:
            model.append(dict(case=case,rise_bin=bin_,spatial_group='all',model_split=g.model_split.iloc[0],metric=column,
                **cluster_interval(g,column,np.random.default_rng(args.seed),args.replicates,args.block_days)))
    for (case,status),g in rises.groupby(['case','spatial_50km'],sort=True):
        for column in metrics:
            model.append(dict(case=case,rise_bin='all',spatial_group=status,model_split=g.model_split.iloc[0],metric=column,
                **cluster_interval(g,column,np.random.default_rng(args.seed),args.replicates,args.block_days)))
    if len(matched):
        for case,g in matched.groupby('case',sort=True):
            for feature in ['pm10','no2','o3','relative_humidity_2m','temperature_2m']:
                stat=cluster_interval(g,feature+'_paired_difference',np.random.default_rng(args.seed),args.replicates,args.block_days,'control_time')
                contrasts.append(dict(case=case,feature=feature,**stat))
    stratified=[]
    for (case,bin_,status),g in rises.groupby(['case','rise_bin','spatial_50km'],sort=True):
        require(g.model_split.nunique()==1,'Case spans model splits; choose months within one split')
        for column in metrics:
            stratified.append(dict(case=case,rise_bin=bin_,spatial_group=status,model_split=g.model_split.iloc[0],metric=column,
                **cluster_interval(g,column,np.random.default_rng(args.seed),args.replicates,args.block_days)))
    pd.DataFrame(stratified).to_csv(out/'model_error_by_severity_and_space.csv',index=False)
    pd.DataFrame(coverage).to_csv(out/'coverage.csv',index=False)
    pd.DataFrame(spatial).to_csv(out/'spatial_summary.csv',index=False)
    pd.DataFrame(features).to_csv(out/'observed_changes.csv',index=False)
    pd.DataFrame(contrasts).to_csv(out/'matched_associations.csv',index=False)
    pd.DataFrame(model).to_csv(out/'model_error_summary.csv',index=False)
    rises.to_csv(out/'enriched_rises_with_diagnostics.csv',index=False)
    if len(matched):matched.to_csv(out/'matched_pairs_with_dates.csv',index=False)
    # Seasonal paired event-minus-control difference of country-specific means;
    # drawn independently between nonoverlapping months. No pooling countries.
    seasonal=[]
    if len(contrasts) and len(args.months)==2:
        for country in args.countries:
            for feature in ['pm10','no2','o3','relative_humidity_2m','temperature_2m']:
                winter=next(q for q in contrasts if q['case']==country+'_'+args.months[0].replace('-','') and q['feature']==feature)
                summer=next(q for q in contrasts if q['case']==country+'_'+args.months[1].replace('-','') and q['feature']==feature)
                from pm25_replication_uncertainty import seasonal_interval
                w=matched[matched.case==country+'_'+args.months[0].replace('-','')]
                u=matched[matched.case==country+'_'+args.months[1].replace('-','')]
                ci=seasonal_interval(w,u,feature+'_paired_difference',np.random.default_rng(args.seed),args.replicates,args.block_days)
                seasonal.append(dict(country=country,feature=feature,winter_mean=winter['mean'],summer_mean=summer['mean'],**ci))
    pd.DataFrame(seasonal).to_csv(out/'seasonal_contrasts.csv',index=False)
    if args.prediction_source=='saved_test':
        from evaluate_pm25_saved_test import write_test_comparisons
        test_scores,paired_test=write_test_comparisons(all_days,rises,out,cluster_interval,args.replicates,args.block_days,args.seed)
    metadata=dict(cases=coverage,uncertainty=dict(method='crossed station / UTC 3-day-block bootstrap (pigeonhole); matched pairs use event and control block weights once each, shared block once',replicates=args.replicates,block_days=args.block_days,min_clusters_per_dimension=5,seed=args.seed),
        spatial_definition=dict(minimum_usable_neighbors=args.minimum_neighbors,minimum_paired_hours_per_neighbor=12,shared='>=50% usable neighbors rise',no_neighbor_rise='zero rises among >=minimum usable neighbors; not proof of an isolated source',partial='some but <50% support',unknown='insufficient usable same-country neighbors'),
        prediction_source=args.prediction_source,
        model_limitation=('Saved held-out predictions; conditional rise/spatial strata are retrospective, not issue-time classifications.' if args.prediction_source=='saved_test' else 'Reconstructed checkpoint predictions: inspect model_split; training and validation are not held-out evaluation.'),
        provenance=provenance+[manifest(args.model_run/'best_model.pt'),manifest(args.model_run/'summary.json'),manifest(args.model_run/'scalers.json'),manifest(Path(__file__)),manifest(Path('pm25_replication_uncertainty.py')),manifest(args.dataset_root/'europe_previous_runs_context'/'processed'/'samples_all_stations.npz')])
    metadata['command']=sys.argv
    if args.prediction_source=='saved_test':metadata['provenance'].extend([manifest(args.model_run/'test_predictions.npz'),manifest(args.model_run/'split.json'),manifest(Path('evaluate_pm25_saved_test.py'))])
    (out/'metadata.json').write_text(json.dumps(metadata,indent=2))
    report='# Seasonal event-enrichment replication\n\n'+markdown_table(pd.DataFrame(coverage))+'\n\n'
    report+='## Spatial support at 50 km\n\n'+markdown_table(pd.DataFrame(spatial).query('radius_km == 50')[['case','status','count','all_rises','mean','ci_low','ci_high']].round(3))+'\n\n'
    report+='## Matched event-minus-control changes\n\n'+markdown_table(pd.DataFrame(contrasts)[['case','feature','n','mean','median','ci_low','ci_high']].round(3))+'\n\n'
    report+='## Summer-minus-winter matched-change contrasts\n\n'+markdown_table(pd.DataFrame(seasonal)[['country','feature','winter_n','summer_n','summer_minus_winter','ci_low','ci_high']].round(3))+'\n\n'
    report+='## Interpretation limits\n\nAll causes remain unknown. ERA5 is retrospective reanalysis; pollutant and spatial changes are associations. Spatial categories use at least two usable same-country neighbors, each with at least 12 paired observed future hours and do not identify plume trajectories. Unknown neighborhoods are a separate category; spatial fractions here use all rises as denominator.\n\nIntervals use crossed resampling of stations and three-day UTC blocks; matched pairs additionally share weights with reused control dates. These approximate conditional intervals do not eliminate selection/confounding, account for training-seed variation, or fully represent long pollution episodes. Available-case means differ from pilot medians and have feature-specific missingness. Intervals are omitted when fewer than five stations or five time blocks have valid data, or too few bootstrap draws are usable. Sensitivity to 25/50/100 km is in spatial_summary.csv. January versus July is a two-month contrast, not an annual seasonal estimate; Seasonal contrast intervals use shared station weights across months and independently sampled month-specific time blocks. Matched controls are held fixed during resampling; matching is not rerun.\n\n**TCN errors are training diagnostics for January 2025 and validation diagnostics for July 2025. They are not independent test performance.** The original checkpoint, training scalers and unchanged architecture were used for inference only. No training/downloads. Model errors by rise severity and spatial group are in model_error_summary.csv; model_error_by_severity_and_space.csv jointly stratifies both; interpretation must consider severity/composition differences. Existing pilot and model artifacts were preserved.\n'
    if args.prediction_source=='saved_test':
        report=report.replace('**TCN errors are training diagnostics for January 2025 and validation diagnostics for July 2025. They are not independent test performance.** The original checkpoint, training scalers and unchanged architecture were used for inference only.', '**All model errors use exactly aligned saved held-out test predictions. No checkpoint inference was performed.** Persistence uses the last originally observed finite PM2.5 at or before 08 UTC. Global/hourly scores are weighted by valid hours; bootstrap comparisons average station-day MAE differences and use common labels. Negative paired MAE differences favor TCN. Rise/spatial categories use future observations and do not establish operational forecastability.')
        threshold_scores=pd.read_csv(out/'all_case_threshold_metrics.csv')
        report+='\n\n## Elevated-hour detection at 25 µg/m³\n\n'+markdown_table(threshold_scores.query('threshold == 25')[['case','model','tp','fp','fn','precision','recall','false_alarm_rate']].round(4))+'\n\nLower global MAE does not ensure detection of elevated pollution. Recall and false alarms must be considered together; these are hourly point estimates on the same common labels, with no threshold-metric confidence intervals.\n'
        report+='\n\n## Held-out all-case comparison (including non-rises)\n\n'+markdown_table(test_scores.query("rise_bin == 'all' and spatial_group == 'all'") [['case','model','station_days','valid_hours','hourly_mae','hourly_rmse','hourly_bias']].round(3))+'\n\n'
        report+='## Paired station-day MAE differences (TCN minus persistence)\n\n'+markdown_table(paired_test.query("rise_bin == 'all' and spatial_group == 'all'") [['case','n','mean','ci_low','ci_high']].round(3))+'\n\nJoint severity/spatial comparisons are in tcn_vs_persistence.csv and paired_model_comparisons.csv. Hourly threshold precision, recall and false alarms for all selected cases are in all_case_threshold_metrics.csv. This enrichment subset excludes station-days absent from the original usable-events table; coverage.csv reports exclusions.\n'
        report+='\nHeld-out figures: [All-case MAE](heldout_plots/all_case_mae.png), [Paired spatial comparison with uncertainty](heldout_plots/paired_spatial_mae.png).\n'
    from plot_pm25_event_replication import plot_comparison
    plot_comparison(out)
    report+='\n\nSummary figures: [Spatial support](comparison_plots/spatial_support.png), [Matched pollutant changes](comparison_plots/matched_pollutant_changes.png).\n'
    (out/'report.md').write_text(report)
    print('[replication] complete: '+str(out/'report.md'),flush=True)


if __name__=='__main__':main()
