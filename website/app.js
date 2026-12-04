import {validateGrid,forecastReadings,searchStations,restoreView} from './forecast-data.js';
import {startNetworkPanels,protocolName} from './network-view.js';
import {clusterStations,summarizeReadings,zoomToGroup,mapPointBand} from './map-clusters.js';
import {selectProspectiveStation,setProspectiveMode,configureProspectiveAccess} from './prospective-view.js';
import {countryName, displayName, cityName, dateLabel, timeLabel, numberLabel, mean, mercatorY, project, fitView, linePath, validateForecast} from './data.js';
import {renderBasemap,wireMapNavigation,zoomView} from './satellite.js';
import {selectLiveStation,setLiveMode} from './live-view.js';
import {readingBand,BANDS} from './air-quality.js';
import {refreshAll} from './station-feed.js';

const $ = id => document.getElementById(id);
const DATA = new URL('./data/', import.meta.url);
const NS = 'http://www.w3.org/2000/svg';
const state = {manifest:null, stations:[], station:null, data:null, view:null, request:0, cache:new Map(),readings:new Map(),liveAPI:false,clusters:[],clusterMembers:[],mapRefreshing:false,mapRefreshQueued:false,mapMode:'measurements',forecastGrid:null,forecastPoints:new Map(),cohort:null,forecastRequest:0,pendingLead:null,mapModelVersion:null};
function svg(tag, attrs={}, content) {
  const node = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([key,value]) => node.setAttribute(key, value));
  if (content !== undefined) node.textContent = content;
  return node;
}
function option(value, label) { const node = document.createElement('option'); node.value = value; node.textContent = label; return node; }
async function getJSON(url) {
  const response = await fetch(url, {cache:'no-cache'});
  if (!response.ok) throw new Error(`Data could not be loaded (HTTP ${response.status}).`);
  return response.json();
}
function showError(error) {
  $('error-message').textContent = `${error.message} Use the local HTTP server described in website/README.md; opening the HTML as a file will not load the archive.`;
  $('error').hidden = false; $('status').textContent = 'Archive unavailable.';
}
function filteredStations() { return state.stations.filter(s => $('country').value === 'all' || s.country === $('country').value); }
function populateStationChoices(){
  const matches=searchStations(filteredStations(),$('station-search').value);
  $('station').replaceChildren(...matches.map(s=>option(s.station_id,`${cityName(s)} · ${displayName(s)}`)));
  if(matches.some(s=>s.station_id===state.station?.station_id))$('station').value=state.station.station_id;else $('station').selectedIndex=-1;
  $('station').disabled=!matches.length;$('search-status').textContent=$('station-search').value?`${matches.length} matching sites`:'';
}
function refreshStations(id){
  const stations=filteredStations();state.station=stations.find(s=>s.station_id===id)||stations[0];populateStationChoices();
  const url=new URL(location.href);url.searchParams.set('station',state.station.station_id);history.replaceState(null,'',url);
}
function currentMapReadings(){return state.mapMode==='forecast'?state.forecastPoints:state.readings;}
function syncViewURL(){
  if(!state.view)return;const url=new URL(location.href),lat=(2*Math.atan(Math.exp(state.view.y*Math.PI/180))-Math.PI/2)*180/Math.PI;
  for(const [key,value]of Object.entries({lon:state.view.lon.toFixed(5),lat:lat.toFixed(5),z:Math.log2(360*state.view.scale/256).toFixed(4),layer:$('map-layer').value,map:state.mapMode,lead:$('map-lead').value}))url.searchParams.set(key,value);
  if(state.cohort)url.searchParams.set('cohort',state.cohort);history.replaceState(null,'',url);
}
async function loadMapCatalog(preferred){
  const result=await getJSON('/api/forecast-catalog'),cohorts=result.cohorts;
  $('map-cohort').replaceChildren(...cohorts.map(c=>option(c.cohort_id,`${dateLabel(c.reference_time_utc)} ${timeLabel(c.reference_time_utc)} · ${protocolName(c.mode)}${c.finalized?'':' · partial network'}`)));
  if(!cohorts.length){$('map-forecast-note').textContent='No released forecast cohorts are indexed yet.';$('map-lead').disabled=true;state.forecastPoints=new Map();paintReadings();return;}
  const chosen=cohorts.find(c=>c.cohort_id===preferred)||cohorts.find(c=>Date.parse(c.reference_time_utc)+24*3600000>Date.now())||cohorts[0];$('map-cohort').value=chosen.cohort_id;await loadMapGrid(chosen.cohort_id);
}
async function loadMapGrid(cohort){
  const request=++state.forecastRequest;state.forecastGrid=null;state.forecastPoints=new Map();$('map-forecast-note').textContent='Loading matching issue-time forecasts…';paintReadings();
  try{const grid=validateGrid(await getJSON('/api/forecast-map?cohort='+encodeURIComponent(cohort)),(state.mapModelVersion||state.manifest.model_version));if(request!==state.forecastRequest)return;state.forecastGrid=grid;state.cohort=cohort;
    const requested=state.pendingLead,next=grid.targets.findIndex(t=>Date.parse(t)>Date.now())+1;$('map-lead').value=String(requested>=1&&requested<=24?requested:next||24);$('map-lead').disabled=false;state.pendingLead=null;updateMapHour();selectProspectiveStation(state.station,cohort);
  }catch(e){if(request===state.forecastRequest){$('map-forecast-note').textContent=e.message;$('map-lead').disabled=true;}}
}
function updateMapHour(){
  if(!state.forecastGrid)return;const lead=Number($('map-lead').value),result=forecastReadings(state.forecastGrid,lead,state.stations);state.forecastPoints=result.readings;
  $('map-target-time').textContent=`+${lead}h · ${dateLabel(result.target)} ${timeLabel(result.target)} UTC`;
  $('map-lead').setAttribute('aria-valuetext',$('map-target-time').textContent);
  const times=state.forecastGrid.rows.filter(r=>r.status==='issued').map(r=>r.generated_at_utc).sort();
  $('map-forecast-note').textContent=`One issue cohort: ${dateLabel(state.forecastGrid.reference_time_utc)} ${timeLabel(state.forecastGrid.reference_time_utc)} UTC · ${state.forecastGrid.rows.filter(r=>r.status==='issued').length}/${state.stations.length} issued stations · Generated ${times.length?timeLabel(times[0])+'–'+timeLabel(times.at(-1))+' UTC':'not yet'} · ${result.negative} negative outputs flagged and grey. ${Date.parse(result.target)<=Date.now()?'This target time is in the past.':'Future target.'} Experimental, source-shifted forecasts.`;
  paintReadings();syncViewURL();
}
async function changeMapData(){
  state.mapMode=$('map-data').value;$('map-forecast-controls').hidden=state.mapMode!=='forecast';
  $('map-number-key').textContent=`Circle = rounded PM2.5 µg/m³ · badge = ${state.mapMode==='forecast'?'forecast':'recent'} / total stations`;
  $('map-value-heading').textContent=state.mapMode==='forecast'?'Forecast PM2.5 · station / group mean':'Measured PM2.5 · station / group mean';
  $('map-data-explanation').textContent=state.mapMode==='forecast'?'All circles use the same forecast issue cohort, model and target time. Missing, withheld and negative forecasts stay grey. Group means are not a continuous spatial prediction; uncertainty probabilities are unavailable.':'Group means use recent valid measurements; timestamps can differ. Source errors and stale reports are grey. Shading shows station groups, not pollution between stations.';
  paintReadings();syncViewURL();
  if(state.mapMode==='forecast'){try{await loadMapCatalog(state.cohort);setLiveMode(false);setProspectiveMode(true);}catch(e){$('map-forecast-note').textContent=e.message;}}
  else{state.forecastRequest++;setProspectiveMode(false);setLiveMode(true);selectProspectiveStation(state.station,state.mapMode==='forecast'?state.cohort:null);}
}
function refreshDates(date) {
  const entries = state.manifest.forecasts.filter(e => e.station_id === state.station.station_id).sort((a,b) => a.issue_time_utc.localeCompare(b.issue_time_utc));
  $('issue-date').replaceChildren(...entries.map(e => option(e.issue_time_utc.slice(0,10), dateLabel(e.issue_time_utc))));
  if (date && entries.some(e => e.issue_time_utc.slice(0,10) === date)) $('issue-date').value = date;
}
let mapRefreshTimer;
function selectStation(id,keyboard=false){
  if(![...$('station').options].some(o=>o.value===id)){$('station-search').value='';populateStationChoices();}
  $('station').value=id;changeStation();if(keyboard)renderMap(id);
}
function openGroup(group){
  state.clusterMembers=group.members;$('cluster-panel').hidden=false;paintGroupDetails();
  state.view=zoomToGroup(group,state.view);renderMap(group.members[0].station_id);
}
function paintGroupDetails(){
  if(!state.clusterMembers.length)return;
  const summary=summarizeReadings(state.clusterMembers,currentMapReadings(),Date.now(),state.mapMode),fmt=v=>v===null?'—':v.toFixed(1);
  $('cluster-heading').textContent=`${summary.total} nearby stations`;
  $('cluster-summary').textContent=`Mean ${fmt(summary.mean)} µg/m³ · Range ${fmt(summary.min)}–${fmt(summary.max)} · ${summary.valid}/${summary.total} ${state.mapMode==='forecast'?'forecasts':'recent reports'}`;
  $('cluster-times').textContent=summary.oldest?`${state.mapMode==='forecast'?'Forecast target':'Measurement times'}: ${dateLabel(summary.oldest)} ${timeLabel(summary.oldest)}–${dateLabel(summary.newest)} ${timeLabel(summary.newest)} UTC. Station mean, not an area-wide estimate.`:'No reliable recent measurements in this group.';
  const list=$('cluster-stations'),scroll=list.scrollTop,focused=list.contains(document.activeElement)?document.activeElement.dataset.memberId:null;
  list.replaceChildren(...state.clusterMembers.map(station=>{
    const row=document.createElement('button'),data=currentMapReadings().get(station.station_id),band=mapPointBand(data,state.mapMode);
    row.type='button';row.dataset.memberId=station.station_id;row.className=`cluster-station aq-${band.key}`;
    row.textContent=`${cityName(station)} · ${displayName(station)} · ${band.key==='unknown'?(state.mapMode==='forecast'?band.label:'No recent data'):data.latest.pm25.toFixed(1)+' µg/m³'}`;
    row.addEventListener('click',()=>{selectStation(station.station_id);$('cluster-panel').hidden=true;$('zoom-station').click();});return row;
  }));
  list.scrollTop=scroll;if(focused)[...list.children].find(n=>n.dataset.memberId===focused)?.focus({preventScroll:true});
}
function renderMap(focusId) {
  if(!state.view||!state.station)return;
  const grid=$('map-grid'),markers=$('map-markers'),view=state.view;grid.replaceChildren();markers.replaceChildren();
  const layer=$('map-layer').value;renderBasemap(view,layer);
  grid.setAttribute('visibility',layer==='coordinates'?'visible':'hidden');
  if(layer==='coordinates'){
    for(let lon=-20;lon<=50;lon+=2){const x=project({longitude:lon,latitude:45},view)[0];if(x>=12&&x<=648)grid.append(svg('line',{x1:x,y1:0,x2:x,y2:450,class:'map-grid'}),svg('text',{x:x+4,y:17,class:'grid-label'},`${Math.abs(lon)}°${lon<0?'W':'E'}`));}
    for(let lat=28;lat<=70;lat+=2){const y=project({longitude:15,latitude:lat},view)[1];if(y>=30&&y<=400)grid.append(svg('line',{x1:0,y1:y,x2:660,y2:y,class:'map-grid'}),svg('text',{x:8,y:y-5,class:'grid-label'},`${lat}°N`));}
  }
  const units=1/($('station-map').getScreenCTM()?.a||1);state.markerUnits=units;
  state.clusters=clusterStations(filteredStations(),view,units);
  for(const cluster of state.clusters){
    const single=cluster.members.length===1,selected=cluster.members.some(s=>s.station_id===state.station.station_id);
    const group=svg('g',{class:'station-marker',transform:`translate(${cluster.x},${cluster.y}) scale(${units})`,role:'button',tabindex:0,'aria-pressed':String(selected),'data-members':cluster.key,...(single?{'data-station':cluster.members[0].station_id}:{'data-cluster':cluster.key})});
    group.append(svg('title',{},''),svg('circle',{r:25,class:'hit'}));
    if(selected)group.append(svg('circle',{r:24,class:'ring'}));
    group.append(svg('circle',{r:19,class:'pin'}),svg('text',{x:0,y:1,'text-anchor':'middle','dominant-baseline':'middle',class:'marker-value'},'—'));
    if(!single){group.append(svg('rect',{x:-18,y:13,width:36,height:15,rx:7,class:'support-badge'}),svg('text',{x:0,y:21,'text-anchor':'middle','dominant-baseline':'middle',class:'marker-support'},''));}
    const activate=keyboard=>single?selectStation(cluster.members[0].station_id,keyboard):openGroup(cluster);
    group.addEventListener('click',()=>activate(false));group.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();activate(true);}});
    cluster.node=group;markers.append(group);if(focusId&&cluster.members.some(s=>s.station_id===focusId))group.focus();
  }
  $('map-selected-name').textContent=cityName(state.station);$('map-selected-id').textContent=displayName(state.station);
  paintReadings();$('zoom-in').disabled=view.scale>=12000;$('zoom-out').disabled=view.scale<=12;
  syncViewURL();clearTimeout(mapRefreshTimer);if(state.liveAPI&&state.mapMode==='measurements')mapRefreshTimer=setTimeout(refreshMap,500);
}
function paintReadings(){
  const now=Date.now(),recent=state.stations.filter(s=>mapPointBand(currentMapReadings().get(s.station_id),state.mapMode,now).key!=='unknown').length;
  const shading=$('map-shading');shading.replaceChildren();
  const defs=svg('defs');
  for(const band of BANDS){const gradient=svg('radialGradient',{id:'shade-'+band.key});gradient.append(svg('stop',{offset:'0%','stop-color':band.colour,'stop-opacity':.42}),svg('stop',{offset:'65%','stop-color':band.colour,'stop-opacity':.17}),svg('stop',{offset:'100%','stop-color':band.colour,'stop-opacity':0}));defs.append(gradient);}shading.append(defs);
  for(const cluster of state.clusters){
    const summary=summarizeReadings(cluster.members,currentMapReadings(),now,state.mapMode),group=cluster.node,single=cluster.members.length===1;
    const name=single?`${cityName(cluster.members[0])} · ${displayName(cluster.members[0])}`:`Group of ${summary.total} stations`;
    const value=summary.mean===null?(state.mapMode==='forecast'?'No valid non-negative forecast':'No recent data'):`${single?'PM2.5':'Mean PM2.5'} ${summary.mean.toFixed(1)} µg/m³`;
    const detail=`${name} · ${value} · ${summary.band.label} · ${summary.valid}/${summary.total} ${state.mapMode==='forecast'?'forecasts':'recent'}${summary.min!==null?` · Range ${summary.min.toFixed(1)}–${summary.max.toFixed(1)}`:''}${summary.oldest?` · ${state.mapMode==='forecast'?'Target':'Measured'} ${dateLabel(summary.oldest)} ${timeLabel(summary.oldest)} to ${dateLabel(summary.newest)} ${timeLabel(summary.newest)} UTC`:''}`;
    group.setAttribute('class',`station-marker ${single?'station-single':'station-cluster'} aq-${summary.band.key}`);group.dataset.band=summary.band.key;
    group.querySelector('.marker-value').textContent=summary.mean===null?'—':String(Math.round(summary.mean));
    if(!single)group.querySelector('.marker-support').textContent=`${summary.valid}/${summary.total}`;
    group.querySelector('title').textContent=detail;group.setAttribute('aria-label',detail+(single?' · Select station':' · Zoom and show stations'));
    if($('map-shading-toggle').checked&&summary.mean!==null)shading.append(svg('circle',{cx:cluster.x,cy:cluster.y,r:60*state.markerUnits,fill:`url(#shade-${summary.band.key})`}));
  }
  paintGroupDetails();
  $('map-data-status').textContent=state.mapMode==='forecast'?`${recent}/${state.stations.length} stations have non-negative forecasts at the selected target time. Grey includes missing, withheld and negative outputs. Group circles never mix issue cohorts.`:state.liveAPI?`${recent}/${state.stations.length} configured stations have recent readings loaded. ${state.clusters.length} circles in this view; zoom or click a group to explore. Refresh checks the selected station and up to 23 nearby visible stations. Grey means missing, stale or failed data.`:'Live values require the hosted site or local live server. Grey circles mean no current readings; the historical chart is separate.';
}
async function refreshMap(){
  if(!state.liveAPI)return;
  if(state.mapRefreshing){state.mapRefreshQueued=true;return;}state.mapRefreshing=true;
  $('refresh-map').disabled=true;
  try{
    try{
      const network=await getJSON('/api/network');
      for(const item of network.stations||[]){
        const station=state.stations.find(s=>s.station_id===item.station_id);
        const previous=state.readings.get(item.station_id),latest=item.latest_observation;
        if(!station)continue;
        const checked=item.checked_at_utc||item.aq_fetched_at_utc,previousChecked=previous?.checked_at_utc||previous?.fetched_at_utc;
        if(checked&&previousChecked&&Date.parse(checked)<Date.parse(previousChecked))continue;
        if(!item.checked_at_utc&&previous?.latest&&latest&&Date.parse(previous.latest.end_utc)>Date.parse(latest.end_utc))continue;
        state.readings.set(item.station_id,{kind:'eea_provisional_station_observations',station,latest,fetched_at_utc:item.aq_fetched_at_utc,checked_at_utc:checked,status:item.status||'recent',freshness_limit_hours:6});
      }
      paintReadings();
    }catch{/* A summary outage must not prevent direct station refreshes. */}
    const visible=filteredStations().filter(s=>{const [x,y]=project(s,state.view);return x>=0&&x<=660&&y>=0&&y<=450;}).sort((a,b)=>{const [ax,ay]=project(a,state.view),[bx,by]=project(b,state.view);return (ax-330)**2+(ay-225)**2-((bx-330)**2+(by-225)**2);});
    await refreshAll([state.station,...visible.filter(s=>s.station_id!==state.station.station_id)].slice(0,24));
  }finally{state.mapRefreshing=false;$('refresh-map').disabled=false;paintReadings();if(state.mapRefreshQueued){state.mapRefreshQueued=false;clearTimeout(mapRefreshTimer);mapRefreshTimer=setTimeout(refreshMap,500);}}
}

