import {storeEvaluation} from './accuracy.js';
import {readForecast} from './forecasts.js';
import {getPollutants} from './live.js';
import {HOUR} from './inputs.js';
import {modelVersion} from './forecasts.js';
export function scoreForecast(run,aq,now){
  const data=run.forecast,byTime=new Map(aq.hours.map(h=>[Date.parse(h.end_utc),h.values[0]]));
  // Persistence uses the last originally observed, QC-kept history value.
  const history=run.input_snapshot.raw_history,baseline=history.map(h=>h[0]).findLast(v=>v!==null)??null;
  const pairs=data.hours.map(h=>({target_time_utc:h.target_time_utc,predicted_pm25:h.predicted_pm25,observed_pm25:Date.parse(h.target_time_utc)<=now?(byTime.get(Date.parse(h.target_time_utc))??null):null}));
  const observed=pairs.filter(h=>h.observed_pm25!==null);
  const metrics=values=>values.length?{n:values.length,mae:values.reduce((n,v)=>n+Math.abs(v),0)/values.length,rmse:Math.sqrt(values.reduce((n,v)=>n+v*v,0)/values.length),bias:values.reduce((n,v)=>n+v,0)/values.length}:null;
  return {schema_version:'1.0.0',kind:'prospective_experimental_evaluation',model_version:data.model_version,station_id:data.station.station_id,run_key:data.run_key,evaluated_at_utc:new Date(now).toISOString(),provisional_observations:true,observed_target_hours:observed.length,
    model:metrics(observed.map(h=>h.predicted_pm25-h.observed_pm25)),persistence:baseline===null?null:metrics(observed.map(h=>baseline-h.observed_pm25)),baseline_pm25:baseline,pairs};
}
export async function evaluateDaily(bucket,station,{now=Date.now(),fetcher=fetch,daysAgo=2,cohort=null,latest=false}={}){
  if(!bucket)throw new Error('Durable storage required');
  let key,run;
  if(cohort||latest){const forecast=await readForecast(bucket,station,now,cohort);if(!forecast.run_key)return {status:forecast.status,station_id:station.station_id};key=forecast.run_key;run=await(await bucket.get(key)).json();}
  else{
    if(![2,3,4].includes(daysAgo))throw new Error('Evaluation day must be 2, 3 or 4 days ago');
    const ref=new Date(now-daysAgo*24*HOUR);ref.setUTCHours(8,0,0,0);
    key=`forecasts/${modelVersion}/${station.station_id}/daily/${ref.toISOString()}.json`;
    let object=await bucket.get(key);if(!object){key=key.replace('/daily/','/preissue/');object=await bucket.get(key);}
    if(!object)return {status:'no_run',station_id:station.station_id,reference_time_utc:ref.toISOString()};run=await object.json();
  }
  if(run.forecast.status!=='issued')return {status:'withheld_run',station_id:station.station_id};
  const aq=await getPollutants(station,{now,fetcher});
  // Apply the same documented PM2.5/PM10 plausibility gate to observed targets.
  for(const h of aq.hours){const [pm,pm10]=h.values;if(pm!==null&&pm10!==null&&pm>=50&&pm>1.5*pm10&&pm>pm10+20)h.values[0]=null;}
  const evaluated=Date.now(),result=scoreForecast(run,aq,evaluated),ref=new Date(run.forecast.nominal_reference_time_utc),evaluationKey=`evaluations/${modelVersion}/${station.station_id}/${ref.toISOString()}/${new Date(now).toISOString()}.json`;
  result.observation_sources=aq.sources;result.observations_fetched_at_utc=aq.fetched_at_utc;
  await bucket.put(evaluationKey,JSON.stringify(result),{onlyIf:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'}});
  await storeEvaluation(bucket,run,result);return {...result,evaluation_key:evaluationKey};
}
