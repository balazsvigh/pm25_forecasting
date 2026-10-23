import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';
import {buildInputs,weatherRows,HOUR,WEATHER_VARS} from '../worker/inputs.js';
import {normalizePollutants,countryLinks} from '../worker/live.js';
import {forecastReference,issueForecast,readForecast} from '../worker/forecasts.js';
const model=JSON.parse(readFileSync(new URL('../runtime/model.json',import.meta.url)));
const station=JSON.parse(readFileSync(new URL('../runtime/catalog.json',import.meta.url))).stations.find(s=>s.station_id==='DEBB044');
const ref=Date.parse('2026-10-22T08:00Z');
function sources(){
 const hours=Array.from({length:48},(_,i)=>({end_utc:new Date(ref-(47-i)*HOUR).toISOString(),values:[10,20,null,0]}));
 const hourly={time:Array.from({length:72},(_,i)=>new Date(ref-(47-i)*HOUR).toISOString().slice(0,16))};
 WEATHER_VARS.forEach((k,i)=>hourly[k]=Array(72).fill([10,75,1010,0,36,90][i]));
 return {aq:{hours},weather:{payload:{utc_offset_seconds:0,hourly_units:{wind_speed_10m:'km/h'},hourly}}};
}
test('Input times, masks, training wind units, zero and static mapping stay aligned',()=>{
 const {aq,weather}=sources(),b=buildInputs(model,station,aq,weather,ref);
 assert.equal(b.readiness.ready,true);assert.equal(b.readiness.pm25_history_hours,48);assert.equal(b.raw_history.length,48);assert.equal(b.input.fc.length,24);
 assert.deepEqual(b.input.hist_mask[0].slice(0,4),[1,1,0,1]);assert.equal(b.raw_history[0][7],0);assert.equal(b.raw_history[0][8],-36);assert.equal(b.input.station_idx,station.station_idx);assert.equal(b.input.static_ctx.length,22);
 assert.equal(b.input.hist[0][2],0);assert.equal(b.input.hist_mask[0][2],0);
});
test('QC, delayed data, missing forecast weather and post-reference pollutants gate safely',()=>{
 const {aq,weather}=sources();aq.hours.at(-1).values=[100,10,1,1];
 aq.hours.push({end_utc:new Date(ref+HOUR).toISOString(),values:[900,0,0,0]});
 weather.payload.hourly.temperature_2m.at(-1);weather.payload.hourly.temperature_2m[71]=null;
 const b=buildInputs(model,station,aq,weather,ref);assert.equal(b.readiness.pm25_pm10_qc_removed,1);assert.equal(b.raw_history.at(-1)[0],null);assert.equal(b.input.hist_mask.at(-1)[0],0);assert.equal(b.readiness.forecast_weather_complete_hours,23);assert.equal(b.readiness.ready,false);
 for(let i=30;i<48;i++)aq.hours[i].values[0]=null;
 const late=buildInputs(model,station,aq,weather,ref);assert.equal(late.readiness.ready,false);assert(late.readiness.reasons.length>=3);
 assert.throws(()=>weatherRows({...weather.payload,utc_offset_seconds:3600}),/timezone/);
});
test('Legacy interpolation fills at most first two internal gaps, retaining original masks',()=>{
 const {aq,weather}=sources();aq.hours[0].values[0]=null;for(let i=10;i<14;i++)aq.hours[i].values[0]=null;
 const b=buildInputs(model,station,aq,weather,ref);assert.equal(b.input.hist[0][0],0);assert.equal(b.input.hist_mask[10][0],0);assert.notEqual(b.input.hist[10][0],0);assert.equal(b.input.hist[12][0],0);
});
test('Pollutant identity, quality, UTC intervals and duplicate conflicts remain missing',()=>{
 const row={Samplingpoint:'SPO.DE_DEBB044_5',Pollutant:5,Start:new Date(ref-HOUR),End:new Date(ref),Value:0,Validity:1,Unit:'ug.m-3',AggType:'hour'};
 assert.deepEqual(normalizePollutants([row],station,ref).hours[0].values,[null,0,null,null]);
 const q=normalizePollutants([row,{...row,Value:10},row,{...row,Samplingpoint:'DEBB044x'}],station,ref);assert.equal(q.hours[0].values[1],null);assert.equal(q.rejected.identity,1);
});
test('Daily reference cannot be backdated; rolling reference retains actual hour',()=>{
 assert.equal(forecastReference(ref+HOUR/2,'daily'),ref);assert.throws(()=>forecastReference(ref+HOUR,'daily'),/only/);assert.throws(()=>forecastReference(ref-1,'daily'),/only/);assert.equal(forecastReference(ref+5*HOUR+100,'rolling'),ref+5*HOUR);
});
test('Country URL discovery coalesces requests across stations',async()=>{
 let n=0;const fetcher=async()=>{n++;return new Response('ParquetFileUrl\nhttps://example.org/a\n');};
 await Promise.all([countryLinks('TEST',['PM10'],ref,fetcher),countryLinks('TEST',['PM10'],ref,fetcher)]);assert.equal(n,1);
});
test('Inference refuses non-durable storage; reading absent storage is explicit',async()=>{
 await assert.rejects(()=>issueForecast(station),/Durable storage/);assert.equal((await readForecast(null,station)).status,'storage_unavailable');
});
test('Withheld runs and input snapshots are atomic, idempotent and read back unchanged',async()=>{
 const memory=new Map();let calls=0;
 const bucket={async get(k){const v=memory.get(k);return v?{etag:v,json:async()=>JSON.parse(v)}:null;},async put(k,v,opt={}){if(opt.onlyIf?.etagDoesNotMatch==='*'&&memory.has(k))return null;if(opt.onlyIf?.etagMatches&&memory.get(k)!==opt.onlyIf.etagMatches)return null;memory.set(k,v);return {etag:v};}};
 const fetcher=async url=>{calls++;if(String(url).includes('/ParquetFile/'))return new Response('ParquetFileUrl\n');const {weather}=sources();return Response.json(weather.payload);};
 const now=Date.now(),s={...station,country:'UNIT_TEST'};
 const first=await issueForecast(s,{bucket,now,fetcher});assert.equal(first.status,'withheld');assert.equal(first.hours.length,0);
 const saved=JSON.parse(memory.get(first.run_key));assert(saved.input_snapshot.normalized_input);assert.equal(saved.forecast.status,'withheld');
 const second=await issueForecast(s,{bucket,now,fetcher});assert.equal(second.reused,true);assert.equal(calls,2);assert.deepEqual((await readForecast(bucket,s)).readiness,first.readiness);assert.equal(memory.size,4);
});
test('Prospective persistence and model use identical observed target support',async()=>{
 const {scoreForecast}=await import('../worker/evaluate.js');
 const run={forecast:{model_version:'test',station:{station_id:'test'},run_key:'test',hours:[{target_time_utc:new Date(ref+HOUR).toISOString(),predicted_pm25:8},{target_time_utc:new Date(ref+2*HOUR).toISOString(),predicted_pm25:99}]},input_snapshot:{raw_history:[[10,null,null,null],[null,null,null,null]]}};
 const aq={hours:[{end_utc:new Date(ref+HOUR).toISOString(),values:[0,null,null,null]}]};
 const score=scoreForecast(run,aq,ref+3*HOUR);assert.equal(score.observed_target_hours,1);assert.equal(score.model.mae,8);assert.equal(score.persistence.mae,10);assert.equal(score.model.n,score.persistence.n);assert.equal(score.pairs[1].observed_pm25,null);
});
test('Pre-issue processing that crosses 08 UTC writes no forecast or input archive',async()=>{
 const memory=new Map(),before=Date.parse('2026-10-24T07:54:00Z'),cutoff=Date.parse('2026-10-24T08:00:00Z');let tick=0;
 const bucket={async get(){return null;},async put(k,v){memory.set(k,v);return {etag:v};}};
 const fetcher=async url=>String(url).includes('/ParquetFile/')?new Response('ParquetFileUrl\n'):Response.json(sources().weather.payload);
 await assert.rejects(()=>issueForecast({...station,country:'UNIT_CUTOFF'},{bucket,now:before,mode:'preissue',fetcher,clock:()=>++tick<4?before:cutoff}),/cutoff missed/);
 assert.equal(memory.size,0);
});
test('Fresh private weather delivery validates location/time and cannot replace a newer cache',async()=>{
 const {saveWeather,getWeather}=await import('../worker/inputs.js'),{weather}=sources(),memory=new Map();
 const bucket={async get(k){const v=memory.get(k);return v?{etag:v,json:async()=>JSON.parse(v)}:null;},async put(k,v){memory.set(k,v);return {etag:v};}};
 const record={payload:{...weather.payload,latitude:station.latitude,longitude:station.longitude},fetched_at_utc:new Date(ref).toISOString()};
 assert.equal((await saveWeather(bucket,station,record,ref)).status,'stored');assert.equal((await saveWeather(bucket,station,record,ref)).status,'retained_newer');
 const cached=await getWeather(station,{bucket,now:ref+HOUR,fetcher:()=>{throw new Error('Should use saved delivery');}});assert.equal(cached.delivery.includes('authenticated'),true);
 await assert.rejects(()=>saveWeather(bucket,station,{...record,payload:{...record.payload,latitude:0}},ref),/coordinates/);
 await assert.rejects(()=>saveWeather(bucket,station,record,ref+HOUR),/freshly/);
});