function changeStation() {
  const date = $('issue-date').value;
  state.station = state.stations.find(s => s.station_id === $('station').value);
  const url=new URL(location.href);url.searchParams.set('station',state.station.station_id);history.replaceState(null,'',url);
  selectLiveStation(state.station); selectProspectiveStation(state.station,state.mapMode==='forecast'?state.cohort:null);
  refreshDates(date); renderMap(); loadForecast();
  if(state.mapMode==='forecast'){setLiveMode(false);setProspectiveMode(true);}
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
    state.manifest = manifest; state.stations = catalog.stations.map(s=>{if(!places.stations[s.station_id]?.city)throw new Error('Missing reviewed city label');return {...s,...places.stations[s.station_id]};});state.liveAPI=!!config.live_api;if(state.liveAPI){const live=await getJSON('/api/stations');state.stations=live.stations;state.mapModelVersion=live.model_version;}$('refresh-map').disabled=!state.liveAPI;$('show-forecast').disabled=!state.liveAPI;
    let canGenerate=false;if(state.liveAPI){try{canGenerate=(await getJSON('/api/session')).can_write===true;}catch{}}
    configureProspectiveAccess(canGenerate);$('show-live').disabled=!state.liveAPI;
    $('runtime-mode-title').textContent=state.liveAPI?'Live measurements · experimental AI forecasts':'Historical demonstration · saved forecasts';
    $('runtime-mode-description').textContent=state.liveAPI?'Check measurement times; missing or delayed readings remain explicit.':'Recorded examples, without live data collection or new forecast generation.';
    $('runtime-intro').textContent=state.liveAPI?'Select a city to see reported PM2.5 and generate an AI forecast for the next 24 hours. PM2.5 means fine particles smaller than 2.5 micrometres.':'Explore 24 saved forecasts across 8 stations. Select a place and issue date to compare the AI curve with later observations; no current readings are loaded.';
    $('station-count').textContent = state.stations.length; $('forecast-count').textContent = manifest.forecasts.length;
    $('model-version').textContent = manifest.model_version;
    $('archive-details').textContent = `${manifest.forecasts.length} historical forecasts · ${new Set(manifest.forecasts.map(f=>f.station_id)).size} archive stations · Exported ${dateLabel(manifest.generated_at_utc)}. Schema ${manifest.schema_version}.`;
    $('country').replaceChildren(option('all','All countries'), ...[...new Set(state.stations.map(s=>s.country))].sort((a,b)=>countryName(a).localeCompare(countryName(b))).map(code=>option(code,countryName(code))));
    const params = new URLSearchParams(location.search);state.pendingLead=Number(params.get('lead'))||null;
    refreshStations(params.get('station') || 'DEBB044'); refreshDates(params.get('date') || ''); state.view = restoreView(params)||fitView(state.stations);if(['street','satellite','coordinates'].includes(params.get('layer')))$('map-layer').value=params.get('layer');state.cohort=params.get('cohort');
    renderMap(); $('workspace').hidden = false; selectLiveStation(state.station); selectProspectiveStation(state.station,state.mapMode==='forecast'?state.cohort:null); setLiveMode(state.liveAPI&&(params.get('view')==='live'||params.get('view')!=='history'));if(state.liveAPI&&params.get('view')==='forecast')setProspectiveMode(true);if(state.liveAPI)refreshMap();await loadForecast();startNetworkPanels(state.liveAPI);renderSavedPlaces();$('map-data').disabled=!state.liveAPI;if(state.liveAPI&&params.get('map')==='forecast'){$('map-data').value='forecast';await changeMapData();}
  } catch (error) { showError(error); }
}
$('country').addEventListener('change',()=> { const date = $('issue-date').value; $('station-search').value='';refreshStations(state.station.station_id); refreshDates(date); selectLiveStation(state.station); selectProspectiveStation(state.station,state.mapMode==='forecast'?state.cohort:null); state.view = fitView(filteredStations()); renderMap(); loadForecast(); if(state.liveAPI)refreshMap(); });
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

