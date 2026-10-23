import {indexForecast,forecastGrid} from './forecast-map.js';
import exported from '../runtime/model.json' with {type:'json'};
import catalog from '../runtime/catalog.json' with {type:'json'};
import {decodeModel,predict} from './tcn.js';
import {getPollutants} from './live.js';
import {getWeather,buildInputs,HOUR} from './inputs.js';
let model;
const inFlight=new Map();let queue=Promise.resolve();
export const trainedStations=catalog.stations;
export const publicStations=trainedStations.map(({static_context,station_idx,...s})=>s);
export const modelVersion=catalog.model_version;
export const publicStation=s=>publicStations.find(p=>p.station_id===s.station_id);
export function forecastReference(now,mode){
  if(mode==='rolling')return Math.floor(now/HOUR)*HOUR;
  if(mode==='preissue'){const d=new Date(now);d.setUTCHours(8,0,0,0);if(now<+d-3600000||now>=+d-5*60000)throw new Error('Pre-issue capture is allowed only from 07:00 to 07:55 UTC');return +d;}
  if(mode!=='daily')throw new Error('Mode must be rolling or daily');
  const d=new Date(now);d.setUTCHours(8,0,0,0);const ref=+d;
  if(now<ref||now-ref>45*60000)throw new Error('Daily run is allowed only from 08:00 to 08:45 UTC; no retrospective issue-time claim');
  return ref;
}
function keyFor(station,reference,mode){return `forecasts/${modelVersion}/${station.station_id}/${mode}/${new Date(reference).toISOString()}.json`;}
export async function readForecast(bucket,station,now=Date.now(),cohort=null){
  if(!bucket)return {status:'storage_unavailable',reason:'Durable forecast storage is not configured.',hours:[]};
  if(cohort){
    const grid=await forecastGrid(bucket,modelVersion,cohort,now);if(grid.status==='not_released')return {status:'not_released',reason:'Prepared forecast is held until 08:00 UTC.',hours:[]};
    const row=grid.rows.find(r=>r.station_id===station.station_id);if(!row)return {status:'not_issued',reason:'This station has no forecast in the selected issue cohort.',hours:[]};
    const run=await bucket.get(row.run_key);if(!run)return {status:'not_issued',hours:[]};const data=(await run.json()).forecast;return {...data,expired:Date.parse(data.target_end_utc||0)<now};
  }
  const [latest,pending]=await Promise.all([bucket.get(`latest/${station.station_id}.json`),bucket.get(`pending/${station.station_id}.json`)]);
  const choices=(await Promise.all([latest?.json(),pending?.json()])).filter(d=>d&&(!d.release_time_utc||Date.parse(d.release_time_utc)<=now));
  choices.sort((a,b)=>b.nominal_reference_time_utc.localeCompare(a.nominal_reference_time_utc)||b.generated_at_utc.localeCompare(a.generated_at_utc));
  if(!choices.length)return {status:pending?'not_released':'not_issued',reason:pending?'Prepared forecast is held until 08:00 UTC.':'No prospective forecast has been issued for this station yet.',hours:[]};
  const data=choices[0];return {...data,expired:Date.parse(data.target_end_utc||0)<now};
}
async function updateLatest(bucket,data){
  const key=`${data.release_time_utc?'pending':'latest'}/${data.station.station_id}.json`;
  for(let tries=0;tries<4;tries++){
    const old=await bucket.get(key);const previous=old?await old.json():null;
    if(previous&&Date.parse(previous.generated_at_utc)>=Date.parse(data.generated_at_utc))return;
    const result=await bucket.put(key,JSON.stringify(data),{onlyIf:old?{etagMatches:old.etag}:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'},customMetadata:{summary:JSON.stringify({station_id:data.station.station_id,status:data.status,generated_at_utc:data.generated_at_utc,latest_observation:data.latest_observation,aq_fetched_at_utc:data.sources.aq_fetched_at_utc})}});
    if(result)return;
  }
  throw new Error('Could not advance latest forecast pointer; immutable run remains archived');
}
export async function issueForecast(station,{bucket,now=Date.now(),mode='rolling',fetcher=fetch,clock=Date.now}={}){
  if(!bucket)throw new Error('Durable storage required before live inference');
  const reference=forecastReference(now,mode),key=keyFor(station,reference,mode);
  const existing=await bucket.get(key);if(existing){const data=(await existing.json()).forecast;await indexForecast(bucket,data);await updateLatest(bucket,data);return {...data,reused:true};}
  if(inFlight.has(key))return inFlight.get(key);
  const work=async()=>{
    // Recheck after queue: all requests reuse the first immutable station/reference run.
    const prior=await bucket.get(key);if(prior){const data=(await prior.json()).forecast;await indexForecast(bucket,data);await updateLatest(bucket,data);return {...data,reused:true};}
    const started=clock();
    if(started-reference>=HOUR)throw new Error('Reference expired while waiting; retry for the current hour');
    const aq=await getPollutants(station,{now,fetcher}),weather=await getWeather(station,{now:clock(),fetcher,bucket});
    model??=decodeModel(exported);
    const built=buildInputs(model,station,aq,weather,reference);
    const generated=clock();
    if(generated>=reference+HOUR)throw new Error('First target hour elapsed during collection; retry for a new reference');
    const base={schema_version:'1.0.0',kind:'prospective_experimental_tcn',operational:false,model_version:modelVersion,checkpoint_sha256:exported.checkpoint_sha256,
      station:publicStation(station),units:'µg/m³',mode:mode==='preissue'?'daily_08_preissue_experimental':mode==='daily'?'daily_08_experimental':'rolling_experimental',release_time_utc:mode==='preissue'?new Date(reference).toISOString():null,
      nominal_reference_time_utc:new Date(reference).toISOString(),generated_at_utc:new Date(generated).toISOString(),information_available_at_utc:new Date(generated).toISOString(),
      nominal_issue_delay_seconds:(generated-reference)/1000,timing_status:mode==='preissue'?'captured_before_reference':'collected_after_reference_not_an_exact_08_asof_forecast',
      weather_status:'source_shifted_not_independently_validated',readiness:built.readiness,probability_status:'not_fitted',
      sources:{air_quality:'EEA UTD/E2a provisional observed pollutants; Validity=1',weather:weather.source_kind,weather_url:weather.source_url,aq_fetched_at_utc:aq.fetched_at_utc,weather_fetched_at_utc:weather.fetched_at_utc},hours:[]};
    const snapshot={schema_version:'1.0.0',model_version:modelVersion,reference_time_utc:base.nominal_reference_time_utc,collected_at_utc:base.generated_at_utc,station_id:station.station_id,
      air_quality:aq,weather,normalized_input:built.input,raw_history:built.raw_history,raw_forecast_weather:built.raw_forecast_weather,readiness:built.readiness};
    let data;
    if(!built.readiness.ready)data={...base,status:'withheld',reason:built.readiness.reasons.join('; ')};
    else{
      const prediction=predict(model,built.input);
      const hours=prediction.map((value,i)=>({lead_hour:i+1,target_time_utc:new Date(reference+(i+1)*HOUR).toISOString(),predicted_pm25:value,negative_prediction:value<0,exceedance_probability:null}));
      data={...base,status:'issued',hours,target_start_utc:hours[0].target_time_utc,target_end_utc:hours[23].target_time_utc,negative_predictions:hours.filter(h=>h.negative_prediction).length};
    }
    const completed=clock();if(completed>=reference+HOUR)throw new Error('First target elapsed before generation completed');
    if(mode==='preissue'&&(completed>=reference||[aq.fetched_at_utc,weather.fetched_at_utc,weather.received_at_utc].filter(Boolean).some(t=>Date.parse(t)>reference)))throw new Error('Strict pre-issue cutoff missed; forecast not published');
    data.generated_at_utc=new Date(completed).toISOString();data.nominal_issue_delay_seconds=(completed-reference)/1000;
    const lastValid=built.raw_history.map(r=>r[0]).findLastIndex(v=>v!==null);
    data.latest_observation=lastValid<0?null:{pm25:built.raw_history[lastValid][0],end_utc:new Date(reference-(47-lastValid)*HOUR).toISOString()};
    data.input_snapshot_key=key;data.run_key=key;data.processing_seconds=(clock()-started)/1000;
    const output=await bucket.put(key,JSON.stringify({forecast:data,input_snapshot:snapshot}),{onlyIf:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'}});
    if(!output){const winner=await bucket.get(key);if(!winner)throw new Error('Run collision; retry');data=(await winner.json()).forecast;}
    await indexForecast(bucket,data);await updateLatest(bucket,data);return data;
  };
  const promise=queue.then(work);queue=promise.catch(()=>{});inFlight.set(key,promise);
  try{return await promise;}finally{inFlight.delete(key);}
}
