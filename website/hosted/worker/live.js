import {parquetReadObjects,parquetMetadata} from 'hyparquet';

export const EEA_API = 'https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls';
const BLOB_HOST = 'eeadmz1batchservice02.blob.core.windows.net';
const MAX_BYTES = 8 * 1024 * 1024;
const TTL = 10 * 60 * 1000;
const pending = new Map(), cache = new Map();
export const FRESH_HOURS = 6;
// Bound annual-file decode memory across concurrent request handlers in an isolate.
let sourceTail=Promise.resolve(),sourcePending=0;
async function sourceSlot(work){
  if(sourcePending>=6)throw new Error('Source queue busy; retry shortly');sourcePending++;
  const task=sourceTail.then(work);sourceTail=task.catch(()=>{});
  try{return await task;}finally{sourcePending--;}
}


export function readingStatus(latestEnd, now) {
  if (!latestEnd) return 'unavailable';
  return now - Date.parse(latestEnd) > FRESH_HOURS * 3600000 ? 'stale' : 'recent';
}
export function normalizeReadings(rows, station, now) {
  const unique = new Map();
  const rejected = {quality:0, future:0, identity:0, unit:0, duplicate_conflict:0};
  for (const row of rows) {
    if (!String(row.Samplingpoint).split(/[^A-Za-z0-9]+/).includes(station.station_id) || Number(row.Pollutant) !== 6001) { rejected.identity++; continue; }
    if (!['ug.m-3','µg/m³','ug/m3','μg/m3'].includes(String(row.Unit))) { rejected.unit++; continue; }
    const value = Number(row.Value);
    if (row.Value === null || row.Value === undefined || row.Value === '' || Number(row.Validity) !== 1 || !Number.isFinite(value) || value < 0 || row.AggType !== 'hour') { rejected.quality++; continue; }
    const start = +new Date(row.Start), end = +new Date(row.End);
    if (!Number.isFinite(start) || !Number.isFinite(end) || end-start !== 3600000 || end>now) { rejected.future++; continue; }
    if (end < now - 7*86400000) continue;
    const key = new Date(end).toISOString(), old = unique.get(key);
    const item = {start_utc:new Date(start).toISOString(),end_utc:key,pm25:value,verification:row.Verification??null};
    // Conflicting duplicates are unknown rather than averaged or selected by file order.
    if (old && old.pm25 !== value) { unique.set(key,{...item,pm25:null}); rejected.duplicate_conflict++; }
    else if (!old) unique.set(key,item);
  }
  const readings=[...unique.values()].sort((a,b)=>a.end_utc.localeCompare(b.end_utc));
  const latest=readings.filter(r=>r.pm25!==null).at(-1)??null;
  const displayStart=Math.floor(now/3600000)*3600000-47*3600000;
  const byEnd = new Map(readings.map(r=>[Date.parse(r.end_utc),r]));
  const hours=Array.from({length:48},(_,i)=> {
    const end=displayStart+i*3600000;
    return byEnd.get(end) || {start_utc:new Date(end-3600000).toISOString(),end_utc:new Date(end).toISOString(),pm25:null,verification:null};
  });
  return {latest,hours,rejected,status:readingStatus(latest?.end_utc,now)};
}
export function allowedURL(url, station) {
  try { const u=new URL(url); return u.protocol==='https:' && u.hostname===BLOB_HOST && u.pathname.startsWith(`/airquality-p/${station.country}/`) && u.pathname.includes(station.station_id) && u.pathname.endsWith('.parquet'); } catch { return false; }
}
export async function limitedBuffer(response, max=MAX_BYTES) {
  if (!response.ok) throw new Error(`EEA responded HTTP ${response.status}`);
  if (Number(response.headers.get('content-length'))>max) throw new Error('EEA station file exceeds pilot size limit');
  const reader=response.body.getReader(); const chunks=[]; let size=0;
  while (true) { const {done,value}=await reader.read(); if (done) break; size+=value.byteLength; if (size>max) { await reader.cancel(); throw new Error('EEA response exceeds pilot size limit'); } chunks.push(value); }
  const bytes=new Uint8Array(size); let offset=0; for (const chunk of chunks) { bytes.set(chunk,offset); offset+=chunk.byteLength; }
  return bytes.buffer;
}
async function collect(station, now, fetcher) {
  const links=(await countryLinks(station.country,['PM2.5'],now,fetcher)).filter(u=>allowedURL(u,station));
  if (links.length>4) throw new Error('Too many station feeds; manual review required');
  if (!links.length) return {latest:null,hours:[],rejected:{},status:'unavailable',sources:[],reason:'No current hourly PM2.5 feed returned by EEA for this station.'};
  const rows=[], sources=[];
  // Files are processed sequentially, columns restricted, response bytes capped.
  for (const url of links) {
    const res=await fetcher(url,{signal:AbortSignal.timeout(20000)});
    const file=await limitedBuffer(res);
    if (Number(parquetMetadata(file).num_rows)>50000) throw new Error('EEA station file exceeds pilot row limit');
    const part=await parquetReadObjects({file,columns:['Samplingpoint','Pollutant','Start','End','Value','Unit','AggType','Validity','Verification']});
    if (rows.length+part.length>50000) throw new Error('EEA station files exceed pilot row limit');
    for(const row of part)rows.push(row);
    sources.push({url,last_modified:res.headers.get('last-modified'),etag:res.headers.get('etag'),bytes:file.byteLength});
  }
  return {...normalizeReadings(rows,station,now),sources,reason:null};
}
export async function getLive(station, {now=Date.now(),fetcher=fetch}={}) {
  const id=station.station_id, old=cache.get(id);
  if (old && now-Date.parse(old.fetched_at_utc)<TTL) return {...old,status:readingStatus(old.latest?.end_utc,now)};
  if (pending.has(id)) return pending.get(id);
  const promise=(async()=> {
    const base={schema_version:'1.0.0',kind:'eea_provisional_station_observations',station,units:'µg/m³',source:'European Environment Agency · UTD/E2a',source_url:'https://www.eea.europa.eu/en/datahub/datahubitem-view/778ef9f5-6293-4846-badd-56a29c70880d',fetched_at_utc:new Date(now).toISOString(),freshness_limit_hours:FRESH_HOURS,forecast:null};
    try { const data={...base,...await sourceSlot(()=>collect(station,now,fetcher))}; cache.set(id,data); return data; }
    catch (error) { return {...base,latest:old?.latest??null,hours:old?.hours??[],sources:old?.sources??[],fetched_at_utc:old?.fetched_at_utc??null,attempted_at_utc:base.fetched_at_utc,status:'error',reason:'EEA data could not be refreshed. Any retained reading is from the last successful fetch.',error_detail:String(error.message).slice(0,180)}; }
    finally { pending.delete(id); }
  })();
  pending.set(id,promise); return promise;
}

