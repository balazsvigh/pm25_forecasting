import test from 'node:test';
import assert from 'node:assert/strict';
import {concentrationBand,readingBand} from '../../air-quality.js';
import {readFile} from 'node:fs/promises';
test('Hourly PM2.5 boundaries classify decimals without gaps; zero is observed',()=>{
 for(const [value,key] of [[0,'good'],[5,'good'],[5.01,'fair'],[15,'fair'],[15.01,'moderate'],[50,'moderate'],[50.01,'poor'],[90,'poor'],[90.01,'very-poor'],[140,'very-poor'],[140.01,'extremely-poor']])assert.equal(concentrationBand(value).key,key);
 for(const value of [null,undefined,NaN,Infinity,-1,'0'])assert.equal(concentrationBand(value),null);
});
test('Stale, missing, failed and future readings stay grey despite concentration',()=>{
 const now=Date.parse('2026-10-22T12:00:00Z');
 const data={status:'recent',freshness_limit_hours:6,latest:{end_utc:'2026-10-22T11:00:00Z',pm25:0}};
 assert.equal(readingBand(data,now).key,'good');
 for(const change of [{status:'error'},{latest:null},{latest:{...data.latest,end_utc:'2026-10-22T05:59:59Z'}},{latest:{...data.latest,end_utc:'2026-10-22T13:00:00Z'}},{latest:{...data.latest,pm25:null}}])assert.equal(readingBand({...data,...change},now).key,'unknown');
 assert.equal(readingBand(data,now+7*3600000).key,'unknown');
});
test('Every immutable pilot station has a reviewed city and readable site label',async()=>{
 const places=JSON.parse(await readFile(new URL('../../places.json',import.meta.url),'utf8')).stations;
 const catalog=JSON.parse(await readFile(new URL('../../../web_data/demo_20261016/stations.json',import.meta.url),'utf8')).stations;
 assert.equal(Object.keys(places).length,catalog.length);
 for(const s of catalog){assert(places[s.station_id].city);assert(places[s.station_id].site_name);assert(!places[s.station_id].city.includes(s.station_id));}
 assert.equal(places.CZ0ALEG.municipality,'Praha');assert.equal(places.PL0008A.city,'Katowice');assert.equal(places.RO0065A.city,'Bucharest');
});
