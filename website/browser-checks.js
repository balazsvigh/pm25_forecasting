import {linePath, numberLabel, mean, project, fitView, validateForecast, dateLabel, timeLabel} from './data.js';
const result = document.getElementById('result'), frame = document.getElementById('app');
const reports = [];
function assert(condition, message) { if (!condition) throw new Error(message); }
function test(name, callback) { callback(); reports.push(`PASS ${name}`); }
function rejects(callback) { let rejected=false; try { callback(); } catch { rejected=true; } assert(rejected,'Expected contract rejection'); }
async function until(callback, description) {
  const deadline=Date.now()+15000;
  while (!callback()) { if (Date.now()>deadline) throw new Error(`Timed out: ${description}`); await new Promise(resolve=>setTimeout(resolve,25)); }
}
async function main() {
  const manifest=await (await fetch('dist/data/manifest.json')).json();
  const catalog=await (await fetch('dist/data/stations.json')).json();
  const entry=manifest.forecasts[0], fixture=await (await fetch(`dist/data/${entry.url}`)).json();
  test('Missing values break curves; zero and negative values stay visible',()=> {
    const path=linePath([0,2,null,-1,4],i=>i,v=>v);
    assert(path==='M0.00,0.00 L1.00,2.00  M3.00,-1.00 L4.00,4.00','Gap/zero/negative path changed');
    assert(numberLabel(null)==='Missing' && numberLabel(0)==='0.0' && mean([])===null,'Missing incorrectly treated as zero');
  });
  test('UTC formatting ignores local timezone and handles next day',()=> {
    assert(timeLabel('2025-02-16T08:00:00Z')==='08:00','Wrong UTC hour');
    assert(dateLabel('2025-02-16T00:00:00Z').includes('16 Feb 2025'),'Wrong UTC day');
  });
  test('Contract accepts source; rejects wrong first hour, missing mask and fake probability',()=> {
    validateForecast(fixture,entry,manifest);
    for (const mutate of [d=>d.hours[0].target_time_utc=d.issue_time_utc,d=>d.hours[0].observed_pm25=null,d=>d.hours[0].exceedance_probability=0,d=>d.hours[0].predicted_pm25=null]) {
      const copy=structuredClone(fixture); mutate(copy); rejects(()=>validateForecast(copy,entry,manifest));
    }
  });
  test('Projection preserves east/north and fits every exported station',()=> {
    const view=fitView(catalog.stations), a=project({latitude:47,longitude:15},view), east=project({latitude:47,longitude:16},view), north=project({latitude:48,longitude:15},view);
    assert(east[0]>a[0] && north[1]<a[1],'Projection direction incorrect');
    catalog.stations.forEach(s=>{const [x,y]=project(s,view); assert(x>30&&x<630&&y>30&&y<420,'Station outside map');});
  });
  await until(()=>frame.contentDocument?.getElementById('forecast-panel')?.getAttribute('aria-busy')==='false' && frame.contentDocument?.getElementById('hourly-rows')?.children.length===24,'initial forecast');
  const doc=frame.contentDocument, win=frame.contentWindow, get=id=>doc.getElementById(id);
  assert(get('error').hidden,'Initial load error');
  assert(get('runtime-mode-title').textContent.includes('Historical demonstration'),'Static mode incorrectly labelled live');
  assert(get('show-live').disabled&&get('show-forecast').disabled,'Static mode exposes nonfunctional live actions');
  assert([...get('map-markers').children].flatMap(n=>n.dataset.members.split('|')).length===catalog.stations.length,'Missing map markers');
  reports.push('PASS Initial load, geographic markers and historical notice');
  for (const item of manifest.forecasts) {
    const data=await (await fetch(`dist/data/${item.url}`)).json();
    get('country').value='all'; get('country').dispatchEvent(new win.Event('change'));
    get('station').value=item.station_id; get('station').dispatchEvent(new win.Event('change'));
    get('issue-date').value=item.issue_time_utc.slice(0,10); get('issue-date').dispatchEvent(new win.Event('change'));
    await until(()=>get('forecast-panel').getAttribute('aria-busy')==='false' && get('download').getAttribute('download')===`${item.forecast_id}.json`,item.forecast_id);
    assert(get('error').hidden,`Error loading ${item.forecast_id}`);
    const rows=[...get('hourly-rows').children]; assert(rows.length===24,'Wrong hourly count');
    data.hours.forEach((h,i)=> {
      assert(rows[i].children[2].textContent.startsWith(numberLabel(h.predicted_pm25)),'Forecast altered');
      assert(rows[i].children[3].textContent===numberLabel(h.observed_pm25),'Missing/zero observation altered');
    });
    const observed=data.hours.filter(h=>h.observed_pm25!==null);
    assert(doc.querySelectorAll('.observed-dot').length===observed.length,'Missing observations plotted as values');
    assert(get('observed-mean').textContent===numberLabel(mean(observed.map(h=>h.observed_pm25))),'Wrong observed mean denominator');
    assert(get('forecast-mean').textContent===numberLabel(mean(data.hours.map(h=>h.predicted_pm25))),'Wrong forecast mean');
    get('hour').value='24'; get('hour').dispatchEvent(new win.Event('input'));
    assert(get('hour-detail').textContent.startsWith('+24h'),'Slider wrong lead');
    assert(get('hour-readout').textContent.endsWith('08:00 UTC'),'Last target hour not next-day 08 UTC');
    reports.push(`PASS ${item.forecast_id}: table/chart/means/UTC/download`);
  }
  get('country').value='DE'; get('country').dispatchEvent(new win.Event('change'));
  await until(()=>get('forecast-panel').getAttribute('aria-busy')==='false','country selection');
  assert([...get('station').options].every(o=>o.value.startsWith('DE')) && get('map-markers').children.length===1,'Country filter failed');
  get('country').value='all'; get('country').dispatchEvent(new win.Event('change'));
  get('station').value='PL0008A';get('station').dispatchEvent(new win.Event('change'));get('zoom-station').click();
  const marker=doc.querySelector('[data-station="PL0008A"]');
  marker.dispatchEvent(new win.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(()=>get('forecast-panel').getAttribute('aria-busy')==='false','map keyboard selection');
  assert(get('station').value==='PL0008A' && frame.contentWindow.location.search.includes('station=PL0008A'),'Map keyboard selection/URL failed');
  const before=get('map-tiles').firstElementChild.getAttribute('width'); get('zoom-in').click();
  assert(get('map-tiles').firstElementChild.getAttribute('width')!==before,'Zoom did not change map'); get('reset-map').click();
  reports.push('PASS Country filter, keyboard marker selection, URL state and zoom/reset');
  for (const width of [390,800,1300]) {
    frame.width=String(width); await new Promise(resolve=>setTimeout(resolve,80));
    assert(doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1,`Horizontal overflow at ${width}px`);
    assert(get('chart').getBoundingClientRect().width>200,`Chart too narrow at ${width}px`);
  }
  reports.push('PASS Responsive layouts at 390, 800 and 1300 CSS pixels');
  // Out-of-order responses must never replace the newest station, even on rapid changes.
  get('station').value='AT0ILL1'; get('station').dispatchEvent(new win.Event('change'));
  get('station').value='RO0065A'; get('station').dispatchEvent(new win.Event('change'));
  await until(()=>get('forecast-panel').getAttribute('aria-busy')==='false','rapid selection');
  assert(get('download').getAttribute('download').startsWith('RO0065A_'),'Stale forecast won request race');
  reports.push('PASS Rapid station changes preserve current selection');
  // Reload exercises bookmarked state and clears the application cache for a real failure/retry check.
  frame.src='dist/?station=RO0065A&date=2025-11-15&view=history';
  await new Promise(resolve=>frame.addEventListener('load',resolve,{once:true}));
  await until(()=>frame.contentDocument.getElementById('download').getAttribute('download')==='RO0065A_2025-11-15.json','bookmarked forecast');
  const newWin=frame.contentWindow, newGet=id=>frame.contentDocument.getElementById(id), originalFetch=newWin.fetch;
  assert(newGet('station').value==='RO0065A' && newGet('issue-date').value==='2025-11-15','Bookmark state lost');
  newWin.fetch=()=>Promise.reject(new Error('Simulated unavailable archive'));
  newGet('station').value='DEBB044'; newGet('station').dispatchEvent(new newWin.Event('change'));
  await until(()=>!newGet('error').hidden,'visible fetch failure');
  assert(newGet('hourly-rows').children.length===0 && !newGet('download').hasAttribute('href') && newGet('forecast-mean').textContent==='—','Old forecast leaked after failure');
  newWin.fetch=originalFetch;
  newGet('retry').click();
  await until(()=>newGet('download').getAttribute('download')==='DEBB044_2025-11-15.json','retry recovery');
  assert(newGet('error').hidden,'Error remained after recovery');
  reports.push('PASS Bookmarked station/date, failure clears stale data, retry recovers');
}
main().then(()=>{result.dataset.status='passed'; result.textContent=`${reports.join('\n')}\n\nALL CHECKS PASSED`; document.title='PASS · PM2.5 Atlas browser checks';}).catch(error=>{result.dataset.status='failed';result.textContent=`${reports.join('\n')}\nFAIL ${error.stack}`;document.title='FAIL · PM2.5 Atlas browser checks';});
