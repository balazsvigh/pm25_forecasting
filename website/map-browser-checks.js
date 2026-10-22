const frame=document.getElementById('app'),result=document.getElementById('result'),reports=[];
const assert=(ok,message)=>{if(!ok)throw new Error(message);};
async function until(check,label){const deadline=Date.now()+15000;while(!check()){if(Date.now()>deadline)throw new Error('Timed out: '+label);await new Promise(r=>setTimeout(r,30));}}
const pause=()=>new Promise(r=>setTimeout(r,150));
async function main(){
 await until(()=>frame.contentDocument?.getElementById('hourly-rows')?.children.length===24,'archive loaded');
 const doc=frame.contentDocument,win=frame.contentWindow,$=id=>doc.getElementById(id),map=$('station-map');
 const ids=()=>[...$('map-markers').children].flatMap(n=>n.dataset.members.split('|'));
 assert(ids().length===8&&new Set(ids()).size===8,'Clustered map lost a demo station');
 assert($('map-layer').value==='street','Street layer is not the default');
 assert($('map-tiles').firstElementChild.getAttribute('href').startsWith('https://tile.openstreetmap.org/'),'Street tiles missing');
 assert(!$('street-attribution').hidden&&$('map-attribution').hidden,'Street attribution incorrect');
 assert([...doc.querySelectorAll('.marker-value')].every(n=>n.textContent==='—'),'Missing live data must remain unknown, not historical values');
 assert($('map-grid').getAttribute('visibility')==='hidden','Grid overlays street map');
 reports.push('PASS Street default/attribution, eight represented stations and numeric missing-data markers');
 const selected=()=>[...$('map-markers').children].find(n=>n.dataset.members.split('|').includes($('station').value));
 const position=()=>selected()?.getAttribute('transform');
 const level=()=>Number($('map-tiles').firstElementChild.getAttribute('href').split('/')[3]);
 const scale=()=>(Number($('map-tiles').firstElementChild.getAttribute('width'))-.2)*2**level()/360;
 let previous=level();map.dispatchEvent(new win.KeyboardEvent('keydown',{key:'+',bubbles:true,cancelable:true}));assert(level()>previous,'Keyboard zoom failed');
 $('zoom-station').click();const before=position(),coords=before.match(/translate\(([^,]+),([^\)]+)\)/).slice(1).map(Number),rect=map.getBoundingClientRect();
 const wheel=new win.WheelEvent('wheel',{clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2,deltaY:-300,bubbles:true,cancelable:true});
 const cursor=map.createSVGPoint();cursor.x=wheel.clientX;cursor.y=wheel.clientY;const anchor=cursor.matrixTransform(map.getScreenCTM().inverse()),oldScale=scale();
 map.dispatchEvent(wheel);await until(()=>scale()>oldScale,'wheel repaint');assert(wheel.defaultPrevented,'Wheel scroll escaped map');
 const after=position().match(/translate\(([^,]+),([^\)]+)\)/).slice(1).map(Number),factor=scale()/oldScale;
 assert(Math.hypot(after[0]-(anchor.x+(coords[0]-anchor.x)*factor),after[1]-(anchor.y+(coords[1]-anchor.y)*factor))<1e-5,'Wheel anchor moved');
 reports.push('PASS Keyboard and cursor-anchored wheel zoom');
 $('reset-map').click();previous=level();map.dispatchEvent(new win.MouseEvent('dblclick',{clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2,bubbles:true,cancelable:true}));await until(()=>level()>previous,'double-click zoom');
 $('zoom-station').click();assert(position().startsWith('translate(330,225)'),'Selected station not centred');
 const capture=map.setPointerCapture;map.setPointerCapture=()=>{};
 const point=(x,y)=>{const p=map.createSVGPoint();p.x=x;p.y=y;return p.matrixTransform(map.getScreenCTM());};
 const pointer=(type,id,x,y,pointerType='touch')=>{const p=point(x,y);map.dispatchEvent(new win.PointerEvent(type,{pointerId:id,pointerType,clientX:p.x,clientY:p.y,bubbles:true,button:0,cancelable:true}));};
 const panBefore=position();pointer('pointerdown',1,330,225,'mouse');pointer('pointermove',1,390,245,'mouse');pointer('pointerup',1,390,245,'mouse');assert(position()!==panBefore,'Drag did not pan');
 $('reset-map').click();previous=level();pointer('pointerdown',2,280,225);pointer('pointerdown',3,380,225);pointer('pointermove',3,500,225);pointer('pointerup',3,500,225);pointer('pointerup',2,280,225);assert(level()>previous,'Pinch did not zoom');map.setPointerCapture=capture;
 reports.push('PASS Double-click, selected-station centring, drag and pinch');
 $('map-layer').value='satellite';$('map-layer').dispatchEvent(new win.Event('change'));assert($('map-tiles').firstElementChild.getAttribute('href').includes('s2cloudless_3857'),'Optional satellite missing');assert(!$('map-attribution').hidden&&$('street-attribution').hidden,'Satellite attribution incorrect');
 $('map-layer').value='coordinates';$('map-layer').dispatchEvent(new win.Event('change'));assert($('map-tiles').children.length===0&&$('map-grid').getAttribute('visibility')==='visible','Offline fallback failed');
 reports.push('PASS Satellite option, correct source attribution and offline fallback');
 $('station').value='PL0008A';$('station').dispatchEvent(new win.Event('change'));$('zoom-station').click();const marker=doc.querySelector('[data-station="PL0008A"]');marker.dispatchEvent(new win.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));assert($('map-selected-name').textContent==='Katowice','Station selection failed');
 for(const width of [390,800,1300]){frame.width=width;await pause();assert(doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1,'Overflow at '+width);}
 reports.push('PASS Keyboard station selection and 390/800/1300px layouts');
}
main().then(()=>{result.dataset.status='passed';result.textContent=reports.join('\n')+'\nALL MAP CHECKS PASSED';}).catch(error=>{result.dataset.status='failed';result.textContent=reports.join('\n')+'\nFAIL '+error.stack;});
