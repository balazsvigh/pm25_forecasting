import {selectProspectiveStation,setProspectiveMode} from './prospective-view.js';
import {countryName, displayName, cityName, dateLabel, timeLabel, numberLabel, mean, mercatorY, project, fitView, linePath, validateForecast} from './data.js';
import {renderSatellite,wireMapNavigation,zoomView} from './satellite.js';
import {selectLiveStation,setLiveMode} from './live-view.js';
import {readingBand,BANDS} from './air-quality.js';
import {refreshAll} from './station-feed.js';

const $ = id => document.getElementById(id);
const DATA = new URL('./data/', import.meta.url);
const NS = 'http://www.w3.org/2000/svg';
const state = {manifest:null, stations:[], station:null, data:null, view:null, request:0, cache:new Map(),readings:new Map(),liveAPI:false};
function svg(tag, attrs={}, content) {
  const node = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([key,value]) => node.setAttribute(key, value));
  if (content !== undefined) node.textContent = content;
  return node;
}
function option(value, label) { const node = document.createElement('option'); node.value = value; node.textContent = label; return node; }
async function getJSON(url) {
  const response = await fetch(url, {cache:'no-cache'});
  if (!response.ok) throw new Error(`Could not load the historical archive (HTTP ${response.status}).`);
  return response.json();
}
function showError(error) {
  $('error-message').textContent = `${error.message} Use the local HTTP server described in website/README.md; opening the HTML as a file will not load the archive.`;
  $('error').hidden = false; $('status').textContent = 'Archive unavailable.';
}
function filteredStations() { return state.stations.filter(s => $('country').value === 'all' || s.country === $('country').value); }
function refreshStations(id) {
  const stations = filteredStations();
  $('station').replaceChildren(...stations.map(s => option(s.station_id, `${cityName(s)} · ${displayName(s)}`)));
  state.station = stations.find(s => s.station_id === id) || stations[0];
  $('station').value = state.station.station_id;
}
function refreshDates(date) {
  const entries = state.manifest.forecasts.filter(e => e.station_id === state.station.station_id).sort((a,b) => a.issue_time_utc.localeCompare(b.issue_time_utc));
  $('issue-date').replaceChildren(...entries.map(e => option(e.issue_time_utc.slice(0,10), dateLabel(e.issue_time_utc))));
  if (date && entries.some(e => e.issue_time_utc.slice(0,10) === date)) $('issue-date').value = date;
}
function renderMap(focusId) {
  const grid = $('map-grid'), markers = $('map-markers'); grid.replaceChildren(); markers.replaceChildren();
  const view = state.view;
  const satellite=$('map-layer').value==='satellite';
  renderSatellite(view,satellite);
  grid.hidden=satellite;
  grid.setAttribute('visibility',satellite?'hidden':'visible');
  for (let lon = -20; lon <= 50; lon += 2) {
    const x = project({longitude:lon, latitude:45}, view)[0];
    if (x < 12 || x > 648) continue;
    grid.append(svg('line',{x1:x,y1:0,x2:x,y2:450,class:'map-grid'}), svg('text',{x:x+4,y:17,class:'grid-label'}, `${Math.abs(lon)}°${lon<0?'W':'E'}`));
  }
  for (let lat = 28; lat <= 70; lat += 2) {
    const y = project({longitude:15, latitude:lat}, view)[1];
    if (y < 30 || y > 400) continue;
    grid.append(svg('line',{x1:0,y1:y,x2:660,y2:y,class:'map-grid'}), svg('text',{x:8,y:y-5,class:'grid-label'}, `${lat}°N`));
  }
  // Each marker is a monitoring station; country names belong only in the filters.
  const labels=new Set();
  filteredStations().forEach(station => {
    const [x,y] = project(station, view);
    if (x < 15 || x > 645 || y < 30 || y > 410) return;
    const selected = station.station_id === state.station.station_id;
    const group = svg('g', {class:'station-marker',transform:`translate(${x},${y})`,role:'button',tabindex:0,'aria-pressed':String(selected),'aria-label':`${cityName(station)}, ${displayName(station)}, select station`,'data-station':station.station_id});
    group.append(svg('title',{},`${cityName(station)} · ${displayName(station)}`));
    group.append(svg('circle',{r:22,class:'hit'}));
    if (selected) group.append(svg('circle',{r:19,class:'ring'}));
    group.append(svg('circle',{r:selected?8:6,class:'pin'}));
    const left = x>460 || (selected && x>330);
    const cell=`${Math.floor(x/95)}:${Math.floor(y/28)}`;
    if(selected||state.stations.length<=24||!labels.has(cell)){group.append(svg('text',{x:left?-13:13,y:4,'text-anchor':left?'end':'start'},cityName(station)));labels.add(cell);}
    const select = keyboard => { $('station').value = station.station_id; changeStation(); if (keyboard) renderMap(station.station_id); };
    group.addEventListener('click',() => select(false));
    group.addEventListener('keydown',event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(true); } });
    markers.append(group);
    if (station.station_id === focusId) group.focus();
  });
  $('map-selected-name').textContent=cityName(state.station);
  $('map-selected-id').textContent=displayName(state.station);
  paintReadings();
  $('zoom-in').disabled = view.scale >= 12000; $('zoom-out').disabled = view.scale <= 12;
}
function paintReadings(){
  const now=Date.now();let recent=0;
  for(const station of state.stations){
    const data=state.readings.get(station.station_id),band=readingBand(data,now);
    if(band.key!=='unknown')recent++;
    const group=document.querySelector(`[data-station="${station.station_id}"]`);if(!group)continue;
    group.setAttribute('class',`station-marker aq-${band.key}`);
    group.dataset.band=band.key;
    const value=data?.latest?.pm25;
    const detail=`${cityName(station)} · ${displayName(station)} · ${band.label}${typeof value==='number'?` · PM2.5 ${value.toFixed(1)} µg/m³`:''}${data?.latest?.end_utc?` · ${dateLabel(data.latest.end_utc)} ${timeLabel(data.latest.end_utc)} UTC`:''}`;
    group.querySelector('title').textContent=detail;group.setAttribute('aria-label',detail+' · Select station');
  }
  $('map-data-status').textContent=state.liveAPI?`Live PM2.5: ${recent}/${state.stations.length} configured stations with recent readings loaded. Refresh checks the selected station and up to 23 in the current country filter. Colours use each station’s latest hourly measurement; dates can differ. Grey means missing, stale or failed data.`:'Live colours require the hosted site or local live server. The historical-only server shows grey markers.';
}
async function refreshMap(){
  if(!state.liveAPI)return;
  $('refresh-map').disabled=true;
  try{
    try{
      const network=await getJSON('/api/network');
      for(const item of network.stations||[]){
        const station=state.stations.find(s=>s.station_id===item.station_id);
        const previous=state.readings.get(item.station_id),latest=item.latest_observation;
        if(!station||!latest||previous?.status==='error')continue;
        if(previous?.latest&&Date.parse(previous.latest.end_utc)>=Date.parse(latest.end_utc))continue;
        state.readings.set(item.station_id,{kind:'eea_provisional_station_observations',station,latest,fetched_at_utc:item.aq_fetched_at_utc,status:'recent',freshness_limit_hours:6});
      }
      paintReadings();
    }catch{/* A summary outage must not prevent direct station refreshes. */}
    await refreshAll([state.station,...filteredStations().filter(s=>s.station_id!==state.station.station_id)].slice(0,24));
  }finally{$('refresh-map').disabled=false;paintReadings();}
}

