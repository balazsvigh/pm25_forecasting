#!/usr/bin/env python3
"""Offline fixed-definition pre-issue precursor associations, without fitting models."""
import argparse,json,sys,os
from pathlib import Path
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from enrich_pm25_events import POLS,WEATHER,distance_km
from audit_pm25_expanded import require,manifest
from replicate_pm25_event_enrichment import cluster_interval,markdown_table

LAGS=[0,1,3];RADII=[25,50,100]
PRIMARY=['local_pm2_5_delta_lag1','local_pm10_delta_lag1','local_no2_delta_lag1','local_o3_delta_lag1',
 'neighbor_mean_delta_50km_lag1','neighbor_rising_fraction_50km_lag1',
 'forecast_temperature_2m_delta','forecast_relative_humidity_2m_delta','forecast_precipitation_total']
LIMITS='''These are selected station-day associations, not fitted prediction skill or causal attribution. The 2026 data have already been inspected in earlier diagnostics; confirmation is temporal replication, not a pristine untouched test. Fixed definitions are recorded before extracting any 2026 precursor results. Multiple exploratory features/bins have unadjusted intervals; no feature selection, tuning or training is performed. Temporal observation cutoffs do not certify delivery by issuance: reporting/revision latency is unknown. Forecast caches use previous_day1 fixed-lead metadata, but do not retain release/delivery timestamps; forecast availability remains provisional. ERA5 and future measured pollution never enter features or matching. Source event labels retain their three-hour 06–08 baseline and retrospective future peak. Matching on the pre-issue baseline can induce regression-to-the-mean; association does not imply additional skill beyond local history. Same-country, selected-station neighborhoods omit cross-border and unavailable stations. Clean-cache QC is inherited; independent validity/instrument verification is unresolved. Missing signals are unknown, never zero. January and July are two-month comparisons, not full annual seasonality.'''


def trend(values,lag):
    """Three-hour medians ending -lag vs six hours earlier; >=2 actual values each."""
    v=np.asarray(values,float)
    require(v.shape==(25,),'Expected hourly observations -24..0')
    end=25-lag;recent=v[end-3:end];early=v[end-9:end-6]
    counts=(int(np.isfinite(recent).sum()),int(np.isfinite(early).sum()))
    if min(counts)<2:return np.nan,np.nan,counts
    baseline=float(np.nanmedian(recent));return baseline-float(np.nanmedian(early)),baseline,counts


def neighbor_stats(delta,baseline,min_neighbors=2):
    valid=np.isfinite(delta)&np.isfinite(baseline);n=int(valid.sum())
    if n<min_neighbors:return n,np.nan,np.nan
    delta=np.asarray(delta)[valid];baseline=np.asarray(baseline)[valid]
    rising=(delta>=3)&(delta/np.maximum(baseline-delta,1)>=.25)
    return n,float(delta.mean()),float(rising.mean())


def forecast_features(frame):
    """Fixed leads 1..6 and 19..24, no true-peak anchoring."""
    result={}
    for name in WEATHER:
        vals=frame[name+'_fc'].to_numpy(float)
        require(len(vals)==24,'Forecast horizon must be 24')
        first=vals[:6];last=vals[18:];a=np.isfinite(first).sum();b=np.isfinite(last).sum()
        result['forecast_'+name+'_valid_hours']=int(np.isfinite(vals).sum())
        result['forecast_'+name+'_delta']=float(np.nanmean(last)-np.nanmean(first)) if a>=4 and b>=4 else np.nan
    v=frame.precipitation_fc.to_numpy(float)
    result['forecast_precipitation_total']=float(v.sum()) if np.isfinite(v).all() else np.nan
    return result


def match_controls(days):
    """Fixed same-station/month baseline-only matching, caliper5; replacement."""
    pairs=[]
    for sid,g in days.groupby('station_id',sort=True):
        controls=g[(~g.is_rise_event)&np.isfinite(g.local_pm2_5_baseline_lag1)].sort_values(['decision_time_utc','dataset_row'])
        for e in g[g.is_rise_event].itertuples():
            if not np.isfinite(e.local_pm2_5_baseline_lag1) or controls.empty:continue
            distance=(controls.local_pm2_5_baseline_lag1-e.local_pm2_5_baseline_lag1).abs()
            if distance.min()>5:continue
            c=controls.loc[distance.idxmin()]
            pairs.append(dict(event_row=e.dataset_row,control_row=int(c.dataset_row),station_id=sid,
             decision_time_utc=e.decision_time_utc,control_time=c.decision_time_utc,rise_bin=e.rise_bin,
             baseline_difference=float(e.local_pm2_5_baseline_lag1-c.local_pm2_5_baseline_lag1)))
    return pd.DataFrame(pairs,columns=['event_row','control_row','station_id','decision_time_utc','control_time','rise_bin','baseline_difference'])


