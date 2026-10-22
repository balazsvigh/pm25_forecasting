// Explicit, bounded development probe. No network requests on import.
import {writeFile,mkdir} from 'node:fs/promises';
import {issueForecast,trainedStations} from '../worker/forecasts.js';
import {countryLinks,allowedURL} from '../worker/live.js';
const store=new Map();
const bucket={async get(k){const value=store.get(k);return value?{etag:value,async json(){return JSON.parse(value);}}:null;},async put(k,v,options={}){if(options.onlyIf?.etagDoesNotMatch==='*'&&store.has(k))return null;if(options.onlyIf?.etagMatches&&store.get(k)!==options.onlyIf.etagMatches)return null;store.set(k,v);return {etag:v};}};
const evidence={checked_at_utc:new Date().toISOString(),coverage:[],forecasts:[]};
for(const country of [...new Set(trainedStations.map(s=>s.country))]){
 try{const links=await countryLinks(country,['PM2.5']);const stations=trainedStations.filter(s=>s.country===country);const feeds=stations.filter(s=>links.some(u=>allowedURL(u,s)));const r={country,configured:stations.length,feed_discovered:feeds.length};evidence.coverage.push(r);console.log(JSON.stringify(r));}catch(e){evidence.coverage.push({country,error:e.message});console.log(country,e.message);}
}
for(const sid of process.argv.slice(2)){
 const station=trainedStations.find(s=>s.station_id===sid);if(!station)throw new Error('Unknown station');
 try{const r=await issueForecast(station,{bucket});evidence.forecasts.push(r);console.log(JSON.stringify(r));}catch(e){console.log(sid,e.message);evidence.forecasts.push({station_id:sid,status:'error',error:e.message});}
}
await mkdir(new URL('../runtime/',import.meta.url),{recursive:true});
await writeFile(new URL('../runtime/probe.json',import.meta.url),JSON.stringify(evidence,null,2));
await writeFile(new URL('../runtime/probe-archive.json',import.meta.url),JSON.stringify(Object.fromEntries(store)));