function changeStation() {
  const date = $('issue-date').value;
  state.station = state.stations.find(s => s.station_id === $('station').value);
  selectLiveStation(state.station); selectProspectiveStation(state.station);
  refreshDates(date); renderMap(); loadForecast();
}
function renderChart() {
  const content = $('chart-content'); content.replaceChildren();
  const hours = state.data.hours;
  const all = hours.flatMap(h => [h.predicted_pm25, h.observed_pm25]).filter(v => v !== null);
  const low = Math.min(0,Math.floor(Math.min(...all)/5)*5), high = Math.max(5,Math.ceil(Math.max(...all)/5)*5);
  const x = i => 51+i*(625/23), y = value => 233-(value-low)/(high-low)*205;
  for (let i=0;i<=4;i++) {
    const value = low+(high-low)*i/4, yy = y(value);
    content.append(svg('line',{x1:51,y1:yy,x2:676,y2:yy,class:'chart-grid'}),svg('text',{x:41,y:yy+4,'text-anchor':'end',class:'chart-label'},numberLabel(value)));
  }
  [0,5,11,17,23].forEach(i => content.append(svg('text',{x:x(i),y:257,'text-anchor':i===0?'start':i===23?'end':'middle',class:'chart-label'},timeLabel(hours[i].target_time_utc))));
  content.append(svg('text',{x:676,y:278,'text-anchor':'end',class:'chart-label'},'Target hour · UTC (ends next day)'));
  content.append(svg('path',{d:linePath(hours.map(h=>h.predicted_pm25),x,y),class:'forecast-line'}));
  content.append(svg('path',{d:linePath(hours.map(h=>h.observed_pm25),x,y),class:'observed-line'}));
  // Points make isolated measurements visible even if both adjacent hours are missing.
  hours.forEach((h,i) => { if (h.observed_pm25 !== null) content.append(svg('circle',{cx:x(i),cy:y(h.observed_pm25),r:2,class:'observed-dot'})); });
  const i = Number($('hour').value)-1;
  content.append(svg('line',{x1:x(i),y1:20,x2:x(i),y2:233,class:'inspect-line'}),svg('circle',{cx:x(i),cy:y(hours[i].predicted_pm25),r:5,class:'inspect-dot'}));
  $('chart-description').textContent = `PM2.5 for ${displayName(state.station)}. ${hours.filter(h=>h.observed_pm25===null).length} missing observations shown as gaps. All times UTC. Values also available in the hourly table.`;
}
function inspectHour() {
  if (!state.data) return;
  const h = state.data.hours[Number($('hour').value)-1];
  $('hour-readout').textContent = `${dateLabel(h.target_time_utc)} · ${timeLabel(h.target_time_utc)} UTC`;
  $('hour').setAttribute('aria-valuetext',`Hour ${h.lead_hour}, ${dateLabel(h.target_time_utc)}, ${timeLabel(h.target_time_utc)} UTC`);
  $('hour-detail').textContent = `+${h.lead_hour}h · Forecast ${numberLabel(h.predicted_pm25)} µg/m³ · Observed later ${h.observed_pm25===null?'missing':numberLabel(h.observed_pm25)+' µg/m³'}${h.negative_prediction?' · Negative forecast flagged':''}`;
  renderChart();
}
function renderForecast(entry) {
  const data = state.data, station = state.station;
  $('forecast-heading').textContent = cityName(station);
  $('station-meta').textContent = `${displayName(station)} · ${countryName(station.country)} · ${station.latitude.toFixed(3)}°N, ${station.longitude.toFixed(3)}°E`;
  $('forecast-period').textContent = `${dateLabel(data.target_start_utc)} ${timeLabel(data.target_start_utc)} → ${dateLabel(data.target_end_utc)} ${timeLabel(data.target_end_utc)} UTC`;
  const observed = data.hours.filter(h => h.observed_pm25 !== null);
  $('forecast-mean').textContent = numberLabel(mean(data.hours.map(h=>h.predicted_pm25)));
  $('observed-mean').textContent = numberLabel(mean(observed.map(h=>h.observed_pm25)));
  $('observed-support').textContent = `µg/m³ · ${observed.length}/24 observed hours`;
  const negatives = data.hours.filter(h=>h.negative_prediction).length;
  $('quality-note').textContent = `${24-observed.length} missing observed hours (gaps, not zeros). ${negatives ? `${negatives} negative model outputs preserved and flagged; physically implausible.` : 'No negative model outputs in this forecast.'}`;
  $('hourly-rows').replaceChildren(...data.hours.map(h => {
    const tr = document.createElement('tr');
    [`${dateLabel(h.target_time_utc)} ${timeLabel(h.target_time_utc)}`,`+${h.lead_hour}h`,`${numberLabel(h.predicted_pm25)}${h.negative_prediction?' (negative)':''}`,numberLabel(h.observed_pm25)].forEach(text => { const td = document.createElement('td'); td.textContent=text; tr.append(td); });
    return tr;
  }));
  $('download').href = new URL(entry.url,DATA).href;
  $('download').setAttribute('download',`${data.forecast_id}.json`);
  inspectHour();
}
async function loadForecast() {
  const request = ++state.request;
  const entry = state.manifest.forecasts.find(e => e.station_id === state.station.station_id && e.issue_time_utc.startsWith($('issue-date').value));
  state.data = null;
  $('forecast-panel').setAttribute('aria-busy','true'); $('download').removeAttribute('href'); $('error').hidden = true;
  // Never leave another station's previous values visible during loading or failure.
  $('forecast-heading').textContent = cityName(state.station); $('station-meta').textContent = 'Loading archived forecast…';
  $('chart-content').replaceChildren(); $('hourly-rows').replaceChildren();
  ['forecast-period','hour-detail','hour-readout','quality-note','observed-support'].forEach(id => $(id).textContent='');
  $('forecast-mean').textContent = '—'; $('observed-mean').textContent = '—'; $('hour').disabled = true;
  $('status').textContent = 'Loading archived forecast…';
  if(!entry){$('station-meta').textContent='No historical demo forecast for this station. Use Latest measurements or Experimental forecast.';$('status').textContent='This station is outside the eight-station historical demo.';$('forecast-panel').setAttribute('aria-busy','false');return;}
  try {
    const data = state.cache.get(entry.forecast_id) || validateForecast(await getJSON(new URL(entry.url,DATA)),entry,state.manifest);
    if (request !== state.request) return;
    state.cache.set(entry.forecast_id,data); state.data = data;
    renderForecast(entry); $('hour').disabled = false;
    const url = new URL(window.location.href); url.searchParams.set('station',state.station.station_id); url.searchParams.set('date',$('issue-date').value);
    history.replaceState(null,'',url);
    $('status').textContent = `${displayName(state.station)} · ${dateLabel(entry.issue_time_utc)} · Historical forecast loaded. All times UTC.`;
  } catch (error) { if (request === state.request) { $('station-meta').textContent = 'Forecast unavailable'; showError(error); } }
  finally { if (request === state.request) $('forecast-panel').setAttribute('aria-busy','false'); }
}
async function boot() {
  $('error').hidden = true;
  try {
    const manifest = await getJSON(new URL('manifest.json',DATA));
    if (manifest.schema_version !== '1.0.0' || manifest.mode !== 'historical_research_demo' || manifest.operational !== false || manifest.probability_status !== 'not_fitted') throw new Error('Unsupported archive version or research status.');
    const catalog = await getJSON(new URL(manifest.stations_url,DATA));
    const config = await getJSON(new URL('./config.json',import.meta.url));
    const places = await getJSON(new URL('./places.json',import.meta.url));
    state.manifest = manifest; state.stations = catalog.stations.map(s=>{if(!places.stations[s.station_id]?.city)throw new Error('Missing reviewed city label');return {...s,...places.stations[s.station_id]};});state.liveAPI=!!config.live_api;if(state.liveAPI){const live=await getJSON('/api/stations');state.stations=live.stations;}$('refresh-map').disabled=!state.liveAPI;$('show-forecast').disabled=!state.liveAPI;
    $('station-count').textContent = state.stations.length; $('forecast-count').textContent = manifest.forecasts.length;
    $('model-version').textContent = manifest.model_version;
    $('archive-details').textContent = `${manifest.forecasts.length} historical forecasts · ${state.stations.length} stations · Exported ${dateLabel(manifest.generated_at_utc)}. Schema ${manifest.schema_version}.`;
    $('country').replaceChildren(option('all','All countries'), ...[...new Set(state.stations.map(s=>s.country))].sort((a,b)=>countryName(a).localeCompare(countryName(b))).map(code=>option(code,countryName(code))));
    const params = new URLSearchParams(location.search);
    refreshStations(params.get('station') || 'DEBB044'); refreshDates(params.get('date') || ''); state.view = fitView(state.stations);
    renderMap(); $('workspace').hidden = false; selectLiveStation(state.station); selectProspectiveStation(state.station); setLiveMode(params.get('view')==='live'||(config.live_api&&params.get('view')!=='history'));if(params.get('view')==='forecast')setProspectiveMode(true);if(state.liveAPI)refreshMap();await loadForecast();
  } catch (error) { showError(error); }
}
$('country').addEventListener('change',()=> { const date = $('issue-date').value; refreshStations(state.station.station_id); refreshDates(date); selectLiveStation(state.station); selectProspectiveStation(state.station); state.view = fitView(filteredStations()); renderMap(); loadForecast(); if(state.liveAPI)refreshMap(); });
$('station').addEventListener('change',changeStation);
$('issue-date').addEventListener('change',loadForecast);
$('hour').addEventListener('input',inspectHour);
$('chart').addEventListener('pointermove',event => {
  if (!state.data) return;
  const bounds = $('chart').getBoundingClientRect(), x = (event.clientX-bounds.left)/bounds.width*700;
  $('hour').value = String(Math.max(1,Math.min(24,Math.round((x-51)/625*23)+1))); inspectHour();
});
function zoom(factor) { state.view=zoomView(state.view,factor); renderMap(); }
$('zoom-in').addEventListener('click',()=>zoom(1.3)); $('zoom-out').addEventListener('click',()=>zoom(1/1.3));
$('reset-map').addEventListener('click',()=> { state.view=fitView(filteredStations()); renderMap(); });
$('zoom-station').addEventListener('click',()=> {state.view={lon:state.station.longitude,y:mercatorY(state.station.latitude),scale:Math.max(2300,state.view.scale)};renderMap();});
$('retry').addEventListener('click',()=>state.manifest && state.station ? loadForecast() : boot());
$('map-layer').addEventListener('change',()=>renderMap());
$('show-live').addEventListener('click',()=>{setProspectiveMode(false);setLiveMode(true);});$('show-history').addEventListener('click',()=>{setProspectiveMode(false);setLiveMode(false);});$('show-forecast').addEventListener('click',()=>{setLiveMode(false);setProspectiveMode(true);});
wireMapNavigation(state,renderMap);
for(const band of [...BANDS,{key:'unknown',label:'No recent data',range:''}]){
  const item=document.createElement('span');item.className=`aq-legend-item aq-${band.key}`;
  const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');
  const label=document.createElement('span');label.textContent=`${band.label}${band.range?' '+band.range:''}`;item.append(dot,label);$('aq-legend').append(item);
}
document.addEventListener('pm25-reading',event=>{state.readings.set(event.detail.station.station_id,event.detail);paintReadings();});
$('refresh-map').addEventListener('click',refreshMap);
setInterval(()=>{paintReadings();},60000);
setInterval(()=>{if(!document.hidden)refreshMap();},15*60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshMap();});
boot();
