const frame=document.getElementById('app'),output=document.getElementById('results'),passed=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label){const end=Date.now()+45000;while(!fn()){if(Date.now()>end)throw new Error('Timed out: '+label);await sleep(50);}}
function check(value,label){if(!value)throw new Error(label);passed.push('PASS '+label);}
try{
 await until(()=>frame.contentDocument?.getElementById('station-count')?.textContent==='298','catalog');const d=frame.contentDocument,w=frame.contentWindow,$=id=>d.getElementById(id);
 await until(()=>$('prospective-status').textContent==='Forecast ready','saved real forecast');
 check((await(await w.fetch('/api/session')).json()).can_write===false,'anonymous preview has read-only access');
 check($('owner-tools').hidden&&$('service-panel').hidden&&$('accuracy-panel').hidden,'operational panels absent from public view');
 check($('generate-forecast').hidden&&$('generate-forecast').disabled,'owner actions absent from public view');
 check(!w.performance.getEntriesByType('resource').some(r=>/\/api\/(service-status|accuracy)(\?|$)/.test(r.name)),'public view does not fetch maintenance diagnostics');
 check(!/Frozen TCN|Calibration not fitted|Service status|ERA5|W2|Owner sign-in/i.test(d.body.innerText),'public copy excludes implementation and assignment details');
 check($('prospective-provenance').textContent.includes('Updated ')&&$('prospective-provenance').textContent.includes('UTC')&&!$('prospective-summary').hidden,'update time and future summary retained');
 check(d.querySelector('#prospective-panel .quality-note').textContent.includes('Experimental forecast'),'essential forecast caveat retained');
 $('map-data').value='forecast';$('map-data').dispatchEvent(new w.Event('change'));await until(()=>!$('map-lead').disabled&&$('map-forecast-note').textContent.includes('Issued '),'forecast timeline');$('map-lead').value='24';$('map-lead').dispatchEvent(new w.Event('input'));check($('map-target-time').textContent.includes('+24h'),'forecast map timeline still works');
 $('show-history').click();await until(()=>$('hourly-rows').children.length===24,'historical data');check(!$('history-panel').hidden&&!d.querySelector('.unavailable'),'past forecasts retained without empty probability card');
 for(const width of[390,800,1300]){frame.width=width;await sleep(200);check(d.documentElement.scrollWidth<=width+2,'no overflow at '+width+'px');}
 output.textContent='ALL PASSED\n'+passed.join('\n');
}catch(error){output.textContent='FAILED '+error.stack+'\n'+passed.join('\n');}