def raw_aq(path,begin,end,stations):
    parts=[]
    for batch in pq.ParquetFile(path).iter_batches(batch_size=65536,columns=['station_id','timestamp']+POLS):
        f=batch.to_pandas();f.timestamp=pd.to_datetime(f.timestamp,utc=True)
        f=f[(f.timestamp>=begin)&(f.timestamp<=end)&f.station_id.isin(stations)]
        if len(f):parts.append(f)
    require(parts,'No local AQ observations')
    f=pd.concat(parts,ignore_index=True);require(not f.duplicated(['station_id','timestamp']).any(),'Duplicate AQ keys')
    return {sid:g.set_index('timestamp')[POLS].sort_index() for sid,g in f.groupby('station_id')}


def extract_case(case,country,month,dataset,stations):
    days=pd.read_csv(case/'enriched_station_days.csv',usecols=['dataset_row','station_id','decision_time_utc','is_rise_event','rise_abs','rise_bin','issue_pm25'])
    days.decision_time_utc=pd.to_datetime(days.decision_time_utc,utc=True)
    require(days.dataset_row.is_unique and days.is_rise_event.dtype==bool,'Bad case labels')
    require((days.decision_time_utc.dt.strftime('%Y-%m')==month).all(),'Case dates outside requested month')
    meta=json.loads((case/'metadata.json').read_text());require(meta['country']==country and meta['month']==month,'Case mismatch')
    src=dataset/f'{country}_previous_runs'/'processed'
    aqfile=Path(json.loads((src/'aq_manifest.json').read_text())['aq_clean_file'])
    begin=pd.Timestamp(month+'-01',tz='UTC');end=begin+pd.offsets.MonthBegin(1)
    st=stations[stations.country==country].set_index('station_id')
    aq=raw_aq(aqfile,begin-pd.Timedelta(hours=24),end,st.index)
    forecasts=pd.read_parquet(case/'trajectories.parquet',columns=['dataset_row','lead_h']+[n+'_fc' for n in WEATHER],filters=[('lead_h','>=',1),('lead_h','<=',24)])
    fc={int(row):g.sort_values('lead_h') for row,g in forecasts.groupby('dataset_row')}
    require(all(np.array_equal(g.lead_h.to_numpy(),np.arange(1,25)) for g in fc.values()),'Forecast leads not uniquely 1..24')
    geometry={sid:distance_km(r.lat,r.lon,st.lat.to_numpy(),st.lon.to_numpy()) for sid,r in st.iterrows()}
    records=[]
    for row in days.itertuples(index=False):
        t=row.decision_time_utc; sid=row.station_id
        require(t.hour==8 and t.minute==0,'Issue not 08 UTC')
        times=pd.date_range(t-pd.Timedelta(hours=24),t,freq='h')
        require(times.max()<=t,'Future observation reached precursor extraction')
        rec={'dataset_row':row.dataset_row};local=aq.get(sid,pd.DataFrame(columns=POLS)).reindex(times)
        for pol in POLS:
            for lag in LAGS:
                delta,baseline,counts=trend(local[pol],lag)
                rec[f'local_{pol}_delta_lag{lag}']=delta;rec[f'local_{pol}_baseline_lag{lag}']=baseline
                rec[f'local_{pol}_recent_valid_lag{lag}']=counts[0];rec[f'local_{pol}_early_valid_lag{lag}']=counts[1]
        # Build all neighbors at fixed historical windows, never future-selected peaks.
        near=[n for n,d in zip(st.index,geometry[sid]) if n!=sid and d<=100 and n in aq]
        neighbors={lag:[] for lag in LAGS}
        for n in near:
            vals=aq[n].pm2_5.reindex(times)
            distance=float(geometry[sid][st.index.get_loc(n)])
            for lag in LAGS:
                delta,baseline,_=trend(vals,lag);neighbors[lag].append((distance,delta,baseline))
        for radius in RADII:
            for lag in LAGS:
                subset=[v for v in neighbors[lag] if v[0]<=radius]
                n,delta,fraction=neighbor_stats(np.array([v[1] for v in subset]),np.array([v[2] for v in subset]))
                rec[f'neighbor_count_{radius}km_lag{lag}']=n
                rec[f'neighbor_mean_delta_{radius}km_lag{lag}']=delta
                rec[f'neighbor_rising_fraction_{radius}km_lag{lag}']=fraction
        rec.update(forecast_features(fc[row.dataset_row]));records.append(rec)
    result=days.merge(pd.DataFrame(records),on='dataset_row',validate='one_to_one');result['case']=country+'_'+month.replace('-','');result['country']=country;result['month']=month
    provenance=[manifest(case/'enriched_station_days.csv'),manifest(case/'trajectories.parquet'),manifest(src/'aq_manifest.json'),manifest(aqfile),manifest(src/'feature_names.json')]
    return result,provenance


