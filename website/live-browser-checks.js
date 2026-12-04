import {readingBand,BANDS} from '/air-quality.js';
const result=document.getElementById('result'),frame=document.getElementById('app'),reports=[];
const assert=(ok,message)=>{if(!ok)throw new Error(message);};
async function until(check,label){const deadline=Date.now()+65000;while(!check()){if(Date.now()>deadline)throw new Error('Timed out: '+label);await new Promise(r=>setTimeout(r,40));}}
async function main(){
 await until(()=>frame.contentDocument?.getElementById('live-fetched')?.textContent.includes('Source checked'),'initial EEA live reading');
 const doc=frame.contentDocument,win=frame.contentWindow,$=id=>doc.getElementById(id);
 const reported=new Map();doc.addEventListener('pm25-reading',event=>reported.set(event.detail.station.station_id,event.detail));
 assert(!$('live-panel').hidden && $('history-panel').hidden,'Live/historical views mixed');
 assert($('live-station').textContent.includes('Cottbus'),'Wrong initial live station');
 reports.push('PASS Live is default; station identity, latest report and source timestamp displayed');
 await until(()=>$('map-state').textContent.includes('tiles loaded') || $('map-state').textContent.includes('unavailable'),'satellite tiles');
 assert($('map-tiles').children.length>0 && $('map-state').textContent.includes('tiles loaded'),'Satellite imagery did not load');
 assert(!$('map-attribution').hidden && $('map-attribution').textContent.includes('2016'),'Satellite date/license missing');
 $('map-layer').value='coordinates';$('map-layer').dispatchEvent(new win.Event('change'));assert($('map-tiles').children.length===0 && $('map-attribution').hidden,'Offline map fallback failed');
 $('map-layer').value='satellite';$('map-layer').dispatchEvent(new win.Event('change'));
 reports.push('PASS Real satellite tiles load, dated attribution visible, offline fallback works');
 for(const station of ['DEBB044','PL0008A','RO0065A','SI0001A','SK0008A','AT0ILL1','CZ0ALEG','HR0005A']){
   const city=JSON.parse(await(await fetch('/places.json')).text()).stations[station].city;
   $('station').value=station;$('station').dispatchEvent(new win.Event('change'));
   await until(()=>$('live-station').textContent.includes(city) && !$('refresh-live').disabled,station);
   const expected=reported.get(station);assert(expected,'No live feed response for selected station');
   assert($('live-value').textContent===(expected.latest?expected.latest.pm25.toFixed(1):expected.status==='error'?'—':'Missing'),'Live value differs from feed');
   assert($('live-rows').children.length===expected.hours.length,'Missing hourly table rows');
   if(!expected.latest)assert($('live-badge').textContent==='Unavailable','Missing source shown as live data');
   const marker=doc.querySelector(`[data-station="${station}"]`);
   assert(marker.querySelector('text').textContent===city,'City map label wrong');
   assert(marker.dataset.band===readingBand(expected).key,'Marker colour differs from latest measurement');
   assert(!marker.querySelector('text').textContent.includes(station),'Station code leaked into city label');
   reports.push(`PASS ${station}: backend/UI agreement, ${expected.status}, measurement count ${expected.hours.filter(h=>h.pm25!==null).length}`);
 }
 assert($('aq-legend').children.length===7,'Incomplete colour legend');
 const colourFixture=await(await fetch('/api/live?station=DEBB044')).json();
 $('station').value='DEBB044';$('station').dispatchEvent(new win.Event('change'));
 await until(()=>!$('refresh-live').disabled,'selected colour checks');
 const values=[0,10,20,75,110,200],rgb=hex=>`rgb(${[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)).join(', ')})`;
 for(let i=0;i<BANDS.length;i++){
   const data=structuredClone(colourFixture);data.status='recent';data.latest.pm25=values[i];data.latest.end_utc=new Date(Date.now()-3600000).toISOString();
   doc.dispatchEvent(new win.CustomEvent('pm25-reading',{detail:data}));
   const marker=doc.querySelector('[data-station="DEBB044"]');
   assert(marker.dataset.band===BANDS[i].key,'Wrong injected band');
   assert(win.getComputedStyle(marker.querySelector('.pin')).fill===rgb(BANDS[i].colour),'Selected marker overrides measurement colour');
 }
 for(const change of [{latest:null},{status:'error'},{latest:{...colourFixture.latest,end_utc:new Date(Date.now()-20*3600000).toISOString()}}]){
   doc.dispatchEvent(new win.CustomEvent('pm25-reading',{detail:{...colourFixture,...change}}));
   assert(doc.querySelector('[data-station="DEBB044"]').dataset.band==='unknown','Missing/stale/error reading falsely coloured');
 }
 doc.dispatchEvent(new win.CustomEvent('pm25-reading',{detail:colourFixture}));
 reports.push('PASS City labels and seven-item legend; all six actual CSS colours; selected/missing/stale/error handling');
 const original=win.fetch;
 const fixture=await(await fetch('/api/live?station=DEBB044')).json();
 const old=structuredClone(fixture);old.latest.end_utc=new Date(Date.now()-20*3600000).toISOString();old.status='recent';
 win.fetch=async(url,options)=>String(url).includes('/api/live')?new win.Response(JSON.stringify(old),{headers:{'content-type':'application/json'}}):original(url,options);
 $('station').value='DEBB044';$('station').dispatchEvent(new win.Event('change'));await until(()=>!$('refresh-live').disabled,'stale timestamp rendering');
 assert($('live-badge').textContent==='Delayed / stale','Fresh fetch incorrectly made old measurement recent');
 win.fetch=async(url,options)=>String(url).includes('/api/live')?Promise.reject(new Error('Simulated offline request')):original(url,options);
 $('refresh-live').click();await until(()=>!$('refresh-live').disabled,'failed fetch rendering');
 assert($('live-badge').textContent==='Unavailable' && $('live-value').textContent==='—' && $('live-rows').children.length===0,'Failed fetch leaked old live values');
 win.fetch=original;$('refresh-live').click();await until(()=>!$('refresh-live').disabled,'live recovery');assert($('live-value').textContent===fixture.latest.pm25.toFixed(1),'Refresh did not recover');
 reports.push('PASS Measurement age overrides fresh-fetch label; request failure clears stale UI; retry recovers');
 $('show-history').click();assert($('live-panel').hidden && !$('history-panel').hidden,'Historical view did not restore');
 await until(()=>$('hourly-rows').children.length===24,'historical table');
 assert(!doc.querySelector('.unavailable')&&doc.querySelector('.historical-metrics').children.length===2,'Empty probability card leaked into interface');$('show-live').click();
 for(const width of [390,800,1300]){frame.width=width;await new Promise(r=>setTimeout(r,80));assert(doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1,`Overflow at ${width}`);}
 reports.push('PASS Historical view preserved, probabilities unavailable, live layouts fit 390/800/1300 pixels');
}
main().then(()=>{result.dataset.status='passed';result.textContent=reports.join('\n')+'\nALL LIVE CHECKS PASSED';document.title='PASS · Live website checks';}).catch(error=>{result.dataset.status='failed';result.textContent=reports.join('\n')+'\nFAIL '+error.stack;document.title='FAIL · Live website checks';});
