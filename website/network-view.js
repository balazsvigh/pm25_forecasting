import {dateLabel,timeLabel,countryName} from './data.js';
const $=id=>document.getElementById(id),label={observations:'Network measurements',forecasts:'Daily forecasts',evaluation:'Accuracy checks',preissue:'Pre-08:00 preparation'};
const fmt=value=>typeof value==='number'&&Number.isFinite(value)?value.toFixed(2):'—';
const when=value=>value?`${dateLabel(value)} ${timeLabel(value)} UTC`:'Not yet recorded';
export const protocolName=value=>({rolling_experimental:'Rolling experiment',daily_08_experimental:'Daily 08:00 experiment',daily_08_preissue_experimental:'Pre-08:00 captured experiment'})[value]||value;
function cellRow(values){const tr=document.createElement('tr');for(const value of values){const td=document.createElement('td');td.textContent=String(value??'—');tr.append(td);}return tr;}
let accuracy=null;
export async function refreshService(){
  try{
    const response=await fetch('/api/service-status',{cache:'no-store'});if(!response.ok)throw new Error('Service status could not be read');const data=await response.json();
    const obs=data.jobs.observations,daily=data.schedules.forecasts;
    $('service-summary').textContent=`Measurements: ${obs.state.replaceAll('_',' ')} · Last collection ${when(obs.record?.finished_at_utc||obs.record?.heartbeat_at_utc)} · Measurement schedule: ${data.schedules.observations?.is_enabled?'hourly':data.schedules.observations?'paused':'not configured'} · Daily forecast task: ${daily?.is_enabled?'enabled':daily?'paused':'not configured'}`;
    $('service-jobs').replaceChildren(...Object.entries(data.jobs).map(([kind,value])=>cellRow([label[kind],value.state.replaceAll('_',' '),when(value.record?.heartbeat_at_utc),value.record?`${value.record.counts.attempted||0}/${value.record.counts.total||0}`:'—',value.record?JSON.stringify(value.record.counts):'No execution recorded'])));
    $('schedule-state').textContent=`Schedule settings last verified ${when(data.schedules.verified_at_utc)}. ${data.strict_08_status}. A saved schedule does not prove a successful run.`;
  }catch(e){$('service-summary').textContent=e.message;}
}
function renderAccuracy(){
  const g=accuracy?.protocols?.[$('accuracy-protocol').value];$('accuracy-overall').replaceChildren();$('accuracy-countries').replaceChildren();$('accuracy-horizons').replaceChildren();$('accuracy-events').replaceChildren();$('accuracy-conditional').replaceChildren();
  if(!g||!g.model.n){$('accuracy-message').textContent=accuracy?.evaluated_runs?`${accuracy.evaluated_runs} forecasts have been evaluated. Completed-window scores are not available for this selection yet; enable partial windows to inspect the observed hours explicitly.`:'Awaiting evaluated prospective forecasts. Missing scores are not treated as zero.';return;}
  $('accuracy-message').textContent=`${g.runs} forecast cases · ${g.observed_hours}/${g.eligible_hours} elapsed target hours observed · ${g.partial_runs} partial windows in archive · ${accuracy.include_partial?'Partial windows included':'Completed windows only'} · Latest evaluation ${when(accuracy.latest_evaluation_utc)}. Provisional EEA truth; paired hourly support. ${accuracy.truncated?'Archive listing is truncated; these results cover the listed subset.':''}`;
  for(const [name,score]of [['TCN',g.model],['Persistence',g.persistence]])$('accuracy-overall').append(cellRow([name,score.n,fmt(score.mae),fmt(score.rmse),fmt(score.bias),score.negative]));
  const compare=(container,rows,name)=>{for(const [key,value]of Object.entries(rows))$(container).append(cellRow([name(key),value.model.n,fmt(value.model.mae),fmt(value.persistence.mae)]));};
  compare('accuracy-countries',g.countries,countryName);compare('accuracy-horizons',g.horizons,k=>'+'+k+'h');
  compare('accuracy-conditional',g.concentrations,k=>'True PM2.5 '+k);compare('accuracy-conditional',g.rises,k=>'Issue→target rise '+k);
  for(const [name,score]of [['TCN',g.model],['Persistence',g.persistence]])for(const [threshold,event]of Object.entries(score.events))$('accuracy-events').append(cellRow([name,'≥'+threshold,event.tp+event.fn,fmt(event.precision),fmt(event.recall),fmt(event.false_positive_rate)]));
}
export async function refreshAccuracy(){
  try{
    const response=await fetch('/api/accuracy?partial='+($('accuracy-partial').checked?'1':'0'),{cache:'no-store'});if(!response.ok)throw new Error('Accuracy archive could not be read');accuracy=await response.json();
    const previous=$('accuracy-protocol').value,options=Object.keys(accuracy.protocols);$('accuracy-protocol').replaceChildren(...options.map(key=>{const o=document.createElement('option');o.value=key;o.textContent=protocolName(key);return o;}));if(options.includes(previous))$('accuracy-protocol').value=previous;
    renderAccuracy();
  }catch(e){$('accuracy-message').textContent=e.message;}
}
export function startNetworkPanels(enabled){$('service-panel').hidden=!enabled;$('accuracy-panel').hidden=!enabled;if(enabled){refreshService();refreshAccuracy();}}
$('refresh-service').addEventListener('click',()=>{refreshService();refreshAccuracy();});$('accuracy-partial').addEventListener('change',refreshAccuracy);$('accuracy-protocol').addEventListener('change',renderAccuracy);
setInterval(()=>{if(!document.hidden&&!$('service-panel').hidden)refreshService();},60000);
