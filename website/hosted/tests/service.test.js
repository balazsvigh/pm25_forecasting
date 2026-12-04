import test from 'node:test';import assert from 'node:assert/strict';
import {recordJob,jobHealth} from '../worker/jobs.js';
import {refreshObservation,observationNetwork} from '../worker/observations.js';
import {indexForecast,forecastGrid,forecastCatalog,finishCohort} from '../worker/forecast-map.js';
import {storeEvaluation,aggregateScores,accuracyDashboard} from '../worker/accuracy.js';
import {scoreForecast} from '../worker/evaluate.js';
import {forecastReference,issueForecast,readForecast,trainedStations,modelVersion} from '../worker/forecasts.js';
import {validateGrid,forecastReadings,searchStations,restoreView} from '../../forecast-data.js';
import {summarizeReadings} from '../../map-clusters.js';
import {listMetadata} from '../worker/store.js';
function bucket(){const values=new Map(),meta=new Map();return {values,async get(k){const v=values.get(k);return v?{etag:v,json:async()=>JSON.parse(v)}:null;},async put(k,v,o={}){if(o.onlyIf?.etagDoesNotMatch==='*'&&values.has(k))return null;if(o.onlyIf?.etagMatches&&values.get(k)!==o.onlyIf.etagMatches)return null;values.set(k,v);meta.set(k,o.customMetadata||{});return {etag:v};},async list({prefix,limit=1000}){const keys=[...values.keys()].filter(k=>k.startsWith(prefix));return {objects:keys.slice(0,limit).map(key=>({key,customMetadata:meta.get(key)})),truncated:keys.length>limit};}};}
const ref=Date.parse('2026-10-22T15:00Z'),now=Date.parse('2026-10-23T10:00Z'),station=trainedStations.find(s=>s.station_id==='DEBB044');
test('Metadata pagination follows short pages, respects bounds and rejects repeated cursors',async()=>{
 const calls=[],b={async list(options){calls.push(options);const start=Number(options.cursor||0),end=Math.min(start+2,5,start+options.limit);return {objects:Array.from({length:end-start},(_,i)=>({key:String(start+i)})),truncated:end<5,cursor:String(end)};}};
 assert.equal((await listMetadata(b,'obs/')).objects.length,5);assert.equal(calls.length,3);assert.equal((await listMetadata(b,'obs/',{limit:3})).truncated,true);
 await assert.rejects(()=>listMetadata({async list(){return {objects:[],truncated:true,cursor:'same'};}},'obs/'),/did not advance/);
});
function forecast(id='DEBB044',values=Array(24).fill(10)){
 return {model_version:modelVersion,station:{station_id:id,country:'DE'},mode:'rolling_experimental',nominal_reference_time_utc:new Date(ref).toISOString(),generated_at_utc:new Date(ref+60000).toISOString(),status:'issued',run_key:'forecasts/'+modelVersion+'/'+id+'/rolling/'+new Date(ref).toISOString()+'.json',target_end_utc:new Date(ref+24*3600000).toISOString(),hours:values.map((v,i)=>({target_time_utc:new Date(ref+(i+1)*3600000).toISOString(),predicted_pm25:v}))};
}
test('Jobs retain heartbeat/coverage, detect stalled/overdue runs and preserve paused configuration',async()=>{
 const b=bucket(),job=await recordJob(b,'observations',{action:'start',counts:{total:298,attempted:0}},ref);
 assert.equal(jobHealth(job,'observations',ref+11*60000).state,'stalled');
 await recordJob(b,'observations',{action:'heartbeat',job_id:job.job_id,counts:{attempted:10,recent:9,error:1}},ref+60000);
 await assert.rejects(()=>recordJob(b,'observations',{action:'heartbeat',job_id:job.job_id,counts:{attempted:1}},ref+70000),/backwards/);
 const done=await recordJob(b,'observations',{action:'finish',job_id:job.job_id,counts:{attempted:298,recent:224,unavailable:70,error:4}},ref+120000);
 assert.equal(jobHealth(done,'observations',ref+2*3600000).state,'overdue');assert.equal(jobHealth(null,'forecasts',ref,{is_enabled:false}).state,'paused');
 assert.equal((await(await b.get('service/observations.json')).json()).counts.attempted,298);
});
test('Independent absent/error observation states persist without inventing measurements',async()=>{
 const b=bucket(),s={...station,station_id:'UNIT_OBS',country:'UNIT_OBS'};
 const absent=await refreshObservation(b,s,{now:ref,fetcher:async()=>new Response('ParquetFileUrl\n')});assert.equal(absent.status,'unavailable');assert.equal(absent.latest,null);
 const network=await observationNetwork(b,ref);assert.equal(network.stations[0].collection_kind,'independent_measurement_refresh');assert.equal(network.stations[0].status,'unavailable');
 const error=await refreshObservation(b,{...s,country:'UNIT_FAILURE'},{now:ref+11*60000,fetcher:async()=>{throw new Error('offline');}});assert.equal(error.status,'error');assert.equal(error.latest,null);
 assert.equal((await observationNetwork(b,ref)).stations[0].status,'error');
});
test('Forecast cohorts preserve exact targets/model/issue; withheld/negative values remain unavailable for map means',async()=>{
 const b=bucket(),f=forecast(),g=forecast('PL0008A',Array(24).fill(-2));await indexForecast(b,f);await indexForecast(b,g);
 const cohort='rolling_experimental~'+new Date(ref).toISOString();await finishCohort(b,modelVersion,cohort,2);
 const grid=validateGrid(await forecastGrid(b,modelVersion,cohort,now),modelVersion);assert.equal(grid.rows.length,2);assert.equal((await forecastCatalog(b,modelVersion,now)).cohorts[0].finalized,true);
 const mapped=forecastReadings(grid,24,trainedStations),summary=summarizeReadings(trainedStations.filter(s=>['DEBB044','PL0008A'].includes(s.station_id)),mapped.readings,now,'forecast');assert.equal(mapped.negative,1);assert.equal(summary.mean,10);assert.equal(summary.valid,1);
 const wrong=structuredClone(grid);wrong.rows[1].reference_time_utc=new Date(ref+3600000).toISOString();assert.throws(()=>validateGrid(wrong,modelVersion),/Mixed/);
 const late=structuredClone(grid);late.rows[0].generated_at_utc=late.targets[0];assert.throws(()=>validateGrid(late,modelVersion),/prospective/);
});
test('Pre-08 preparation enforces capture window and hides prepared data until release',async()=>{
 const before=Date.parse('2026-10-23T07:10Z'),issue=Date.parse('2026-10-23T08:00Z');assert.equal(forecastReference(before,'preissue'),issue);assert.throws(()=>forecastReference(issue,'preissue'),/only/);
 const b=bucket(),f={...forecast(),mode:'daily_08_preissue_experimental',nominal_reference_time_utc:new Date(issue).toISOString(),generated_at_utc:new Date(before).toISOString(),release_time_utc:new Date(issue).toISOString(),hours:forecast().hours.map((h,i)=>({...h,target_time_utc:new Date(issue+(i+1)*3600000).toISOString()}))};
 await indexForecast(b,f);const id=f.mode+'~'+f.nominal_reference_time_utc;assert.equal((await forecastCatalog(b,modelVersion,before)).cohorts.length,0);assert.equal((await forecastGrid(b,modelVersion,id,before)).status,'not_released');await b.put('pending/DEBB044.json',JSON.stringify(f));assert.equal((await readForecast(b,station,before)).status,'not_released');assert.equal((await readForecast(b,station,issue)).status,'issued');
});
test('Retry finalization updates coverage when an already indexed cohort grows',async()=>{
 const b=bucket(),f=forecast(),id=f.mode+'~'+f.nominal_reference_time_utc;
 await indexForecast(b,f);assert.equal((await finishCohort(b,modelVersion,id,1)).expected_stations,1);
 await indexForecast(b,forecast('PL0008A'));assert.equal((await finishCohort(b,modelVersion,id,1)).expected_stations,2);
 await assert.rejects(()=>finishCohort(b,modelVersion,id,3),/coverage/);
});
test('Accuracy deduplicates revised evaluations and pairs support, including zero while excluding future truth',async()=>{
 const b=bucket(),f=forecast(),run={forecast:f,input_snapshot:{raw_history:[[12,null,null,null],[null,null,null,null]]}},aq={hours:[{end_utc:f.hours[0].target_time_utc,values:[0,null,null,null]},{end_utc:f.hours[23].target_time_utc,values:[90,null,null,null]}]};
 const scored=scoreForecast(run,aq,now);assert.equal(scored.observed_target_hours,1);assert.equal(scored.pairs[23].observed_pm25,null);await storeEvaluation(b,run,scored);await storeEvaluation(b,run,scored);
 const complete=await accuracyDashboard(b,modelVersion,{now});assert.equal(complete.evaluated_runs,1);assert.equal(complete.protocols.rolling_experimental.model.n,0);
 const partial=await accuracyDashboard(b,modelVersion,{now,partial:true}),g=partial.protocols.rolling_experimental;assert.equal(g.model.n,1);assert.equal(g.persistence.n,1);assert.equal(g.model.mae,10);assert.equal(g.persistence.mae,12);assert.equal(g.horizons['1'].model.n,1);
});
test('Elevated detection/false alarms and negative predictions have explicit denominators',()=>{
 const pred=[-2,30,1,40],truth=[0,10,50,35],row={mode:'test',country:'DE',complete:true,eligible:4,baseline:20,pred,truth};
 const g=aggregateScores([row]).protocols.test;assert.equal(g.model.n,4);assert.equal(g.model.negative,1);assert.deepEqual(Object.fromEntries(['tp','fp','fn','tn'].map(k=>[k,g.model.events[25][k]])),{tp:1,fp:1,fn:1,tn:1});assert.equal(g.model.events[25].recall,.5);assert.equal(g.model.events[25].false_positive_rate,.5);
});
test('City search folds accents without altering display labels; shared view rejects invalid coordinates',()=>{
 assert.equal(searchStations([{city:'Łódź',name:'Test',station_id:'PL001'}],'lodz').length,1);assert.equal(restoreView(new URLSearchParams('lon=999&lat=50&z=8')),null);assert(restoreView(new URLSearchParams('lon=14&lat=50&z=8')).scale>12);
});
