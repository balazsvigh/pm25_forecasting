const frame=document.getElementById('app'),out=document.getElementById('results'),reports=[];
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,ms=60000){const end=Date.now()+ms;while(!fn()){if(Date.now()>end)throw new Error('Timed out: '+label);await pause(50);}}
const check=(condition,label)=>{if(!condition)throw new Error(label);reports.push('PASS '+label);};
try{
 await until(()=>frame.contentDocument?.getElementById('station-count')?.textContent==='298','network catalogue');
 const d=frame.contentDocument,w=frame.contentWindow,$=id=>d.getElementById(id),markers=()=>[...$('map-markers').children];
 await until(()=>!$('refresh-map').disabled,'initial real station refresh');
 check($('map-layer').value==='street'&&$('map-tiles').firstElementChild.getAttribute('href').startsWith('https://tile.openstreetmap.org/'),'street map is default');
 check(markers().length<40,'wide overview groups 298 stations into readable circles');
 check(markers().flatMap(n=>n.dataset.members.split('|')).length===298,'every configured station represented once');
 check([...d.querySelectorAll('.marker-value')].every(n=>/^\d+$|^—$/.test(n.textContent)),'circle labels contain values, not station or country codes');
 // Synthetic test readings exercise exact aggregate rendering, not persisted or published.
 const catalog=(await(await w.fetch('/api/stations')).json()).stations,byId=new Map(),now=new Date().toISOString();
 catalog.forEach((s,i)=>byId.set(s.station_id,{kind:'eea_provisional_station_observations',station:s,units:'µg/m³',hours:[],status:'recent',freshness_limit_hours:6,fetched_at_utc:now,latest:{pm25:i===0?0:(i%41)+1,end_utc:now}}));
 const first=catalog[0];byId.get(catalog[1].station_id).status='error';byId.get(catalog[2].station_id).latest.end_utc=new Date(Date.now()-7*3600000).toISOString();
 const original=w.fetch.bind(w);w.fetch=async(input,options)=>{const u=new URL(String(input),w.location.href);if(u.pathname==='/api/live')return new w.Response(JSON.stringify(byId.get(u.searchParams.get('station'))),{headers:{'content-type':'application/json'}});if(u.pathname==='/api/network')return new w.Response('{"stations":[]}',{headers:{'content-type':'application/json'}});return original(input,options);};
 for(const data of byId.values())d.dispatchEvent(new w.CustomEvent('pm25-reading',{detail:data}));
 const cluster=markers().find(n=>n.dataset.members.split('|').length>4),ids=cluster.dataset.members.split('|'),valid=ids.map(id=>byId.get(id)).filter(r=>r.status!=='error'&&Date.now()-Date.parse(r.latest.end_utc)<=6*3600000),mean=valid.reduce((n,r)=>n+r.latest.pm25,0)/valid.length;
 check(cluster.querySelector('.marker-value').textContent===String(Math.round(mean)),'cluster number is the mean of valid recent reports');
 check(cluster.querySelector('.marker-support').textContent===`${valid.length}/${ids.length}`,'cluster reports valid/total support');
 check($('map-shading').querySelectorAll('circle').length>0,'station-based colour shading appears');
 $('map-shading-toggle').click();check($('map-shading').querySelectorAll('circle').length===0,'colour layer can be turned off');$('map-shading-toggle').click();
 cluster.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
 check(!$('cluster-panel').hidden&&$('cluster-stations').children.length===ids.length,'cluster drill-down exposes every member, including unavailable reports');
 check($('cluster-summary').textContent.includes('Range')&&$('cluster-summary').textContent.includes(mean.toFixed(1)),'drill-down shows exact mean and range');
 const button=$('cluster-stations').querySelector('button');button.click();await until(()=>$('cluster-panel').hidden,'member selection');
 check($('map-markers').querySelector('[data-station]')!==null,'zooming in resolves individual numbered stations');
 check(w.location.search.includes('station='+$('station').value),'selected station share URL stays current');
 for(const width of [390,800,1300]){frame.width=width;await pause(250);check(d.documentElement.scrollWidth<=width+2,'no overflow at '+width+'px');}
 out.textContent='ALL PASSED\n'+reports.join('\n');
}catch(e){out.textContent='FAILED '+e.stack+'\n'+reports.join('\n');}
