import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';
import {clusterStations,summarizeReadings,zoomToGroup} from '../../map-clusters.js';import {fitView,mercatorY} from '../../data.js';import {tileLayout} from '../../satellite.js';
const stations=JSON.parse(readFileSync(new URL('../runtime/catalog.json',import.meta.url))).stations;
const now=Date.parse('2026-10-22T16:00Z');
test('298-station overview merges clutter without losing or duplicating identities',()=>{
 const view=fitView(stations),groups=clusterStations(stations,view,1.3),ids=groups.flatMap(g=>g.members.map(s=>s.station_id));
 assert.equal(ids.length,298);assert.equal(new Set(ids).size,298);assert(groups.length<60);assert(groups.some(g=>g.members.length>5));
 assert.deepEqual(groups.map(g=>g.key),clusterStations([...stations].reverse(),view,1.3).map(g=>g.key));
 for(let a=0;a<groups.length;a++)for(let b=a+1;b<groups.length;b++)assert(Math.hypot(groups[a].x-groups[b].x,groups[a].y-groups[b].y)>=56*1.3-1e-8);
 const mobile=clusterStations(stations,view,2.1);assert(mobile.length<=groups.length);
 console.log(`Overview: ${groups.length} desktop groups, ${mobile.length} mobile groups for ${ids.length} stations`);
});
test('Zoom separates nearby stations; coincident stations stay accessible as a group',()=>{
 const sample=[{station_id:'a',longitude:14,latitude:50},{station_id:'b',longitude:14.1,latitude:50},{station_id:'c',longitude:14.1,latitude:50}];
 const view=fitView(sample),wide=clusterStations(sample,view);assert.equal(wide.length,1);
 const close=zoomToGroup(wide[0],view);assert(close.scale>view.scale);
 const groups=clusterStations(sample,close);assert.equal(groups.length,2);assert(groups.some(g=>g.members.length===2));
});
test('Group mean uses only recent reliable reports; zero is observed and missing is not zero',()=>{
 const group=stations.slice(0,6),readings=new Map();
 const reading=(value,end='2026-10-22T15:00Z',status='recent')=>({latest:{pm25:value,end_utc:end},freshness_limit_hours:6,status});
 readings.set(group[0].station_id,reading(0));readings.set(group[1].station_id,reading(20));readings.set(group[2].station_id,reading(500,'2026-10-22T07:00Z'));readings.set(group[3].station_id,reading(80,undefined,'error'));readings.set(group[4].station_id,reading(-3));
 const result=summarizeReadings(group,readings,now);assert.equal(result.mean,10);assert.equal(result.valid,2);assert.equal(result.total,6);assert.equal(result.min,0);assert.equal(result.max,20);assert.equal(result.band.key,'fair');
 const empty=summarizeReadings(group,new Map(),now);assert.equal(empty.mean,null);assert.equal(empty.band.key,'unknown');
});
test('Street tiles share satellite/station geometry and use the official visible-tile endpoint',()=>{
 const view={lon:14,y:mercatorY(50),scale:60},street=tileLayout(view,'street'),sat=tileLayout(view);
 assert.deepEqual(street.map(({url,...g})=>g),sat.map(({url,...g})=>g));assert(street.length<40);
 for(const t of street)assert.equal(t.url,`https://tile.openstreetmap.org/${t.z}/${t.col}/${t.row}.png`);
});
