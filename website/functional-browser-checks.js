const frame=document.getElementById('app'),out=document.getElementById('results'),passed=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,ms=45000){const end=Date.now()+ms;while(!fn()){if(Date.now()>end)throw new Error('Timed out: '+label);await sleep(50);}}
const check=(v,label)=>{if(!v)throw new Error(label);passed.push('PASS '+label);};
try{
 await until(()=>frame.contentDocument?.getElementById('station-count')?.textContent==='298','catalogue');const d=frame.contentDocument,w=frame.contentWindow,$=id=>d.getElementById(id);
 await until(()=>$('service-summary').textContent.includes('paused'),'paused schedule status');check(!$('service-panel').hidden&&!$('owner-tools').hidden&&!$('owner-tools').open,'owner tools available but collapsed');check($('runtime-mode-title').textContent.includes('Live measurements'),'live mode identified correctly');check($('service-summary').textContent.includes('paused'),'existing paused daily task is explicit');
 $('station-search').value='katowice';$('station-search').dispatchEvent(new w.Event('input'));check([...$('station').options].length>0&&[...$('station').options].every(o=>o.textContent.toLowerCase().includes('katowice')),'city search filters choices');
 $('station-search').value='no-such-municipality-xyz';$('station-search').dispatchEvent(new w.Event('input'));check($('station').disabled&&$('station').options.length===0,'empty search is safe');$('station-search').value='';$('station-search').dispatchEvent(new w.Event('input'));
 $('save-place').click();check([...$('saved-places').options].some(o=>o.value==='DEBB044'),'place saved on device');$('saved-places').value='DEBB044';$('remove-place').click();check(![...$('saved-places').options].some(o=>o.value==='DEBB044'),'saved place removable');
 $('map-data').value='forecast';$('map-data').dispatchEvent(new w.Event('change'));
 await until(()=>!$('map-lead').disabled&&$('map-forecast-note').textContent.includes('Issued '),'indexed real forecast cohort');
 check(!$('map-forecast-controls').hidden&&$('map-cohort').options.length>=1,'forecast cohort selector and timeline visible');
 const values=()=>[...d.querySelectorAll('.marker-value')].map(n=>n.textContent);
 $('map-lead').value='1';$('map-lead').dispatchEvent(new w.Event('input'));const first=values();check($('map-target-time').textContent.includes('+1h'),'hour 1 target label');
 $('map-lead').value='24';$('map-lead').dispatchEvent(new w.Event('input'));check($('map-target-time').textContent.includes('+24h'),'hour 24 target label');check(first.join('|')!==values().join('|'),'map values change with forecast hour');
 check($('map-data-status').textContent.includes('forecast for this hour'),'map provenance and missing-forecast semantics explicit');
 await until(()=>!$('prospective-summary').hidden,'fresh summary cards');check($('forecast-next6-support').textContent.includes('/6')&&$('forecast-next24-support').textContent.includes('/24')&&$('forecast-peak-time').textContent.includes('UTC'),'future averages and peak time visible');
 $('share-map').click();const url=new URL($('share-url').value);check(url.searchParams.get('lead')==='24'&&url.searchParams.get('map')==='forecast'&&url.searchParams.has('z')&&url.searchParams.has('cohort'),'share URL carries extent/source/cohort/hour');
 // Endpoint summaries use deterministic browser-only test metrics, never production writes.
 const original=w.fetch.bind(w);w.fetch=async(input,options)=>{const u=new URL(String(input),w.location.href);if(u.pathname==='/api/accuracy')return new w.Response(JSON.stringify({evaluated_runs:2,latest_evaluation_utc:new Date().toISOString(),include_partial:u.searchParams.get('partial')==='1',protocols:{rolling_experimental:{runs:2,partial_runs:1,observed_hours:4,eligible_hours:6,model:{n:4,mae:2,rmse:3,bias:-1,negative:1,events:{25:{tp:1,fn:1,precision:.5,recall:.5,false_positive_rate:.25}}},persistence:{n:4,mae:4,rmse:5,bias:1,negative:0,events:{25:{tp:0,fn:2,precision:null,recall:0,false_positive_rate:0}}},countries:{},horizons:{},concentrations:{},rises:{}}}}),{headers:{'content-type':'application/json'}});return original(input,options);};
 $('accuracy-partial').click();await until(()=>$('accuracy-overall').children.length===2,'accuracy rows');check($('accuracy-overall').children[0].children[2].textContent==='2.00'&&$('accuracy-overall').children[1].children[2].textContent==='4.00','paired TCN/persistence scores rendered');check($('accuracy-message').textContent.includes('Partial windows included'),'partial accuracy windows labelled');check($('accuracy-events').children.length===2,'elevated detection metrics rendered');
 for(const width of [390,800,1300]){frame.width=width;await sleep(200);check(d.documentElement.scrollWidth<=width+2,'no overflow at '+width+'px');}
 out.textContent='ALL PASSED\n'+passed.join('\n');
}catch(e){out.textContent='FAILED '+e.stack+'\n'+passed.join('\n');}
