// Shared foreground feed for the map and selected station; coalesce duplicate requests.
const cache=new Map(),pending=new Map();
export function fetchReading(station,{force=false}={}){
  const id=station.station_id,old=cache.get(id);
  if(!force&&old&&Date.now()-old.received<60000)return Promise.resolve(old.data);
  if(pending.has(id))return pending.get(id);
  const task=(async()=>{
    let data;
    try{
      const response=await fetch(`./api/live?station=${encodeURIComponent(id)}`,{cache:'no-store',signal:AbortSignal.timeout(65000)});
      if(!response.ok)throw new Error('The live-data service is unavailable. Use the hosted website or local live server.');
      data=await response.json();
      if(data.kind!=='eea_provisional_station_observations'||data.station?.station_id!==id||data.units!=='µg/m³'||!Array.isArray(data.hours))throw new Error('Unexpected live-data response.');
      cache.set(id,{received:Date.now(),data});
    }catch(error){
      data={kind:'eea_provisional_station_observations',station,units:'µg/m³',status:'error',latest:null,hours:[],reason:error.message,fetched_at_utc:null};
      cache.delete(id);
    }
    document.dispatchEvent(new CustomEvent('pm25-reading',{detail:data}));
    return data;
  })().finally(()=>pending.delete(id));
  pending.set(id,task);return task;
}
export async function refreshAll(stations){
  let cursor=0;
  await Promise.all(Array.from({length:Math.min(3,stations.length)},async()=>{
    while(cursor<stations.length){const station=stations[cursor++];await fetchReading(station,{force:true});}
  }));
}
