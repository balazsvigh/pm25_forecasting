import {getLive,readingStatus} from './live.js';
import {updateJSON,listMetadata} from './store.js';
export async function refreshObservation(bucket,station,{now=Date.now(),fetcher=fetch}={}){
  if(!bucket)throw new Error('Durable observation storage required');
  const {static_context,station_idx,...publicStation}=station;
  const reading=await getLive(publicStation,{now,fetcher});
  const checked=new Date(now).toISOString();
  return updateJSON(bucket,`observations/latest/${station.station_id}.json`,old=>{
    if(old&&Date.parse(old.checked_at_utc)>now)return null;
    const result={...reading,checked_at_utc:checked,collection_kind:'independent_measurement_refresh'};
    if(result.status==='error'&&old){result.latest=old.latest;result.hours=old.hours;result.sources=old.sources;result.fetched_at_utc=old.fetched_at_utc;}
    return result;
  },{metadata:data=>({summary:JSON.stringify({station_id:station.station_id,status:data.status,checked_at_utc:data.checked_at_utc,aq_fetched_at_utc:data.fetched_at_utc,latest_observation:data.latest,collection_kind:data.collection_kind,reason:data.reason})})});
}
export async function observationNetwork(bucket,now=Date.now()){
  const result=await listMetadata(bucket,'observations/latest/');
  const stations=result.objects.map(o=>{try{return JSON.parse(o.customMetadata?.summary||'null');}catch{return null;}}).filter(Boolean).map(s=>({...s,status:s.status==='error'?'error':readingStatus(s.latest_observation?.end_utc,now)}));
  return {stations,truncated:result.truncated};
}