// One URL discovery per country/species group, shared across stations and errors.
const lists=new Map(),listPending=new Map();
export async function countryLinks(country,pollutants,now=Date.now(),fetcher=fetch){
  const key=country+':'+pollutants.join(',');const old=lists.get(key);
  if(old&&now-old.at<TTL)return old.urls;
  if(listPending.has(key))return listPending.get(key);
  const promise=(async()=>{
    const response=await fetcher(EEA_API,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({countries:[country],cities:[],pollutants,dataset:1,aggregationType:'hour',source:'All',dateTimeStart:new Date(now-7*86400000).toISOString(),dateTimeEnd:new Date(now).toISOString()}),signal:AbortSignal.timeout(20000)});
    const text=new TextDecoder().decode(await limitedBuffer(response,2*1024*1024));
    const urls=[...new Set(text.split(/\r?\n/).map(s=>s.trim()).filter(s=>s.startsWith('https://')))];
    lists.set(key,{at:now,urls});return urls;
  })().finally(()=>listPending.delete(key));listPending.set(key,promise);return promise;
}
const codes=new Map([[6001,0],[5,1],[8,2],[7,3]]);
export function normalizePollutants(rows,station,now){
  const values=new Map(),rejected={quality:0,identity:0,duplicate_conflict:0};
  for(const row of rows){
    const c=codes.get(Number(row.Pollutant));
    const identity=String(row.Samplingpoint).split(/[^A-Za-z0-9]+/).includes(station.station_id);
    if(c===undefined||!identity){rejected.identity++;continue;}
    const end=+new Date(row.End),start=+new Date(row.Start),value=Number(row.Value);
    if(!['ug.m-3','µg/m³','ug/m3','μg/m3'].includes(String(row.Unit))||row.Value===null||row.Value===undefined||row.Value===''||Number(row.Validity)!==1||row.AggType!=='hour'||!Number.isFinite(value)||value<0||!Number.isFinite(end)||end-start!==3600000||end>now||end<now-7*86400000){rejected.quality++;continue;}
    const key=end+':'+c;
    if(values.has(key)&&values.get(key)!==value){values.set(key,null);rejected.duplicate_conflict++;}
    else if(!values.has(key))values.set(key,value);
  }
  const times=[...new Set([...values.keys()].map(k=>Number(k.split(':')[0])))].sort((a,b)=>a-b);
  return {hours:times.map(t=>({end_utc:new Date(t).toISOString(),values:[0,1,2,3].map(c=>values.get(t+':'+c)??null)})),rejected};
}
async function collectPollutants(station,{now=Date.now(),fetcher=fetch}={}){
  const links=(await countryLinks(station.country,['PM2.5','PM10','NO2','O3'],now,fetcher)).filter(u=>allowedURL(u,station));
  if(links.length>16)throw new Error('More than 16 pollutant files; review station feeds');
  const merged=[],sources=[];let rowCount=0;
  for(const url of links){
    const res=await fetcher(url,{signal:AbortSignal.timeout(20000)}),file=await limitedBuffer(res);
    const n=Number(parquetMetadata(file).num_rows);rowCount+=n;
    if(n>50000||rowCount>200000)throw new Error('Pollutant row limit exceeded');
    const rows=await parquetReadObjects({file,columns:['Samplingpoint','Pollutant','Start','End','Value','Unit','AggType','Validity','Verification']});
    // Reduce each full-year file before reading the next one.
    for(const row of rows){const end=+new Date(row.End);if(end>=now-7*86400000&&end<=now)merged.push(row);}
    sources.push({url,etag:res.headers.get('etag'),last_modified:res.headers.get('last-modified'),bytes:file.byteLength});
  }
  return {...normalizePollutants(merged,station,now),sources,fetched_at_utc:new Date(now).toISOString(),species:['pm2_5','pm10','no2','o3'],units:'µg/m³'};
}

export function getPollutants(station,options={}){return sourceSlot(()=>collectPollutants(station,options));}
