import {refreshObservation,observationNetwork} from './observations.js';
import {canWrite} from './access.js';
import {recordJob,serviceStatus} from './jobs.js';
import {readJSON,updateJSON} from './store.js';
import {forecastCatalog,forecastGrid,indexForecast,finishCohort} from './forecast-map.js';
import {accuracyDashboard} from './accuracy.js';
import scheduleSettings from './schedule-settings.json' with {type:'json'};
import {saveWeather} from './inputs.js';
import {evaluateDaily} from './evaluate.js';
import assets from '../assets.json';
import {getLive,countryLinks,allowedURL,limitedBuffer} from './live.js';
import {trainedStations,publicStations,modelVersion,readForecast,issueForecast} from './forecasts.js';
async function bodyJSON(request){if(request.method!=='POST')throw new Error('POST required');const origin=request.headers.get('origin');if(origin&&origin!==new URL(request.url).origin)throw new Error('Origin not allowed');return JSON.parse(new TextDecoder().decode(await limitedBuffer({ok:true,headers:request.headers,body:request.body},150000)));}
const json=(body,status=200)=>Response.json(body,{status,headers:{'cache-control':'no-store','x-content-type-options':'nosniff'}});
export default {
  async fetch(request,env={}) {
    const url=new URL(request.url);
    try{
      if(url.pathname==='/api/session')return json({can_write:canWrite(request,env)});
      if(url.pathname.startsWith('/api/')&&!['GET','HEAD'].includes(request.method)&&!canWrite(request,env))return json({error:'Only the owner or an authorized updater can modify this public demonstration.'},403);
      if(url.pathname==='/api/stations')return json({stations:publicStations,model_version:modelVersion,configured_stations:trainedStations.length,coverage_note:'Trained station catalogue; current reporting and input readiness are checked separately.'});
      if(url.pathname==='/api/health')return json({status:env.BUCKET?'ready':'storage_missing',model_version:modelVersion,stations:trainedStations.length,inference:'frozen_cpu_tcn',forecast_status:'experimental_source_shifted',daily_issue_utc:'08:00',storage:!!env.BUCKET});
      if(url.pathname==='/api/network'){
        if(!env.BUCKET)return json({stations:[],status:'storage_unavailable'});
        const current=await observationNetwork(env.BUCKET),fallback=await env.BUCKET.list({prefix:'latest/',limit:1000,include:['customMetadata']}),known=new Set(current.stations.map(s=>s.station_id));
        const legacy=fallback.objects.map(o=>{try{return JSON.parse(o.customMetadata?.summary||'null');}catch{return null;}}).filter(s=>s&&!known.has(s.station_id));
        return json({checked_at_utc:new Date().toISOString(),stations:[...current.stations,...legacy],configured_stations:trainedStations.length,truncated:current.truncated,note:'Independent measurement storage; original source and measurement timestamps retained. Forecast snapshots are only a migration fallback.'});
      }
      if(url.pathname==='/api/service-status')return json(await serviceStatus(env.BUCKET,await readJSON(env.BUCKET,'service/schedules.json')||scheduleSettings));
      if(url.pathname==='/api/jobs')return json(await recordJob(env.BUCKET,url.searchParams.get('kind'),await bodyJSON(request)));
      if(url.pathname==='/api/schedule-status'){
        const body=await bodyJSON(request);const safe={verified_at_utc:new Date().toISOString()};
        for(const kind of ['observations','forecasts','preissue']){const value=body[kind];if(value!==null&&value!==undefined&&(typeof value.id!=='string'||typeof value.is_enabled!=='boolean'||value.timezone!=='Etc/UTC'))throw new Error('Invalid schedule state');safe[kind]=value?{id:value.id,is_enabled:value.is_enabled,timezone:value.timezone,schedule:String(value.schedule).slice(0,250)}:null;}
        return json(await updateJSON(env.BUCKET,'service/schedules.json',()=>safe));
      }
      if(url.pathname==='/api/forecast-catalog')return json(await forecastCatalog(env.BUCKET,modelVersion));
      if(url.pathname==='/api/forecast-map'){
        if(request.method==='GET')return json(await forecastGrid(env.BUCKET,modelVersion,url.searchParams.get('cohort')));
        const body=await bodyJSON(request);
        if(body.cohort)return json(await finishCohort(env.BUCKET,modelVersion,body.cohort,body.expected_stations));
        const station=trainedStations.find(s=>s.station_id===body.station_id);if(!station)throw new Error('Unknown station');
        const data=await readForecast(env.BUCKET,station);if(!data.run_key)return json({status:data.status,station_id:station.station_id});
        return json(await indexForecast(env.BUCKET,data));
      }
      if(url.pathname==='/api/accuracy')return json(await accuracyDashboard(env.BUCKET,modelVersion,{partial:url.searchParams.get('partial')==='1'}));
      if(url.pathname==='/api/automation')return json({schema_version:'1.0.0',model_version:modelVersion,stations:trainedStations.length,
        title:'Deterministic PM2.5 updates',agent_required:false,runner:'/api/scheduled-runner.py',capture_window_utc:'07:00–07:55',release_time_utc:'08:00',instructions:[
          'Public reads require no sign-in. Writes require the Sites-authenticated owner or the separately configured X-PM25-Update-Key; a service bearer alone does not grant writes. Never print or persist credentials.',
          'The legacy agent schedules are paused and not needed. An external ordinary timer runs scheduled_update.py: measurements hourly, preissue at07:15UTC. PM25_UPDATE_KEY is the only required runner secret; no Site service token or agent is needed. It records durable observations and job heartbeats for all298 configured stations, including explicit absent feeds.',
          'The original daily forecast task is paused; preserve that state unless explicitly resumed by its owner. Pre-issue mode is available07:00–07:55UTC, freezes actual captured inputs and holds forecasts until08UTC; no guarantee of scheduler timeliness.',
          'GET /api/stations, then GET /api/coverage?country=XX once per country. A file discovery is not proof of recent data.',
          'Fetch live weather from the updater execution environment (the hosted provider may return429). Use /api/runner.py, which batches coordinates and uploads fresh weather through POST /api/weather?station=ID before forecasting.',
          'Prepare with mode=preissue only07:00–07:55UTC. All source receipts and processing must finish before08UTC. Outputs are held until08UTC. Fail a late job; never backdate it. Maximum3 concurrent requests,90-second request timeouts and one transient retry.',
          'Read back each result with GET /api/forecast?station=ID. Keep issued, reused, withheld and errors distinct. Never force missing inputs, backdate or replace the model.',
          'POST /api/evaluate?station=ID&days=2 for stations with feeds, at most 3 concurrent requests; no_run is expected until forecasts mature. Evaluation preserves input/run records and missing target hours.',
          'Report attempted/issued/withheld/error counts, country feed coverage and observation support. These are source-shifted experiments, not validated operational forecasts. No retraining, downloads of historical datasets, republishing or audience changes.'
        ]});
      const station=trainedStations.find(s=>s.station_id===url.searchParams.get('station'));
      if(['/api/live','/api/forecast','/api/evaluate','/api/archive','/api/run','/api/weather','/api/observations'].includes(url.pathname)){
        if(!station)return json({error:'Unknown trained station'},400);
        if(url.pathname==='/api/observations'){if(request.method==='GET')return json(await readJSON(env.BUCKET,`observations/latest/${station.station_id}.json`)||{status:'not_collected'});await bodyJSON(request);return json(await refreshObservation(env.BUCKET,station));}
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
          return json(await evaluateDaily(env.BUCKET,station,{daysAgo:Number(url.searchParams.get('days')||2),cohort:url.searchParams.get('cohort'),latest:url.searchParams.get('latest')==='1'}));
        }
        if(url.pathname==='/api/live'){
          if(request.method!=='GET')return json({error:'Method not allowed'},405);
          const stored=await readJSON(env.BUCKET,`observations/latest/${station.station_id}.json`);if(stored&&Date.now()-Date.parse(stored.checked_at_utc)<10*60000)return json(stored);return json(await refreshObservation(env.BUCKET,station));
        }
        if(request.method==='GET')return json(await readForecast(env.BUCKET,station,Date.now(),url.searchParams.get('cohort')));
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