def fixed_rule_scores(days):
    """Predeclared neighbor-majority and local-rise warnings, no threshold fitting."""
    rows=[]
    for radius in RADII:
        for lag in LAGS:
            name=f'neighbor_rising_fraction_{radius}km_lag{lag}'
            rules=[(f'neighbor_majority_{radius}km_lag{lag}',days[name],.5)]
            if radius==50:
                d=days[f'local_pm2_5_delta_lag{lag}'];b=days[f'local_pm2_5_baseline_lag{lag}']
                # Early baseline = recent minus delta, same absolute/relative criterion.
                score=pd.Series(np.where(np.isfinite(d)&np.isfinite(b),((d>=3)&(d/np.maximum(b-d,1)>=.25)).astype(float),np.nan),index=days.index)
                rules.append((f'local_pm25_rise_lag{lag}',score,.5))
            for name,signal,cut in rules:
                valid=np.isfinite(signal);warning=signal>=cut
                for severity in [3,5,10,15,25,40]:
                    truth=days.is_rise_event&(days.rise_abs>=severity)
                    tp=int((valid&warning&truth).sum());fp=int((valid&warning&~truth).sum());fn=int((valid&~warning&truth).sum());tn=int((valid&~warning&~truth).sum())
                    rows.append(dict(rule=name,severity_min=severity,available_days=int(valid.sum()),unknown_days=int((~valid).sum()),
                     true_events_total=int(truth.sum()),true_events_available=int((truth&valid).sum()),tp=tp,fp=fp,fn=fn,tn=tn,
                     base_event_rate=(tp+fn)/int(valid.sum()) if valid.sum() else np.nan,
                     precision_lift=(tp/(tp+fp))/((tp+fn)/int(valid.sum())) if tp+fp and tp+fn else np.nan,
                     precision=tp/(tp+fp) if tp+fp else np.nan,recall=tp/(tp+fn) if tp+fn else np.nan,
                     false_alarm_rate=fp/(fp+tn) if fp+tn else np.nan))
    return rows


