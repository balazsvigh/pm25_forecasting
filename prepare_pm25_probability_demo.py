#!/usr/bin/env python3
"""Prepare exploratory calibration blocks and a small historical website fixture.
No probability fitting, TCN execution, training, downloads or test evaluation.
"""
import argparse,hashlib,json,re,subprocess
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import require,mapped_npz,manifest

DEMO_DATES=['2025-02-15','2025-08-15','2025-11-15']
BLOCKS={
 'calibration':('2025-01-01T08:00:00','2025-06-30T08:00:00'),
 'policy_selection':('2025-07-01T08:00:00','2025-09-30T08:00:00'),
 'development_evaluation':('2025-10-01T08:00:00','2025-12-18T08:00:00'),
}


def sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def utc(value):
    t=pd.Timestamp(value)
    return (t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')).isoformat(timespec='seconds').replace('+00:00','Z')


def partitions(times):
    t=pd.DatetimeIndex(times)
    if t.tz is not None:t=t.tz_convert('UTC').tz_localize(None)
    result=np.full(len(t),'',dtype=object);count=np.zeros(len(t),int)
    for name,(begin,end) in BLOCKS.items():
        selected=(t>=pd.Timestamp(begin))&(t<=pd.Timestamp(end));result[selected]=name;count+=selected
    require(np.all(count==1),'Every saved validation issue must belong to one calibration protocol block')
    return result


def choose_demo_rows(rows,stations,dates=DEMO_DATES):
    """Choose lexicographically first station per country with all fixed dates.
    Only row presence, identity and finite coordinates affect selection.
    """
    choices=[];omitted=[];r=rows.copy();r['date']=pd.to_datetime(r.issue_time_utc,utc=True).dt.strftime('%Y-%m-%d')
    require(not r.duplicated(['station_id','date']).any(),'Duplicate station/issue-date keys')
    for country,g in stations.groupby('country',sort=True):
        eligible=[]
        for station in g.sort_values('station_id').itertuples():
            if not np.isfinite(station.lat) or not np.isfinite(station.lon) or not -90<=station.lat<=90 or not -180<=station.lon<=180:continue
            available=set(r.loc[r.station_id==station.station_id,'date'])
            if set(dates)<=available:eligible.append(station.station_id)
        if not eligible:omitted.append(dict(country=country,reason='No station with finite coordinates and every fixed demo date'));continue
        sid=eligible[0]
        for date in dates:choices.append(int(r[(r.station_id==sid)&(r.date==date)].iloc[0].prediction_row))
    require(len(choices)>0,'No eligible demo cases')
    return choices,omitted


def forecast_document(station,issue,pred,y,mask,partition,model_version):
    issue=pd.Timestamp(issue);sid=str(station['station_id'])
    require(re.fullmatch(r'[A-Za-z0-9_-]+',sid) is not None,'Unsafe station identifier')
    require(issue.hour==8 and issue.minute==issue.second==issue.microsecond==0,'Issue must be08UTC')
    require(len(pred)==len(y)==len(mask)==24 and np.isfinite(pred).all(),'Expected24 finite forecast values')
    valid=(np.asarray(mask)>.5)&np.isfinite(y);hours=[]
    for h in range(24):
        hours.append(dict(lead_hour=h+1,target_time_utc=utc(issue+pd.Timedelta(hours=h+1)),predicted_pm25=float(pred[h]),negative_prediction=bool(pred[h]<0),
            observed_pm25=float(y[h]) if valid[h] else None,observation_status='observed' if valid[h] else 'missing',exceedance_probability=None))
    result=dict(schema_version='1.0.0',forecast_id=sid+'_'+issue.strftime('%Y-%m-%d'),mode='historical_research_demo',operational=False,
        station=dict(station_id=sid,name=str(station['name']),country=str(station['country']),latitude=float(station['lat']),longitude=float(station['lon'])),
        issue_time_utc=utc(issue),target_start_utc=hours[0]['target_time_utc'],target_end_utc=hours[-1]['target_time_utc'],units='µg/m³',model_version=model_version,
        data_partition=partition,probability_status='not_fitted',exceedance_threshold_pm25=25,observations_role='retrospective_evaluation_only',hours=hours)
    validate_forecast(result);return result


def validate_forecast(document):
    require(document['schema_version']=='1.0.0' and document['mode']=='historical_research_demo' and document['operational'] is False,'Not a historical demo')
    issue=pd.Timestamp(document['issue_time_utc']);require(issue.utcoffset().total_seconds()==0 and issue.hour==8 and issue.minute==issue.second==issue.microsecond==0,'Issue time not08UTC')
    require(len(document['hours'])==24 and document['probability_status']=='not_fitted','Invalid horizon/probability status')
    for h,row in enumerate(document['hours'],1):
        require(row['lead_hour']==h and pd.Timestamp(row['target_time_utc'])==issue+pd.Timedelta(hours=h),'Target hour misaligned')
        require(np.isfinite(row['predicted_pm25']) and row['negative_prediction']==(row['predicted_pm25']<0),'Invalid forecast value/QC')
        require(row['exceedance_probability'] is None,'Probabilities must be unavailable until fitted and evaluated')
        observed=row['observed_pm25'];require((row['observation_status']=='missing' and observed is None) or (row['observation_status']=='observed' and observed is not None and np.isfinite(observed)),'Invalid observation mask/null semantics')
    require(document['target_start_utc']==document['hours'][0]['target_time_utc'] and document['target_end_utc']==document['hours'][-1]['target_time_utc'],'Horizon boundary mismatch')
    json.dumps(document,allow_nan=False)


def write_json(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--demo-dir',type=Path,required=True);args=p.parse_args()
    require(not args.out_dir.exists() and not args.demo_dir.exists(),'Choose new preparation and demo output paths')
    out=args.out_dir;demo=args.demo_dir;out.mkdir(parents=True);demo.mkdir(parents=True);(demo/'forecasts').mkdir()
    run=Path('results/objective_experiment_runs_20261010/baseline');proc=Path('datasets_2022_2026/europe_previous_runs_context/processed')
    protocol=dict(status='prepared_not_fitted',truth_threshold_pm25=25,blocks={k:dict(issue_start_utc=utc(v[0]),issue_end_utc=utc(v[1])) for k,v in BLOCKS.items()},
      checkpoint='Existing unweighted staticTCN, chosen by global MAE over all2025 validation; fixed, not refitted.',
      selection_reuse='All three proposed blocks already influenced TCN checkpoint selection and prior diagnostics. Temporal calibration separation prevents direct calibrator label reuse but does NOT create an untouched base-model evaluation. Results must be exploratory.',
      candidate=dict(method='One score-only logistic sigmoid',features=['predicted_pm25 /25'],intercept=True,regularization='L2',C=1,solver='lbfgs',max_iter=1000,class_weight=None,oversampling=False,fit_block='calibration',coefficient_constraint='Require positive fitted score coefficient; otherwise candidate fails'),
      ranking_limit='Positive score-only sigmoid preserves raw-score ordering and cannot improve ROC/AP. Purpose is probability reliability and a separate warning operating point, not new predictive information.',
      reference='Constant valid-hour prevalence fitted in calibration block, frozen thereafter. Do not use evaluation prevalence as a reference prediction.',
      policy=dict(block='policy_selection',false_alarm_ceiling=.01,selection='Maximum recall among deterministic probability>=cutoff points with FPR<=1%; keep ties together. Freeze cutoff before development_evaluation. If no nonzero alert point meets budget, use no-alert policy and report recall0.',rationale='Illustrative engineering budget, not a legal/health standard or optimized value.'),
      evaluation=dict(block='development_evaluation',metrics=['Brier score','Brier skill versus frozen calibration-prevalence forecast','clipped log loss eps1e-6','reliability bins fixed[0,.1,...,1]','ROC AUC and noninterpolatedAP','frozen-policy precision/recall/FAR','season/lead/support breakdown'],
        screen='Finite probabilities within[0,1]; pooled Brier skill>0; frozen-policy empirical FAR<=1%. Report recall, calibration bins and subgroup failures without choosing new thresholds. Minimum100 positive hours,5 positive-support stations and5 positive-support3-dayUTC blocks; otherwise inconclusive.',
        uncertainty='Paired station/3-day UTC-block bootstrap on frozen predictions; conditional on fitted calibrator/checkpoint, not refit or seed uncertainty.'),
      seasonal_limit='Evaluation October–December18 lacks spring/summer; July–September is policy-selection data, not independent summer evaluation. No annual or operational validity claim.',
      next_clean_confirmation='Requires future observations/forecasts genuinely excluded from checkpoint/calibrator/policy choice or a separately trained base-model protocol. Previously inspected2026 test is not pristine and will not be read here.',
      website='Historical research display only. Probability remains null/not_fitted until a separately authorized fit and evaluated versioned export. Do not show point scores as event probabilities or missing observations as zero.',
      operation_limit='Historical ERA5 and EEA/weather reporting/release availability unverified; probability calibration does not resolve operational input leakage/availability.',
      no_fitting_training_downloads_test_evaluation=True,demo_dates=DEMO_DATES,demo_selection='First station ID per country covering all fixed dates with finite coordinates; no selection on errors, labels, forecasts or event severity.')
    write_json(out/'calibration_protocol.json',protocol)
    summary=json.loads((run/'summary.json').read_text());require(summary['test_evaluated'] is False and summary['test'] is None and summary['config']['elevated_weight']==1,'Wrong source model')
    with np.load(run/'validation_predictions.npz',allow_pickle=False) as z:data={k:z[k] for k in ['y_val','y_val_mask','pred_tcn','t0_val','station_idx_val']}
    y=data['y_val'];mask=data['y_val_mask'];pred=data['pred_tcn'];times=data['t0_val'];station_indices=data['station_idx_val'];require(y.shape==mask.shape==pred.shape and y.shape[1]==24 and np.isfinite(pred).all(),'Malformed saved predictions')
    stage=partitions(times);index=pd.read_csv(proc/'sample_index.csv',usecols=['station_id','decision_time_utc']);all_times=pd.to_datetime(index.decision_time_utc,utc=True).dt.tz_localize(None).to_numpy();split=json.loads((run/'split.json').read_text())
    source_rows=np.flatnonzero((all_times>=np.datetime64(split['val_start']))&(all_times<=np.datetime64(split['val_end'])))
    require(len(source_rows)==len(y)==split['val_samples'] and np.array_equal(times,all_times[source_rows]),'Validation cohort mismatch')
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask','t0','station_idx'],Path('/tmp')) as d:
        for k,v in [('y',y),('y_mask',mask),('t0',times),('station_idx',station_indices)]:require(np.array_equal(d[k][source_rows],v,equal_nan=True),'Source alignment mismatch: '+k)
    stations=pd.read_csv(proc/'stations.csv');require(not stations.station_id.duplicated().any() and not stations.station_idx_global.duplicated().any(),'Nonunique station mapping')
    by_id=stations.set_index('station_id');sids=index.station_id.iloc[source_rows].to_numpy();expected=by_id.station_idx_global.reindex(sids).to_numpy();require(np.array_equal(expected,station_indices),'CSV/global station mismatch')
    assignment=pd.DataFrame(dict(prediction_row=np.arange(len(y)),dataset_row=source_rows,station_id=sids,issue_time_utc=[utc(t) for t in times],partition=stage));assignment.to_csv(out/'row_partitions.csv',index=False)
    coverage=[]
    for name in BLOCKS:
        select=stage==name;yy=y[select];valid=(mask[select]>.5)&np.isfinite(yy);high=valid&(yy>=25);ids=sids[select];dates=pd.DatetimeIndex(times[select]);blocks=((dates-pd.Timestamp('2025-01-01')).total_seconds()//(86400*3)).to_numpy()
        coverage.append(dict(partition=name,station_days=int(select.sum()),valid_target_hours=int(valid.sum()),high25_hours=int(high.sum()),positive_stations=int(len(np.unique(ids[high.any(1)]))),positive_3day_blocks=int(len(np.unique(blocks[high.any(1)])))))
    pd.DataFrame(coverage).to_csv(out/'partition_coverage.csv',index=False)
    chosen,omitted=choose_demo_rows(assignment,stations);checkpoint_hash=sha256(run/'best_model.pt');model_version=f'tcn-static-unweighted-dev-20261010-epoch{summary["best_epoch"]}-{checkpoint_hash[:12]}'
    documents=[];selected_stations={}
    for row in chosen:
        station=by_id.loc[sids[row]];name=station.station_name if pd.notna(station.station_name) else sids[row]
        doc=forecast_document(dict(station_id=sids[row],name=name,country=station.country,lat=station.lat,lon=station.lon),times[row],pred[row],y[row],mask[row],stage[row],model_version)
        path='forecasts/'+doc['forecast_id']+'.json';write_json(demo/path,doc);selected_stations[sids[row]]=doc['station']
        documents.append(dict(forecast_id=doc['forecast_id'],station_id=sids[row],issue_time_utc=doc['issue_time_utc'],data_partition=stage[row],url=path,observed_target_hours=sum(h['observation_status']=='observed' for h in doc['hours']),sha256=sha256(demo/path)))
    write_json(demo/'stations.json',dict(schema_version='1.0.0',stations=list(selected_stations.values())))
    public=dict(schema_version='1.0.0',mode='historical_research_demo',operational=False,generated_at_utc=utc(datetime.now(timezone.utc)),model_version=model_version,model_label='Unweighted static TCN; research validation checkpoint',
        issue_hour_utc=8,horizon_hours=24,units='µg/m³',exceedance_threshold_pm25=25,probability_status='not_fitted',stations_url='stations.json',forecasts=documents,
        notice='Historical research forecasts with subsequently observed measurements. Not live forecasts; exceedance probabilities are unavailable.',
        limitations=['Checkpoint selected using these validation periods; this demo is not independent test performance.','Retrospective weather and real-time observation/forecast delivery availability remain unresolved.','Missing observed targets are null; predicted values are preserved, including flagged negative forecasts.'],selection_dates=DEMO_DATES)
    write_json(demo/'manifest.json',public)
    # Public fixtures omit filesystem/user paths and never contain fitted probabilities.
    sources=[run/'summary.json',run/'split.json',run/'best_model.pt',run/'validation_predictions.npz',proc/'samples_all_stations.npz',proc/'sample_index.csv',proc/'stations.csv',Path(__file__),Path('schemas/historical_forecast.schema.json'),Path('schemas/historical_manifest.schema.json')]
    write_json(out/'provenance.json',dict(sources=[{**manifest(p),'sha256':sha256(p)} for p in sources],model_version=model_version,exported_forecasts=len(documents),exported_stations=len(selected_stations),omitted_countries=omitted,optimizer_steps=0,probability_fits=0,test_predictions_read=False))
    report='# Prepared calibration and historical website data\n\n'+pd.DataFrame(coverage).to_string(index=False)+'\n\nPrepared only: no probability fit, training or test evaluation. Three blocks separate calibrator fitting, policy choice and development reporting, but all influenced original TCN checkpoint selection. October–December evaluation cannot establish summer calibration.\n\n'+f'Demo: {len(documents)} forecasts at {len(selected_stations)} stations,24 targets each. Probabilities null/not_fitted; observations hindsight only. Public manifest has no local filesystem paths.\n'
    (out/'report.md').write_text(report);print(json.dumps(dict(prepared=str(out),demo=str(demo),coverage=coverage,forecasts=len(documents),stations=len(selected_stations),probability_fits=0),indent=2))

if __name__=='__main__':main()
