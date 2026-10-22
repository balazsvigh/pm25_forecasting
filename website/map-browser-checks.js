const frame=document.getElementById('app'),result=document.getElementById('result'),reports=[];
const assert=(ok,message)=>{if(!ok)throw new Error(message);};
async function until(check,label){const deadline=Date.now()+15000;while(!check()){if(Date.now()>deadline)throw new Error('Timed out: '+label);await new Promise(r=>setTimeout(r,30));}}
const pause=()=>new Promise(r=>setTimeout(r,80));
async function main(){
 await until(()=>frame.contentDocument?.getElementById('map-markers')?.children.length===8,'station markers');
 const doc=frame.contentDocument,win=frame.contentWindow,$=id=>doc.getElementById(id),map=$('station-map');
 const catalog=await(await fetch('dist/data/stations.json')).json();
 const places=(await(await fetch('dist/places.json')).json()).stations;
 for(const station of catalog.stations){
  const marker=doc.querySelector(`[data-station="${station.station_id}"]`);assert(marker,'Missing station '+station.station_id);
  const label=marker.querySelector('text').textContent;assert(label===places[station.station_id].city,'Not a city label');
  assert(marker.querySelector('title').textContent.includes(places[station.station_id].city),'Station tooltip missing city');
 }
 assert($('map-grid').getAttribute('visibility')==='hidden','Grid clutter still overlays satellite map');
 reports.push('PASS Eight city labels and human-readable site tooltips, no codes or satellite grid');
 const transform=()=>doc.querySelector(`[data-station="${$('station').value}"]`)?.getAttribute('transform');
 const level=()=>Number($('map-tiles').firstElementChild.getAttribute('href').match(/\/g\/(\d+)\//)[1]);
 const scale=()=>(Number($('map-tiles').firstElementChild.getAttribute('width'))-.2)*2**level()/360;
 let previous=level();map.dispatchEvent(new win.KeyboardEvent('keydown',{key:'+',bubbles:true,cancelable:true}));assert(level()>previous,'Keyboard zoom failed');$('reset-map').click();
 const before=transform(), coords=before.match(/translate\(([^,]+),([^\)]+)\)/).slice(1).map(Number),rect=map.getBoundingClientRect(),ratio=rect.width/660;
 const wheel=new win.WheelEvent('wheel',{clientX:rect.left+coords[0]*ratio,clientY:rect.top+coords[1]*ratio,deltaY:-600,bubbles:true,cancelable:true});
 const cursor=map.createSVGPoint();cursor.x=wheel.clientX;cursor.y=wheel.clientY;const anchor=cursor.matrixTransform(map.getScreenCTM().inverse()),oldScale=scale();
 previous=level();map.dispatchEvent(wheel);await until(()=>level()>previous,'wheel repaint');assert(wheel.defaultPrevented,'Wheel scroll escaped map');assert(level()>previous,'Wheel did not zoom');
 const after=transform().match(/translate\(([^,]+),([^\)]+)\)/).slice(1).map(Number),factor=scale()/oldScale;
 assert(Math.hypot(after[0]-(anchor.x+(coords[0]-anchor.x)*factor),after[1]-(anchor.y+(coords[1]-anchor.y)*factor))<1e-5,'Wheel moved station away from cursor');
 reports.push('PASS Keyboard and wheel zoom; cursor stays over the same geographic point');
 $('reset-map').click();previous=level();map.dispatchEvent(new win.MouseEvent('dblclick',{clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2,bubbles:true,cancelable:true}));await until(()=>level()>previous,'double-click repaint');assert(level()>previous,'Double-click zoom failed');
 $('reset-map').click();$('zoom-station').click();assert(level()>=11,'Zoom-to-station did not reach local imagery');assert(transform()==='translate(330,225)','Zoom-to-station did not center selected station');
 assert($('map-selected-id').textContent===places[$('station').value].site_name,'Selected site label missing');
 reports.push('PASS Double-click zoom and local satellite detail centered on the selected station');
 $('reset-map').click();
 // Synthetic pointer events do not establish native pointer capture; stub only that platform hook.
 const capture=map.setPointerCapture;map.setPointerCapture=()=>{};
 const pointer=(type,id,x,y,pointerType='touch')=>map.dispatchEvent(new win.PointerEvent(type,{pointerId:id,pointerType,clientX:rect.left+x*ratio,clientY:rect.top+y*ratio,bubbles:true,button:0,cancelable:true}));
 const panBefore=transform();pointer('pointerdown',1,330,225,'mouse');pointer('pointermove',1,390,245,'mouse');pointer('pointerup',1,390,245,'mouse');assert(transform()!==panBefore,'Drag did not pan');
 $('reset-map').click();previous=level();pointer('pointerdown',2,280,225);pointer('pointerdown',3,380,225);pointer('pointermove',3,500,225);pointer('pointerup',3,500,225);pointer('pointerup',2,280,225);assert(level()>previous,'Touch pinch did not zoom');
 map.setPointerCapture=capture;assert(win.getComputedStyle(map).touchAction==='none','Browser native gesture would intercept pinch');
 reports.push('PASS Drag panning, two-pointer pinch zoom and touch gesture ownership');
 $('reset-map').click();await new Promise(r=>setTimeout(r,400));
 const marker=doc.querySelector('[data-station="PL0008A"]');marker.dispatchEvent(new win.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
 assert($('station').value==='PL0008A'&&$('map-selected-id').textContent==='Kossutha','Station selection failed');
 assert($('map-selected-name').textContent==='Katowice','Actual selected city missing');
 for(const width of [390,800,1300]){frame.width=width;await pause();assert(doc.documentElement.scrollWidth<=doc.documentElement.clientWidth+1,'Map overflow at '+width);}
 reports.push('PASS Station selection and names remain synchronized; mobile/tablet/desktop layouts fit');
}
main().then(()=>{result.dataset.status='passed';result.textContent=reports.join('\n')+'\nALL MAP CHECKS PASSED';}).catch(error=>{result.dataset.status='failed';result.textContent=reports.join('\n')+'\nFAIL '+error.stack;});
