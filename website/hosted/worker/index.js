import {saveWeather} from './inputs.js';
import {evaluateDaily} from './evaluate.js';
import assets from '../assets.json';
import {getLive,countryLinks,allowedURL,limitedBuffer} from './live.js';
import {trainedStations,publicStations,modelVersion,readForecast,issueForecast} from './forecasts.js';
const json=(body,status=200)=>Response.json(body,{status,headers:{'cache-control':'no-store','x-content-type-options':'nosniff'}});
export default {
  async fetch(request,env={}) {
    const url=new URL(request.url);
    try{
      if(url.pathname==='/api/stations')return json({stations:publicStations,model_version:modelVersion,configured_stations:trainedStations.length,coverage_note:'Trained station catalogue; current reporting and input readiness are checked separately.'});
      if(url.pathname==='/api/health')return json({status:env.BUCKET?'ready':'storage_missing',model_version:modelVersion,stations:trainedStations.length,inference:'frozen_cpu_tcn',forecast_status:'experimental_source_shifted',daily_issue_utc:'08:00',storage:!!env.BUCKET});
      if(url.pathname==='/api/network'){
        if(!env.BUCKET)return json({stations:[],status:'storage_unavailable'});
        const list=await env.BUCKET.list({prefix:'latest/',limit:1000,include:['customMetadata']});
        const stations=list.objects.map(o=>{try{return JSON.parse(o.customMetadata?.summary||'null');}catch{return null;}}).filter(Boolean);
        return json({checked_at_utc:new Date().toISOString(),stations,configured_stations:trainedStations.length,note:'Last collected observations; original measurement times retained. Not all catalogue stations have a run.'});
      }
      if(url.pathname==='/api/automation')return json({schema_version:'1.0.0',model_version:modelVersion,stations:trainedStations.length,
        title:'Daily experimental PM2.5 forecasts',window_utc:'08:00–08:45',instructions:[
          'Use the supported service bearer from Sites get_site for this exact owner-private Site. Never print or persist it; do not change audience.',
          'GET /api/stations, then GET /api/coverage?country=XX once per country. A file discovery is not proof of recent data.',
          'Fetch live weather from the updater execution environment (the hosted provider may return429). Use /api/runner.py, which batches coordinates and uploads fresh weather through POST /api/weather?station=ID before forecasting.',
          'POST /api/forecast?station=ID&mode=daily for each station with a discovered PM2.5 feed. Use at most 3 concurrent requests, 90-second timeouts and one retry after transient failures. Stop new issues after 08:45 UTC.',
          'Read back each result with GET /api/forecast?station=ID. Keep issued, reused, withheld and errors distinct. Never force missing inputs, backdate or replace the model.',
          'POST /api/evaluate?station=ID&days=2 for stations with feeds, at most 3 concurrent requests; no_run is expected until forecasts mature. Evaluation preserves input/run records and missing target hours.',
          'Report attempted/issued/withheld/error counts, country feed coverage and observation support. These are source-shifted experiments, not validated operational forecasts. No retraining, downloads of historical datasets, republishing or audience changes.'
        ]});
      const station=trainedStations.find(s=>s.station_id===url.searchParams.get('station'));
      if(['/api/live','/api/forecast','/api/evaluate','/api/archive','/api/run','/api/weather'].includes(url.pathname)){
        if(!station)return json({error:'Unknown trained station'},400);
        if(url.pathname==='/api/weather'){
          if(request.method!=='POST')return json({error:'Method not allowed'},405);
          const origin=request.headers.get('origin');if(origin&&origin!==url.origin)return json({error:'Origin not allowed'},403);
          if(Number(request.headers.get('content-length'))>150000)return json({error:'Weather payload too large'},413);
          const text=new TextDecoder().decode(await limitedBuffer({ok:true,headers:request.headers,body:request.body},150000));
          return json(await saveWeather(env.BUCKET,station,JSON.parse(text)));
        }
        if(url.pathname==='/api/archive'){
          if(!env.BUCKET)return json({error:'Storage unavailable'},503);
          const result=await env.BUCKET.list({prefix:`forecasts/${modelVersion}/${station.station_id}/`,limit:50,...(url.searchParams.get('cursor')?{cursor:url.searchParams.get('cursor')}: {})});
          return json({keys:result.objects.map(o=>o.key),cursor:result.truncated?result.cursor:null});
        }
        if(url.pathname==='/api/run'){
          const key=url.searchParams.get('key')||'';
          if(!key.startsWith(`forecasts/${modelVersion}/${station.station_id}/`))return json({error:'Invalid run key'},400);
          const result=await env.BUCKET?.get(key);return result?json(await result.json()):json({error:'Run not found'},404);
        }
        if(url.pathname==='/api/evaluate'){
          if(request.method!=='POST')return json({error:'Method not allowed'},405);
          const origin=request.headers.get('origin');if(origin&&origin!==url.origin)return json({error:'Origin not allowed'},403);
          return json(await evaluateDaily(env.BUCKET,station,{daysAgo:Number(url.searchParams.get('days')||2)}));
        }
        if(url.pathname==='/api/live'){
          if(request.method!=='GET')return json({error:'Method not allowed'},405);
          const {static_context,station_idx,...publicStation}=station;return json(await getLive(publicStation));
        }
        if(request.method==='GET')return json(await readForecast(env.BUCKET,station));
        if(request.method==='POST'){
          // Owner-private Sites dispatch authenticates visitors and service callers.
          // Browser writes must additionally be same-origin, preventing cross-site requests.
          const origin=request.headers.get('origin');if(origin&&origin!==url.origin)return json({error:'Origin not allowed'},403);
          return json(await issueForecast(station,{bucket:env.BUCKET,mode:url.searchParams.get('mode')||'rolling'}));
        }
        return json({error:'Method not allowed'},405);
      }
      if(url.pathname==='/api/coverage'){
        if(request.method!=='GET')return json({error:'Method not allowed'},405);
        const country=url.searchParams.get('country');if(!trainedStations.some(s=>s.country===country))return json({error:'Unknown country'},400);
        const links=await countryLinks(country,['PM2.5']);
        return json({country,checked_at_utc:new Date().toISOString(),stations:trainedStations.filter(s=>s.country===country).map(s=>({station_id:s.station_id,feed_discovered:links.some(u=>allowedURL(u,s))})),note:'A discovered file does not prove recent valid measurements or forecasting readiness.'});
      }
      if(request.method!=='GET'&&request.method!=='HEAD')return new Response('Method not allowed',{status:405});
      const asset=assets[url.pathname==='/'?'/index.html':url.pathname];
      if(!asset)return new Response('Not found',{status:404});
      return new Response(request.method==='HEAD'?null:asset.body,{headers:{'content-type':asset.type,'cache-control':'no-cache','x-content-type-options':'nosniff','referrer-policy':'strict-origin-when-cross-origin'}});
    }catch(error){return json({status:'error',error:String(error.message).slice(0,240),hours:[]},503);}
  }
};