def common_warning_scores(days):
    """Compare local/neighbor warnings on exactly the same available days."""
    rows=[]
    for lag in LAGS:
        valid=np.isfinite(days[f'neighbor_rising_fraction_50km_lag{lag}'])&np.isfinite(days[f'local_pm2_5_delta_lag{lag}'])&np.isfinite(days[f'local_pm2_5_baseline_lag{lag}'])
        for rec in fixed_rule_scores(days[valid]):
            if rec['rule'] in [f'neighbor_majority_50km_lag{lag}',f'local_pm25_rise_lag{lag}']:
                rec['excluded_days']=int((~valid).sum());rows.append(rec)
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--replicates',type=int,default=500)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose new directory');require(args.replicates>=100,'At least 100 replicates')
    out=args.out_dir;out.mkdir(parents=True)
    definitions=dict(observation_lags_hours=LAGS,neighbor_radii_km=RADII,min_neighbors=2,window='three-hour medians, >=2 observations each; recent ends -lag, early ends -lag-6',
      matching='same station/month; lag1 recent PM25 median caliper5; closest then earliest date; replacement; no weather matching',
      primary_features=PRIMARY,forecast='mean lead19..24 minus lead1..6, >=4 observed forecasts each; precipitation sum requires24/24',
      fixed_warnings='neighbor rising fraction >=.5 with >=2 usable neighbors; neighbor/local trend rise>=3 and >=25% of early median, floored at1',
      uncertainty='500 crossed station/3-day UTC blocks; matched event/control weights; fixed matching, min5 stations and blocks',
      test_status='2026 previously inspected; fixed-definition temporal confirmation, not untouched test',limits=LIMITS)
    (out/'frozen_definitions.json').write_text(json.dumps(definitions,indent=2))
    dataset=Path('datasets_2022_2026');stations=pd.read_csv(dataset/'europe_previous_runs_context'/'processed'/'stations.csv')
    split=json.loads(Path('results/europe_2022_2026_tcn_static/split.json').read_text())
    provenance=[manifest(Path(__file__)),manifest(dataset/'europe_previous_runs_context'/'processed'/'stations.csv'),manifest(Path('results/europe_2022_2026_tcn_static/split.json')),manifest(out/'frozen_definitions.json')]
    summaries=[];matched=[];coverage=[];warnings=[];common_warnings=[];all_days=[];all_pairs=[]
    features=[f'local_{pol}_delta_lag{lag}' for pol in POLS for lag in LAGS]+[f'neighbor_{stat}_{r}km_lag{lag}' for stat in ['mean_delta','rising_fraction'] for r in RADII for lag in LAGS]+['forecast_'+n+'_delta' for n in WEATHER]+['forecast_precipitation_total']
    # Training and validation complete first; test uses identical frozen definitions.
    for month in ['2025-01','2025-07','2026-01','2026-07']:
        for country in ['PL','DE','CZ']:
            name=country+'_'+month.replace('-','');print('[precursor] '+name,flush=True)
            if month.startswith('2025'):case=Path('results/event_replication_202501_202507_20261009/cases')/name
            elif name=='PL_202601':case=Path('results/event_enrichment_PL_202601_20261009_v2')
            else:case=Path('results/event_replication_heldout_202601_202607_20261009/cases')/name
            days,source=extract_case(case,country,month,dataset,stations);provenance.extend(source)
            phases=[]
            for t in days.decision_time_utc:
                phase=next((k for k in ['train','val','test'] if pd.Timestamp(split[k+'_start'],tz='UTC')<=t<=pd.Timestamp(split[k+'_end'],tz='UTC')),None)
                require(phase is not None,'Unassigned split');phases.append(phase)
            require(len(set(phases))==1,'Case crosses model split');phase=phases[0];days['split']=phase
            pairs=match_controls(days);pairs['case']=name;pairs['split']=phase
            by=days.set_index('dataset_row')
            for feature in features:
                pairs[feature]=by[feature].reindex(pairs.event_row).to_numpy()-by[feature].reindex(pairs.control_row).to_numpy()
                for bin_ in ['all']+(['3-5','5-10','10-15','15-25','25-40','40+'] if feature in PRIMARY else []):
                    g=pairs if bin_=='all' else pairs[pairs.rise_bin==bin_]
                    ci=cluster_interval(g,feature,np.random.default_rng(42),args.replicates,3,control_date='control_time')
                    matched.append(dict(case=name,split=phase,feature=feature,rise_bin=bin_,total_pairs=len(g),**ci))
                for label,g in [('rise',days[days.is_rise_event]),('nonrise',days[~days.is_rise_event])]:
                    summaries.append(dict(case=name,split=phase,group=label,feature=feature,total_days=len(g),valid_days=int(g[feature].notna().sum()),missing_fraction=float(g[feature].isna().mean()),mean=float(g[feature].mean()),median=float(g[feature].median())))
            for rule in fixed_rule_scores(days):warnings.append(dict(case=name,split=phase,**rule))
            for rule in common_warning_scores(days):common_warnings.append(dict(case=name,split=phase,**rule))
            coverage.append(dict(case=name,split=phase,days=len(days),rises=int(days.is_rise_event.sum()),stations=days.station_id.nunique(),matched_rises=len(pairs),matched_fraction=len(pairs)/days.is_rise_event.sum()))
            all_days.append(days);all_pairs.append(pairs)
            # Case output checkpoints are additive in this new destination.
            days.to_csv(out/(name+'_features.csv'),index=False)
    pd.DataFrame(coverage).to_csv(out/'coverage.csv',index=False);pd.DataFrame(summaries).to_csv(out/'feature_distributions.csv',index=False)
    m=pd.DataFrame(matched);m.to_csv(out/'matched_precursor_associations.csv',index=False)
    w=pd.DataFrame(warnings);w.to_csv(out/'fixed_warning_metrics.csv',index=False)
    pd.DataFrame(common_warnings).to_csv(out/'common_warning_metrics.csv',index=False)
    pd.concat(all_pairs,ignore_index=True).to_csv(out/'matched_pairs.csv',index=False)
    metadata=dict(command=sys.argv,definitions=definitions,provenance=provenance,features=features,primary_features=PRIMARY)
    (out/'metadata.json').write_text(json.dumps(metadata,indent=2))
    report='# Pre-issue precursor diagnostic\n\n'+markdown_table(pd.DataFrame(coverage))+'\n\n'
    for phase in ['train','val','test']:
        report+=f'## {phase}: fixed primary matched event-minus-control associations\n\n'+markdown_table(m[(m.split==phase)&(m.rise_bin=='all')&m.feature.isin(PRIMARY)][['case','feature','n','mean','ci_low','ci_high']].round(4))+'\n\n'
    report+='## Fixed one-hour-delayed warnings\n\n'+markdown_table(w[(w.severity_min==3)&w.rule.isin(['neighbor_majority_50km_lag1','local_pm25_rise_lag1'])][['case','split','rule','available_days','unknown_days','tp','fp','fn','precision','recall','false_alarm_rate']].round(4))+'\n\n'
    common=pd.DataFrame(common_warnings)
    report+='## Local and neighbor warnings on identical available days\n\n'+markdown_table(common[(common.severity_min==3)&common.rule.str.endswith('lag1')][['case','split','rule','available_days','base_event_rate','precision','precision_lift','recall','false_alarm_rate']].round(4))+'\n\nPrecision lift compares warning precision with rise prevalence on the same available days. Rates are point estimates, without confidence intervals; different cases have different event prevalence.\n\n'
    report+='## Limits\n\n'+LIMITS+'\n\nFeature validity requires >=2 originally observed values in each three-hour AQ window, and >=2 usable neighbors for neighborhood summaries. Controls are non-rises matched within station/month using only a pre-issue PM25 median (±5). Unknown signals are excluded from rule metrics, with availability denominators explicit. Rule events are station-days, not hourly exceedances or distinct regional episodes. Severe-rule false alarms include smaller rises, so severity-specific rates have different negative classes. Uncertainty is fixed-match crossed station/three-day-block resampling, at least five stations and five blocks; intervals omitted for insufficient support. Feature-specific available-case means need not compare identical cohorts. Full severity tables and 25/50/100km, 0/1/3h sensitivity are in CSVs. No model execution, training or downloads. Existing results preserved.\n'
    (out/'report.md').write_text(report)
    plot(out,m)
    print('[precursor] complete '+str(out/'report.md'),flush=True)