$('map-shading-toggle').addEventListener('change',paintReadings);$('close-cluster').addEventListener('click',()=>{$('cluster-panel').hidden=true;state.clusterMembers=[];});
let lastMapWidth=0;new ResizeObserver(entries=>{const width=entries[0].contentRect.width;if(Math.abs(width-lastMapWidth)>1){lastMapWidth=width;if(state.view)renderMap();}}).observe($('station-map'));

$('map-data').addEventListener('change',changeMapData);$('map-cohort').addEventListener('change',()=>loadMapGrid($('map-cohort').value));$('map-lead').addEventListener('input',updateMapHour);$('station-search').addEventListener('input',populateStationChoices);
function savedPlaces(){try{const data=JSON.parse(localStorage.getItem('pm25-saved-places')||'[]');return Array.isArray(data)?data.filter(v=>typeof v==='string'&&state.stations.some(s=>s.station_id===v)).slice(0,30):[];}catch{return [];}}
function renderSavedPlaces(){const ids=savedPlaces();$('saved-places').replaceChildren(option('','Choose a saved place'),...ids.map(id=>{const s=state.stations.find(s=>s.station_id===id);return option(id,`${cityName(s)} · ${displayName(s)}`);}));}
function savePlaces(ids){try{localStorage.setItem('pm25-saved-places',JSON.stringify(ids));renderSavedPlaces();$('place-status').textContent='Saved on this device only.';}catch{$('place-status').textContent='Browser storage is unavailable; places could not be saved.';}}
$('save-place').addEventListener('click',()=>savePlaces([...new Set([...savedPlaces(),state.station.station_id])].slice(0,30)));
$('remove-place').addEventListener('click',()=>savePlaces(savedPlaces().filter(id=>id!==($('saved-places').value||state.station.station_id))));
$('saved-places').addEventListener('change',()=>{if($('saved-places').value){const station=state.stations.find(s=>s.station_id===$('saved-places').value);if($('country').value!=='all'&&$('country').value!==station.country){$('country').value='all';refreshStations(station.station_id);}selectStation(station.station_id);$('zoom-station').click();}});
$('share-map').addEventListener('click',()=>{syncViewURL();$('share-url').value=location.href;$('share-url').hidden=false;$('share-url').focus();$('share-url').select();$('place-status').textContent='Copy this URL; it includes the station, map extent, layer and forecast time.';});

document.addEventListener('pm25:forecast-created',async event=>{if(state.mapMode==='forecast'&&event.detail.station_id===state.station?.station_id){try{await loadMapCatalog(event.detail.cohort);}catch(e){$('map-forecast-note').textContent=e.message;}}});
