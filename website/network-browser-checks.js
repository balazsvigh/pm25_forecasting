const frame=document.getElementById('app'),out=document.getElementById('results');const results=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,ms=45000){const end=Date.now()+ms;while(!fn()){if(Date.now()>end)throw new Error('Timed out');await sleep(100);}}
const check=(condition,label)=>{if(!condition)throw new Error(label);results.push('PASS '+label);};
try{
 await until(()=>frame.contentDocument?.getElementById('station-count')?.textContent==='298');const d=frame.contentDocument,w=frame.contentWindow;
 check(d.getElementById('station').options.length===298,'298 trained station choices');
 check(!d.getElementById('prospective-panel').hidden&&d.getElementById('history-panel').hidden&&d.getElementById('live-panel').hidden,'prospective tab is separate from measurements and archive');
 await until(()=>!d.getElementById('generate-forecast').disabled);d.getElementById('generate-forecast').click();
 await until(()=>!d.getElementById('generate-forecast').disabled,60000);
 check(d.getElementById('prospective-status').textContent==='Experimental forecast','real live-data forecast issued');
 check(d.getElementById('prospective-rows').children.length===24,'24 future forecast rows');
 const summary=await(await w.fetch('/api/network')).json();check(summary.stations.some(s=>s.station_id==='DEBB044'&&s.latest_observation),'durable network summary retains observed measurement');
 check(d.getElementById('prospective-chart-content').querySelector('path')?.getAttribute('d').includes('L'),'forecast chart rendered');
 check(d.getElementById('prospective-provenance').textContent.includes('not an exact 08:00'),'honest generation timing');
 d.getElementById('station').value='PL0048A';d.getElementById('station').dispatchEvent(new w.Event('change'));
 await until(()=>d.getElementById('station-meta').textContent.includes('No historical demo'));
 check(d.getElementById('hourly-rows').children.length===0,'new stations do not inherit archived demo forecasts');
 for(const width of [390,800,1300]){frame.width=width;await sleep(150);check(d.documentElement.scrollWidth<=width+2,'no overflow at '+width+'px');}
 out.textContent='ALL PASSED\n'+results.join('\n');
}catch(e){out.textContent='FAILED '+e.stack+'\n'+results.join('\n');}
