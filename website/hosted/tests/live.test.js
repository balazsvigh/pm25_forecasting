import test from 'node:test';
import assert from 'node:assert/strict';
import {normalizeReadings,readingStatus,allowedURL,limitedBuffer,getLive} from '../worker/live.js';
const now=Date.parse('2026-10-22T12:30:00Z'),station={station_id:'DEBB044',country:'DE'};
const row={Samplingpoint:'DE/SPO.DE_DEBB044_PM2_dataGroup1',Pollutant:6001,Start:new Date('2026-10-22T11:00:00Z'),End:new Date('2026-10-22T12:00:00Z'),Value:0,Unit:'ug.m-3',AggType:'hour',Validity:1,Verification:3};
test('QC keeps observed zero; excludes invalid/negative/future/wrong station and units',()=> {
 const rows=[row,{...row,Validity:-1,Value:-999},{...row,Value:-1},{...row,End:new Date('2026-10-22T13:00:00Z'),Start:new Date('2026-10-22T12:00:00Z'),Value:4},{...row,Samplingpoint:'PL0008A'},{...row,Unit:'mg/m3'},{...row,Value:null}];
 const result=normalizeReadings(rows,station,now);assert.equal(result.latest.pm25,0);assert.equal(result.status,'recent');assert.equal(result.hours.length,48);assert.equal(result.hours.filter(h=>h.pm25!==null).length,1);assert.equal(result.rejected.quality,3);assert.equal(result.rejected.future,1);assert.equal(result.rejected.identity,1);assert.equal(result.rejected.unit,1);
});
test('Conflicting duplicate intervals stay missing; identical duplicates count once',()=> {
 assert.equal(normalizeReadings([row,row],station,now).hours.filter(h=>h.pm25!==null).length,1);
 const data=normalizeReadings([row,{...row,Value:12},row],station,now);assert.equal(data.latest,null);assert.equal(data.hours.at(-1).pm25,null);
});
test('Status is based on measurement end, not fetch time',()=> {
 assert.equal(readingStatus('2026-10-22T06:00:00Z',now),'stale');assert.equal(readingStatus(null,now),'unavailable');assert.equal(readingStatus('2026-10-22T12:00:00Z',now),'recent');
});
test('Only official allowlisted station sources may be fetched',()=> {
 assert(allowedURL('https://eeadmz1batchservice02.blob.core.windows.net/airquality-p/DE/SPO.DE_DEBB044_PM2_dataGroup1.parquet',station));
 for(const u of ['http://localhost/DEBB044.parquet','https://evil.example/airquality-p/DE/DEBB044.parquet','https://eeadmz1batchservice02.blob.core.windows.net/airquality-p/PL/DEBB044.parquet'])assert.equal(allowedURL(u,station),false);
});
test('Response byte limit rejects declared and streamed oversize bodies',async()=> {
 await assert.rejects(()=>limitedBuffer(new Response('abc',{headers:{'content-length':'100'}}),2),/size limit/);
 await assert.rejects(()=>limitedBuffer(new Response('abc'),2),/size limit/);
 assert.equal((await limitedBuffer(new Response('ab'),2)).byteLength,2);
});
test('Unavailable station is explicit and cached; errors do not invent readings',async()=> {
 let calls=0;const absent={station_id:'AT0ILL1',country:'AT'};
 const fetcher=async()=>{calls++;return new Response('ParquetFileUrl\n');};
 const result=await getLive(absent,{now,fetcher});assert.equal(result.status,'unavailable');assert.equal(result.latest,null);assert.equal(result.forecast,null);
 await getLive(absent,{now:now+1,fetcher});assert.equal(calls,1);
 const fail=await getLive({station_id:'CZ0ALEG',country:'CZ'},{now,fetcher:async()=>{throw new Error('offline');}});assert.equal(fail.status,'error');assert.equal(fail.latest,null);assert.equal(fail.fetched_at_utc,null);
});
