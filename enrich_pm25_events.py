#!/usr/bin/env python3
"""Offline, month-bounded retrospective pollutant/weather/spatial event pilot.
Preserves the source event definition. ERA5 and future pollutants are hindsight
evidence only; every cause attribution remains unknown. No network or training.
"""
import argparse
import json
import os
os.environ.setdefault("MPLCONFIGDIR", "/tmp/pm25-matplotlib")
from pathlib import Path
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from audit_pm25_expanded import require, manifest

POLS=['pm2_5','pm10','no2','o3']
WEATHER=['temperature_2m','relative_humidity_2m','pressure_msl','precipitation','wind_u_10m','wind_v_10m']


def ratio(a,b):
    return float(a/b) if np.isfinite(a) and np.isfinite(b) and b>0 else np.nan


def correlation(a,b,min_hours=12):
    good=np.isfinite(a)&np.isfinite(b)
    if good.sum()<min_hours or np.std(a[good])==0 or np.std(b[good])==0:return np.nan
    return float(np.corrcoef(a[good],b[good])[0,1])


def distance_km(lat,lon,lat2,lon2):
    lat,lon,lat2,lon2=map(np.deg2rad,[lat,lon,lat2,lon2])
    q=np.sin((lat2-lat)/2)**2+np.cos(lat)*np.cos(lat2)*np.sin((lon2-lon)/2)**2
    return 6371*2*np.arcsin(np.sqrt(np.clip(q,0,1)))


def longest_run(values):
    best=current=0
    for value in values:
        current=current+1 if value else 0;best=max(best,current)
    return best


