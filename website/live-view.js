import {displayName,cityName,countryName,dateLabel,timeLabel,numberLabel,linePath} from './data.js';
import {fetchReading} from './station-feed.js';
import {readingBand} from './air-quality.js';
const $=id=>document.getElementById(id), NS='http://www.w3.org/2000/svg';
let selected=null,request=0,active=false;
function svg(tag,attrs={},text) {const node=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);if(text!==undefined)node.textContent=text;return node;}
function plot(hours) {
  const group=$('live-chart-content');group.replaceChildren();if(!hours.length)return;
  const values=hours.map(h=>h.pm25), max=Math.max(5,...values.filter(v=>v!==null)), high=Math.ceil(max/5)*5;
  const x=i=>51+i*625/47,y=v=>233-v/high*205;
  for(let i=0;i<=4;i++){const v=high*i/4;group.append(svg('line',{x1:51,y1:y(v),x2:676,y2:y(v),class:'chart-grid'}),svg('text',{x:40,y:y(v)+4,'text-anchor':'end',class:'chart-label'},numberLabel(v)));}
  group.append(svg('path',{d:linePath(values,x,y),class:'forecast-line'}));
  hours.forEach((h,i)=>{if(h.pm25!==null)group.append(svg('circle',{cx:x(i),cy:y(h.pm25),r:2,class:'inspect-dot'}));});
  [0,12,24,36,47].forEach(i=>group.append(svg('text',{x:x(i),y:257,'text-anchor':i===0?'start':i===47?'end':'middle',class:'chart-label'},timeLabel(hours[i].end_utc))));
  group.append(svg('text',{x:676,y:279,'text-anchor':'end',class:'chart-label'},'Measurement interval end · UTC · last 48 hours'));
}
export function liveStatus(data,now=Date.now()) {
  if(data.status==='error')return 'Refresh failed';if(!data.latest)return 'Unavailable';
  return now-Date.parse(data.latest.end_utc)>data.freshness_limit_hours*3600000?'Delayed / stale':'Recent report';
}
async function refresh() {
  if(!selected||!active)return;const id=++request,station=selected;
  $('live-station').textContent=`${cityName(station)} · ${displayName(station)} · ${countryName(station.country)}`;
  $('live-quality').textContent='PM2.5 band unavailable';$('live-quality').className='small-tag aq-badge aq-unknown';
  $('live-value').textContent='—';$('live-badge').textContent='Loading';$('live-message').textContent='Checking the latest EEA report…';$('live-fetched').textContent='';$('live-rows').replaceChildren();$('live-chart-content').replaceChildren();$('live-qc').textContent='';$('refresh-live').disabled=true;
  try {
    const data=await fetchReading(station,{force:true});if(id!==request)return;
    if(data.status==='error'&&!data.latest)throw new Error(data.reason||'The live-data service could not be refreshed.');
    const band=readingBand(data);$('live-quality').className=`small-tag aq-badge aq-${band.key}`;$('live-quality').textContent=band.key==='unknown'?'PM2.5 band unavailable':`${band.label} · PM2.5`;
    $('live-value').textContent=numberLabel(data.latest?.pm25??null);$('live-badge').textContent=liveStatus(data);
    const latest=data.latest;const age=latest?Math.max(0,(Date.now()-Date.parse(latest.end_utc))/3600000):null;
    $('live-message').textContent=latest?`Last completed measurement: ${dateLabel(latest.end_utc)} ${timeLabel(latest.end_utc)} UTC · ${age.toFixed(1)} hours old.${data.status==='error'?' Refresh failed; this is a retained older reading.':''}`:data.reason||'No valid recent measurements are available for this station.';
    $('live-fetched').textContent=data.fetched_at_utc?`Source checked ${dateLabel(data.fetched_at_utc)} ${timeLabel(data.fetched_at_utc)} UTC. Automatic checks every 15 minutes while this view is open.`:'No successful source fetch yet.';
    plot(data.hours);
    $('live-rows').replaceChildren(...data.hours.map(h=>{const tr=document.createElement('tr');for(const text of [`${dateLabel(h.end_utc)} ${timeLabel(h.end_utc)}`,numberLabel(h.pm25)]){const td=document.createElement('td');td.textContent=text;tr.append(td);}return tr;}));
    $('live-qc').textContent='Only reported hourly PM2.5 with Validity = 1, non-negative values and a completed measurement interval is shown. Missing hours remain gaps. EEA UTD reports are provisional, not annual validated data.';
  } catch(error) {if(id!==request)return;$('live-badge').textContent='Unavailable';$('live-message').textContent=error.message;}
  finally{if(id===request)$('refresh-live').disabled=false;}
}
export function selectLiveStation(station){selected=station;request++;if(active)refresh();}
export function setLiveMode(value) {
  active=value;request++;$('live-panel').hidden=!active;$('history-panel').hidden=active;
  $('status').hidden=active;
  $('show-live').setAttribute('aria-pressed',String(active));$('show-history').setAttribute('aria-pressed',String(!active));
  const url=new URL(location.href);url.searchParams.set('view',active?'live':'history');history.replaceState(null,'',url);
  if(active)refresh();
}
$('refresh-live').addEventListener('click',refresh);
setInterval(()=>{if(!document.hidden)refresh();},15*60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
