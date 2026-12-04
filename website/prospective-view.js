import {dateLabel,timeLabel,numberLabel,linePath} from './data.js';
import {summarizeForecast} from './forecast-summary.js';
const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
let station=null,active=false,generation=0,selectedCohort=null,canGenerate=false;
export function configureProspectiveAccess(allowed){canGenerate=!!allowed;$('generate-forecast').disabled=!canGenerate;$('forecast-access').hidden=canGenerate;}
function svg(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
function render(data){
  $('prospective-summary').hidden=true;
  $('prospective-chart-content').replaceChildren();$('prospective-rows').replaceChildren();
  $('prospective-status').textContent=data.status==='issued'?(data.expired?'Expired forecast':'Experimental forecast'):data.status==='withheld'?'Forecast withheld':'No forecast issued';
  $('prospective-message').textContent=data.reason||data.error||'This frozen TCN uses live modelled weather, a change from its training inputs. Forecast quality under this change has not been established.';
  $('prospective-provenance').textContent=data.generated_at_utc?`Generated ${dateLabel(data.generated_at_utc)} ${timeLabel(data.generated_at_utc)} UTC · ${data.mode.startsWith('daily_08')?'Daily 08:00 reference':'Rolling hourly reference'} · ${data.timing_status==='captured_before_reference'?'Inputs captured before 08:00; forecast released at 08:00 UTC':Math.round(data.nominal_issue_delay_seconds/60)+' minutes after reference; not an exact 08:00 as-of forecast'}. Collected inputs were saved.`:'';
  if(data.readiness){const r=data.readiness;$('prospective-readiness').textContent=`Observed PM2.5: ${r.pm25_history_hours}/48 hours · Latest PM2.5 gap: ${r.pm25_age_at_reference_hours??'unknown'}h · Weather history: ${r.weather_history_complete_hours}/48 complete hours · Future weather: ${r.forecast_weather_complete_hours}/24. PM10 / NO2 / O3: ${r.optional_pollutant_hours.join(' / ')} hours.`;}else $('prospective-readiness').textContent='Readiness is checked before generation. Stations can be withheld because inputs are missing or delayed.';
  if(data.expired)$('prospective-message').textContent='This saved forecast has ended. Generate a current-hour forecast for the next available hours.';
  if(!data.hours?.length)return;
  const summary=summarizeForecast(data.hours);
  if(!data.expired&&summary.peak){
    $('prospective-summary').hidden=false;
    $('forecast-next6').textContent=numberLabel(summary.next6.mean);$('forecast-next6-support').textContent=`${summary.next6.n}/6 future hours · µg/m³`;
    $('forecast-next24').textContent=numberLabel(summary.next24.mean);$('forecast-next24-support').textContent=`${summary.next24.n}/24 future hours · µg/m³`;
    $('forecast-peak').textContent=numberLabel(summary.peak.value);$('forecast-peak-time').textContent=`${dateLabel(summary.peak.time)} ${timeLabel(summary.peak.time)} UTC · µg/m³`;
    $('forecast-summary-note').textContent=`Only target hours still in the future are summarized. ${summary.negative?summary.negative+' negative model outputs retained and flagged. ':''}Experimental point forecasts; uncertainty is not calibrated.`;
  }
  const values=data.hours.map(h=>h.predicted_pm25),low=Math.min(0,...values),high=Math.max(5,...values),x=i=>51+i*625/23,y=v=>233-(v-low)/(high-low)*205,g=$('prospective-chart-content');
  for(let i=0;i<=4;i++){const v=low+(high-low)*i/4;g.append(svg('line',{x1:51,y1:y(v),x2:676,y2:y(v),class:'chart-grid'}),svg('text',{x:40,y:y(v)+4,'text-anchor':'end',class:'chart-label'},numberLabel(v)));}
  g.append(svg('path',{d:linePath(values,x,y),class:'forecast-line'}));
  [0,6,12,18,23].forEach(i=>g.append(svg('text',{x:x(i),y:257,'text-anchor':i===0?'start':i===23?'end':'middle',class:'chart-label'},timeLabel(data.hours[i].target_time_utc))));
  data.hours.forEach(h=>{const tr=document.createElement('tr');for(const v of [`${dateLabel(h.target_time_utc)} ${timeLabel(h.target_time_utc)}`,`${numberLabel(h.predicted_pm25)}${h.negative_prediction?' (negative model output)':''}`]){const td=document.createElement('td');td.textContent=v;tr.append(td);}$('prospective-rows').append(tr);});
}
async function load(generate=false){
  if(!station||!active)return;const token=++generation,id=station.station_id;
  if(generate&&!canGenerate)return;
  $('prospective-status').textContent=generate?'Collecting inputs and forecasting…':'Loading forecast…';$('prospective-message').textContent='';$('prospective-provenance').textContent='';$('prospective-chart-content').replaceChildren();$('prospective-rows').replaceChildren();$('generate-forecast').disabled=true;
  $('prospective-summary').hidden=true;
  try{
    if(generate){
      const url=new URL('https://api.open-meteo.com/v1/forecast');
      for(const [k,v]of Object.entries({latitude:station.latitude,longitude:station.longitude,hourly:'temperature_2m,relative_humidity_2m,pressure_msl,precipitation,wind_speed_10m,wind_direction_10m',past_days:3,forecast_days:2,timezone:'UTC',wind_speed_unit:'kmh'}))url.searchParams.set(k,v);
      const wx=await fetch(url,{signal:AbortSignal.timeout(20000)});if(!wx.ok)throw new Error(`Weather source HTTP ${wx.status}`);
      const payload=await wx.json();if(token!==generation)return;
      const upload=await fetch(`/api/weather?station=${encodeURIComponent(id)}${!generate&&selectedCohort?'&cohort='+encodeURIComponent(selectedCohort):''}`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({payload,fetched_at_utc:new Date().toISOString()})});
      if(!upload.ok)throw new Error('Weather snapshot could not be saved');
    }
    const res=await fetch(`/api/forecast?station=${encodeURIComponent(id)}${!generate&&selectedCohort?'&cohort='+encodeURIComponent(selectedCohort):''}`,{method:generate?'POST':'GET',cache:'no-store'});const data=await res.json();if(token!==generation)return;if(!res.ok)throw new Error(data.error||'Forecast service unavailable');render(data);if(generate&&data.status==='issued'){selectedCohort=null;document.dispatchEvent(new CustomEvent('pm25:forecast-created',{detail:{station_id:id,cohort:data.mode+'~'+data.nominal_reference_time_utc}}));}}
  catch(e){if(token===generation)render({status:'error',error:e.message,hours:[]});}
  finally{if(token===generation)$('generate-forecast').disabled=!canGenerate;}
}
export function selectProspectiveStation(s,cohort=null){station=s;selectedCohort=cohort;generation++;if(active)load();}
export function setProspectiveMode(value){active=value;generation++;$('prospective-panel').hidden=!active;$('show-forecast').setAttribute('aria-pressed',String(active));if(active){$('live-panel').hidden=true;$('history-panel').hidden=true;$('status').hidden=true;$('show-live').setAttribute('aria-pressed','false');$('show-history').setAttribute('aria-pressed','false');const u=new URL(location.href);u.searchParams.set('view','forecast');history.replaceState(null,'',u);load();}}
$('generate-forecast').addEventListener('click',()=>load(true));