def load_window(path,columns,start,end):
    frame=pd.read_parquet(path,columns=columns,filters=[('timestamp','>=',start),('timestamp','<=',end)])
    frame.timestamp=pd.to_datetime(frame.timestamp,utc=True)
    require(not frame.timestamp.duplicated().any(),f'Duplicate hourly timestamps: {path}')
    require((frame.timestamp==frame.timestamp.dt.floor('h')).all(),f'Non-hour timestamps: {path}')
    return frame.set_index('timestamp').sort_index()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset-root',type=Path,default=Path('datasets_2022_2026'))
    p.add_argument('--events',type=Path,default=Path('results/europe_2022_2026_event_causes/events.csv'))
    p.add_argument('--country',default='PL');p.add_argument('--month',default='2026-01')
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--radii-km',type=float,nargs='+',default=[25,50,100])
    p.add_argument('--neighbor-time-window-hours',type=int,default=2)
    p.add_argument('--control-baseline-caliper',type=float,default=5)
    p.add_argument('--control-rh-caliper',type=float,default=10)
    p.add_argument('--control-temperature-caliper',type=float,default=5)
    p.add_argument('--plots-per-bin',type=int,default=1)
    args=p.parse_args();require(not args.out_dir.exists(),'Output exists; choose a new path')
    require(all(r>0 for r in args.radii_km),'Radii must be positive')
    require(args.neighbor_time_window_hours>=0 and args.plots_per_bin>=0,'Window and plots must be nonnegative')
    begin=pd.Timestamp(args.month+'-01',tz='UTC');finish=begin+pd.offsets.MonthBegin(1)
    require(all(c>0 for c in [args.control_baseline_caliper,args.control_rh_caliper,args.control_temperature_caliper]),"Control calipers must be positive")
    selected=[]
    for chunk in pd.read_csv(args.events,chunksize=20000):
        t=pd.to_datetime(chunk.decision_time_utc,utc=True)
        part=chunk[(chunk.country==args.country)&(t>=begin)&(t<finish)].copy()
        if len(part):selected.append(part)
    require(selected,'No source station-days for country/month')
    events=pd.concat(selected,ignore_index=True)
    events.decision_time_utc=pd.to_datetime(events.decision_time_utc,utc=True)
    require(not events.duplicated(['station_id','decision_time_utc']).any(),'Duplicate source event keys')
    require((events.decision_time_utc.dt.hour==8).all(),'Source issue hours differ from 08 UTC')
    src=args.dataset_root/f'{args.country}_previous_runs'/'processed'
    aq_manifest=json.loads((src/'aq_manifest.json').read_text())
    era=json.loads((src/'era5_manifest.json').read_text());forecasts=json.loads((src/'previous_runs_manifest.json').read_text())
    station=pd.read_csv(args.dataset_root/'europe_previous_runs_context'/'processed'/'stations.csv')
    station=station[station.country==args.country].set_index('station_id')
    lower=begin-pd.Timedelta(days=2);upper=finish+pd.Timedelta(days=2)
    provenance=[manifest(args.events),manifest(src/'aq_manifest.json'),manifest(Path(aq_manifest['aq_clean_file'])),manifest(Path(__file__))]
    parts=[]
    # Filter each Arrow batch before retaining data; full country-years stay off heap.
    for batch in pq.ParquetFile(aq_manifest['aq_clean_file']).iter_batches(batch_size=65536,columns=['station_id','timestamp']+POLS):
        frame=batch.to_pandas();frame.timestamp=pd.to_datetime(frame.timestamp,utc=True)
        frame=frame[(frame.timestamp>=lower)&(frame.timestamp<=upper)]
        if len(frame):parts.append(frame)
    require(parts, 'No cached AQ rows in requested time window')
    aq=pd.concat(parts,ignore_index=True);del parts
    require(not aq.duplicated(['station_id','timestamp']).any(),'Duplicate clean AQ station/timestamp keys')
    aq_by={sid:f.set_index('timestamp')[POLS].sort_index() for sid,f in aq.groupby('station_id',sort=True)}
    weather={};future={}
    for sid in sorted(events.station_id.unique()):
        print(f'[enrich] loading station {sid}',flush=True)
        weather[sid]=load_window(Path(era[sid]),['timestamp']+WEATHER,lower,upper)
        future[sid]=load_window(Path(forecasts[sid]),['timestamp']+[f+'_fc' for f in WEATHER],lower,upper)
        provenance.extend([manifest(Path(era[sid])),manifest(Path(forecasts[sid]))])
    flag_path=src/'pm25_pm10_qc_flags.csv'
    flags=pd.read_csv(flag_path) if flag_path.exists() and flag_path.stat().st_size else pd.DataFrame()
    if len(flags):flags.timestamp=pd.to_datetime(flags.timestamp,utc=True)
    provenance.extend([manifest(src/name) for name in ['era5_manifest.json','previous_runs_manifest.json']])
    provenance.extend([manifest(args.events.parent/'metadata.json'),manifest(args.dataset_root/'europe_previous_runs_context'/'processed'/'stations.csv')])
    if flag_path.exists():provenance.append(manifest(flag_path))
    out=args.out_dir;out.mkdir(parents=True,exist_ok=False)
    (out/'plots').mkdir()
    records=[];trajectories=[];pairs=[]
    for _,source in events.sort_values(['station_id','decision_time_utc']).iterrows():
        sid=source.station_id;t0=source.decision_time_utc
        require(sid in aq_by and sid in station.index,f'Station missing from cache/metadata: {sid}')
        ts=pd.date_range(t0-pd.Timedelta(hours=24),t0+pd.Timedelta(hours=24),freq='h')
        observed=aq_by[sid].reindex(ts).join(weather[sid].reindex(ts))
        predicted=future[sid].reindex(ts)
        future_obs=observed.loc[t0+pd.Timedelta(hours=1):t0+pd.Timedelta(hours=24)]
        peak_time=t0+pd.Timedelta(hours=int(source.peak_lead_h))
        onset_time=t0+pd.Timedelta(hours=float(source.onset_lead_h)) if pd.notna(source.onset_lead_h) else None
        rec=source.to_dict()
        # Preserve legacy fields explicitly: weather source fields represent forecasts,
        # not exact issue-time observations; added features have obs_era5/obs_aq prefixes.
        for key in list(rec):
            if key.startswith(('temperature_','humidity_','pressure_','precip_','wind_')) or key in ['signature']:
                rec['legacy_forecast_'+key]=rec.pop(key)
        rec['cause_attribution']='unknown';rec['weather_source']='ERA5 retrospective reanalysis'
        rec['wind_units']='cache units; original hourly_units not retained'
        above=np.isfinite(future_obs.pm2_5)&(future_obs.pm2_5>=source.onset_threshold)
        peak_index=int(source.peak_lead_h)-1
        episode_end=None
        if above.iloc[peak_index]:
            right=peak_index
            while right+1<len(above) and above.iloc[right+1]:right+=1
            episode_end=future_obs.index[right]
            rec['threshold_run_end_lead_h']=right+1
            rec['threshold_run_end_right_censored']=bool(right==23 or not np.isfinite(future_obs.pm2_5.iloc[right+1]))
        else:
            rec['threshold_run_end_lead_h']=np.nan
            rec['threshold_run_end_right_censored']=True
        base=observed.loc[t0-pd.Timedelta(hours=2):t0,POLS].median()
        rec['baseline_pm25_cache_minus_source']=float(base.pm2_5-source.issue_pm25)
        rec['peak_pm25_cache_minus_source']=float(observed.loc[peak_time,'pm2_5']-source.peak_pm25)
        require(np.isclose(base.pm2_5,source.issue_pm25,atol=.002,rtol=1e-5),'Baseline differs from source definition')
        require(np.isclose(observed.loc[peak_time,'pm2_5'],source.peak_pm25,atol=.002,rtol=1e-5),'Peak differs from source/cache QC')
        for pol in POLS:
            rec['obs_aq_'+pol+'_baseline_median3']=base[pol]
            rec['obs_aq_'+pol+'_valid_target_hours']=int(future_obs[pol].notna().sum())
            for point,time in [('issue',t0),('onset',onset_time),('peak',peak_time),('end',t0+pd.Timedelta(hours=24)),('event_end',episode_end)]:
                rec['obs_aq_'+pol+'_'+point]=observed.loc[time,pol] if time is not None else np.nan
            rec['obs_aq_'+pol+'_change_to_pm25_peak']=rec['obs_aq_'+pol+'_peak']-rec['obs_aq_'+pol+'_issue']
            rec['obs_aq_'+pol+'_correlation_pm25']=correlation(future_obs.pm2_5.to_numpy(),future_obs[pol].to_numpy())
        for point in ['issue','onset','peak','end','event_end']:
            rec['obs_aq_pm25_pm10_ratio_'+point]=ratio(rec['obs_aq_pm2_5_'+point],rec['obs_aq_pm10_'+point])
        for feature in WEATHER:
            for point,time in [('issue',t0),('onset',onset_time),('peak',peak_time),('end',t0+pd.Timedelta(hours=24)),('event_end',episode_end)]:
                rec['obs_era5_'+feature+'_'+point]=observed.loc[time,feature] if time is not None else np.nan
            rec['obs_era5_'+feature+'_change_to_peak']=rec['obs_era5_'+feature+'_peak']-rec['obs_era5_'+feature+'_issue']
            rec['obs_era5_'+feature+'_valid_target_hours']=int(future_obs[feature].notna().sum())
        rec['obs_era5_wind_speed_cache_units_issue']=np.hypot(observed.loc[t0,'wind_u_10m'],observed.loc[t0,'wind_v_10m'])
        rec['obs_era5_wind_speed_cache_units_peak']=np.hypot(observed.loc[peak_time,'wind_u_10m'],observed.loc[peak_time,'wind_v_10m'])
        rec['obs_era5_precipitation_sum_to_peak']=observed.loc[t0+pd.Timedelta(hours=1):peak_time,'precipitation'].sum(min_count=1)
        above=np.isfinite(future_obs.pm2_5)&(future_obs.pm2_5>=source.onset_threshold)
        rec['observed_longest_above_onset_threshold_hours']=longest_run(above)
        rec['qc_removed_hours']=int(((flags.station_id==sid)&(flags.timestamp>=t0)&(flags.timestamp<=t0+pd.Timedelta(hours=24))).sum()) if len(flags) else 0
        tags=[]
        for label,column,threshold in [('pm10_co_rise','obs_aq_pm10_change_to_pm25_peak',3),('no2_co_rise','obs_aq_no2_change_to_pm25_peak',5),('rh_increase','obs_era5_relative_humidity_2m_change_to_peak',10)]:
            if np.isfinite(rec[column]) and rec[column]>=threshold:tags.append(label)
        rec['descriptive_signatures']='|'.join(tags) or 'unclassified'
        rec['aq_peak_missing_covariates']=int(sum(not np.isfinite(rec['obs_aq_'+p+'_peak']) for p in ['pm10','no2','o3']))
        home=station.loc[sid];dist=distance_km(home.lat,home.lon,station.lat.to_numpy(),station.lon.to_numpy())
        localpairs=[]
        for nsid,km in zip(station.index,dist):
            if nsid==sid or not np.isfinite(km) or km>max(args.radii_km) or nsid not in aq_by:continue
            series=aq_by[nsid].pm2_5
            basevals=series.reindex(pd.date_range(t0-pd.Timedelta(hours=2),t0,freq='h')).to_numpy()
            nb=float(np.nanmedian(basevals)) if np.isfinite(basevals).any() else np.nan
            around=series.reindex(pd.date_range(peak_time-pd.Timedelta(hours=args.neighbor_time_window_hours),peak_time+pd.Timedelta(hours=args.neighbor_time_window_hours),freq='h')).to_numpy()
            nearpeak=float(np.nanmax(around)) if np.isfinite(around).any() else np.nan
            delta=nearpeak-nb
            comp=series.reindex(future_obs.index).to_numpy()
            item=dict(dataset_row=source.dataset_row,station_id=sid,neighbor_station_id=nsid,distance_km=km,
                neighbor_baseline=nb,neighbor_peak_near_event_peak=nearpeak,neighbor_delta=delta,
                overlapping_future_hours=int((np.isfinite(comp)&np.isfinite(future_obs.pm2_5)).sum()),
                correlation=correlation(future_obs.pm2_5.to_numpy(),comp),
                neighbor_rise=bool(delta>=3 and delta/max(nb,1)>=.25) if np.isfinite(delta) else np.nan)
            pairs.append(item);localpairs.append(item)
        for radius in args.radii_km:
            subset=[q for q in localpairs if q['distance_km']<=radius];valid=[q for q in subset if np.isfinite(q['neighbor_delta'])]
            rec[f'neighbors_{radius:g}km_count']=len(subset);rec[f'neighbors_{radius:g}km_usable']=len(valid)
            rec[f'neighbors_{radius:g}km_rise_fraction']=np.mean([q['neighbor_rise'] for q in valid]) if valid else np.nan
        trajectories.append(pd.concat([observed,predicted],axis=1).assign(timestamp=ts,station_id=sid,dataset_row=source.dataset_row,lead_h=(ts-t0)/pd.Timedelta(hours=1)))
        records.append(rec)
    result=pd.DataFrame(records);result.to_csv(out/'enriched_station_days.csv',index=False)
    pd.concat(trajectories,ignore_index=True).to_parquet(out/'trajectories.parquet',index=False)
    pd.DataFrame(pairs).to_csv(out/'neighbor_pairs.csv',index=False)
    # Same station/month/issue hour, baseline and issue-weather calipers; no reuse
    # restriction (explicit matching with replacement). Non-event future is a hindsight control.
    controls=[]
    for _,event in result[result.is_rise_event].iterrows():
        candidate=result[(result.station_id==event.station_id)&~result.is_rise_event].copy()
        for col,caliper in [('issue_pm25',args.control_baseline_caliper),('obs_era5_relative_humidity_2m_issue',args.control_rh_caliper),('obs_era5_temperature_2m_issue',args.control_temperature_caliper)]:
            candidate=candidate[np.isfinite(candidate[col])&np.isfinite(event[col])&((candidate[col]-event[col]).abs()<=caliper)]
        if candidate.empty:continue
        score=(candidate.issue_pm25-event.issue_pm25).abs()/max(args.control_baseline_caliper,1e-9)
        score+=(candidate.obs_era5_relative_humidity_2m_issue-event.obs_era5_relative_humidity_2m_issue).abs()/max(args.control_rh_caliper,1e-9)
        score+=(candidate.obs_era5_temperature_2m_issue-event.obs_era5_temperature_2m_issue).abs()/max(args.control_temperature_caliper,1e-9)
        chosen=candidate.loc[score.idxmin()]
        match=dict(event_row=event.dataset_row,control_row=chosen.dataset_row,station_id=event.station_id,matching_score=float(score.min()))
        # Compare equal horizons, not each day's differently selected peak.
        lead=int(event.peak_lead_h)
        es=aq_by[event.station_id];ws=weather[event.station_id]
        for feature in ['pm10','no2','o3','relative_humidity_2m','temperature_2m']:
            data=es if feature in POLS else ws
            values=[]
            for item in [event,chosen]:
                t=item.decision_time_utc
                values.append(data.reindex([t,t+pd.Timedelta(hours=lead)])[feature].diff().iloc[-1])
            match[feature+'_event_change']=values[0];match[feature+'_control_change']=values[1]
            match[feature+'_paired_difference']=values[0]-values[1]
        controls.append(match)
    pd.DataFrame(controls).to_csv(out/'matched_controls.csv',index=False)
    rises=result[result.is_rise_event]
    rows=[]
    for label in ['3-5','5-10','10-15','15-25','25-40','40+']:
        group=rises[rises.rise_bin==label]
        rows.append(dict(rise_bin=label,events=len(group),median_rise=group.rise_abs.median(),
            median_pm10_change=group.obs_aq_pm10_change_to_pm25_peak.median(),pm10_peak_available=int(group.obs_aq_pm10_peak.notna().sum()),
            median_no2_change=group.obs_aq_no2_change_to_pm25_peak.median(),no2_peak_available=int(group.obs_aq_no2_peak.notna().sum()),
            median_rh_change=group.obs_era5_relative_humidity_2m_change_to_peak.median(),
            median_tcn_static_peak_underprediction=group.tcn_static_under_at_peak.median() if 'tcn_static_under_at_peak' in group else np.nan,
            median_neighbors50km_rise_fraction=group['neighbors_50km_rise_fraction'].median() if 50 in args.radii_km else np.nan))
        if len(group) and args.plots_per_bin:
            for _,event in group.assign(offset=(group.rise_abs-group.rise_abs.median()).abs()).sort_values(['offset','dataset_row']).head(args.plots_per_bin).iterrows():
                trajectory=next(f for f in trajectories if f.dataset_row.iloc[0]==event.dataset_row)
                fig,ax=plt.subplots(3,1,figsize=(11,8),sharex=True)
                for pol in POLS:ax[0].plot(trajectory.lead_h,trajectory[pol],label=pol)
                ax[0].legend();ax[0].set_ylabel('Pollutants (cache µg/m³)')
                ax[1].plot(trajectory.lead_h,trajectory.relative_humidity_2m,label='ERA5 RH')
                ax[1].plot(trajectory.lead_h,trajectory.relative_humidity_2m_fc,label='Forecast RH',linestyle='--')
                ax[1].legend();ax[1].set_ylabel('RH (%)')
                for pol in ['temperature_2m','temperature_2m_fc']:ax[2].plot(trajectory.lead_h,trajectory[pol],label=pol)
                ax[2].legend();ax[2].set_ylabel('Temperature (°C)');ax[2].set_xlabel('Hours from 08 UTC issue (0)')
                for a in ax:
                    a.axvline(0,color='grey');a.axvline(event.peak_lead_h,color='red',linestyle=':')
                fig.suptitle(f'{event.station_id} {event.decision_time_utc} | rise bin {label} | cause unknown')
                fig.tight_layout();fig.savefig(out/'plots'/f'{int(event.dataset_row)}.png',dpi=130);plt.close(fig)
    pd.DataFrame(rows).to_csv(out/'severity_summary.csv',index=False)
    paired=[]
    if controls:
        matches=pd.DataFrame(controls)
        for feature in ['pm10','no2','o3','relative_humidity_2m','temperature_2m']:
            vals=matches[feature+'_paired_difference'].dropna()
            paired.append(dict(feature=feature,valid_pairs=len(vals),median_paired_difference=vals.median(),mean_paired_difference=vals.mean()))
    pd.DataFrame(paired).to_csv(out/'control_associations.csv',index=False)
    metadata=dict(country=args.country,month=args.month,station_days=len(result),rises=len(rises),matched_rises=len(controls),stations=result.station_id.nunique(),
        source_event_definition=json.loads((args.events.parent/'metadata.json').read_text())['event_definition'],
        neighbor_definition=dict(radii_km=args.radii_km,peak_window_hours=args.neighbor_time_window_hours,min_correlation_overlap_hours=12,scope='same-country stations only'),
        control_definition=dict(same_station_month=True,baseline_caliper=args.control_baseline_caliper,rh_caliper=args.control_rh_caliper,temperature_caliper=args.control_temperature_caliper,replacement=True,equal_horizon=True),
        qc_provenance=aq_manifest.get('eea_quality_control'),provenance=provenance,parameters=vars(args).copy())
    metadata['parameters']={k:str(v) if isinstance(v,Path) else v for k,v in metadata['parameters'].items()}
    (out/'metadata.json').write_text(json.dumps(metadata,indent=2))
    text='# Retrospective event-enrichment pilot\n\n'+f'{args.country}, {args.month}: {len(result)} source station-days, {len(rises)} rises, {len(controls)} matched rises, {result.station_id.nunique()} stations.\n\n'
    text+='```text\n'+pd.DataFrame(rows).to_string(index=False)+'\n```\n\nMatched equal-horizon changes (event minus control):\n\n```text\n'+pd.DataFrame(paired).to_string(index=False)+'\n```\n\n'
    text+='All cause attributions remain **unknown**. Pollutant co-rises and weather/spatial signatures describe associations, not source attribution. Actual weather is ERA5 retrospective reanalysis, not station-measured meteorology. Forecast trajectories remain separately named. Exact issue/onset/peak/end observations and original three-hour median baselines are distinct. No future measurements enter training.\n\nCleaned AQ has inherited QC provenance; raw Validity/units/instrument flags are not retained, so their correctness cannot be re-certified here. QC-removal counts come from the saved flag CSV, not the entire raw-QC history. Wind values remain in explicitly unknown cache units, and no physical low-wind classification is made. Neighbor evidence uses same-country stations only and may miss border stations. Missing neighbor/pollutant data stay missing.\n\nControls are retrospectively selected non-rises matched with replacement on station/month/baseline/issue ERA5 temperature and RH; incomplete covariates or no matching controls exclude pairs. These are descriptive pilot associations, not causal estimates; no uncertainty intervals or population generalization are claimed. End fields denote 24h target end; event_end fields denote the last observed hour in the threshold run containing the peak, with right-censor flags. Duration is the longest observed run above the existing onset threshold; missing hours break runs. Plots select events near each bin median rather than only extremes. This pilot covers only station-days present in the source events file.\n'
    (out/'report.md').write_text(text)
    print(text[:2000],flush=True)


if __name__=='__main__':main()