def plot(out,m):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/pm25-matplotlib')
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    names=['local_pm2_5_delta_lag1','neighbor_mean_delta_50km_lag1','neighbor_rising_fraction_50km_lag1','forecast_relative_humidity_2m_delta']
    fig,axes=plt.subplots(2,2,figsize=(14,10),layout='constrained')
    colors={'train':'#9467bd','val':'#ff7f0e','test':'#1f77b4'}
    for ax,feature in zip(axes.flat,names):
        g=m[(m.feature==feature)&(m.rise_bin=='all')].sort_values(['split','case']);x=np.arange(len(g))
        for i,r in enumerate(g.itertuples()):
            ax.scatter(r.mean,i,color=colors[r.split])
            if np.isfinite(r.ci_low):ax.plot([r.ci_low,r.ci_high],[i,i],color=colors[r.split])
        ax.axvline(0,color='gray',linestyle=':');ax.set_yticks(x,g['split']+' '+g.case);ax.set_title(feature.replace('_',' '));ax.set_xlabel('Matched event − control; 95% crossed cluster interval')
    fig.suptitle('Fixed pre-issue signals: 1h observation delay; no fitting or causal attribution')
    fig.savefig(out/'primary_associations.png',dpi=150);plt.close(fig)
    with (out/'report.md').open('a') as f:f.write('\n[Primary association figure](primary_associations.png)\n')

if __name__=='__main__':main()
