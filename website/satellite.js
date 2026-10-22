const NS='http://www.w3.org/2000/svg';
// WMTS source and 2016 CC BY 4.0 license verified against EOX GetCapabilities.
export function tileLayout(view,layer='satellite') {
  const z=Math.max(1,Math.min(14,Math.floor(Math.log2(360*view.scale/256)))), count=2**z, width=360/count*view.scale;
  const centerX=(view.lon+180)/360*count, centerY=(180-view.y)/360*count;
  const tiles=[];
  for (let row=Math.max(0,Math.floor(centerY-225/width));row<=Math.min(count-1,Math.floor(centerY+225/width));row++) {
    for (let col=Math.floor(centerX-330/width);col<=Math.floor(centerX+330/width);col++) {
      const x=330+(col-centerX)*width,y=225+(row-centerY)*width, wrapped=((col%count)+count)%count;
      tiles.push({x,y,width,z,row,col:wrapped,url:layer==='street'?`https://tile.openstreetmap.org/${z}/${wrapped}/${row}.png`:`https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/${z}/${row}/${wrapped}.jpg`});
    }
  }
  return tiles;
}
let generation=0,lastTiles='';
export function renderBasemap(view,layer) {
  const current=++generation,group=document.getElementById('map-tiles'),map=document.getElementById('station-map'),label=document.getElementById('map-state');
  const satellite=layer==='satellite',enabled=layer!=='coordinates';
  map.classList.toggle('satellite-map',satellite);map.classList.toggle('street-map',layer==='street');
  document.getElementById('map-attribution').hidden=!satellite;document.getElementById('street-attribution').hidden=layer!=='street';
  if(!enabled){lastTiles='';group.replaceChildren();label.textContent='Offline coordinates. Station values and navigation remain available.';return;}
  const tiles=tileLayout(view,layer),key=layer+JSON.stringify(tiles);
  // A data refresh or responsive marker redraw must not reload unchanged tiles.
  if(key===lastTiles){generation--;return;}lastTiles=key;group.replaceChildren();
  let loaded=0,failed=0;
  const name=satellite?'Satellite · 2016 imagery':'Street map · OpenStreetMap';
  label.textContent=`Loading ${name.toLowerCase()}…`;
  const report=()=>{if(current!==generation)return;label.textContent=failed?`${name}: ${failed} tiles unavailable. Station data still works; Offline coordinates is available.`:`${name} · ${loaded}/${tiles.length} tiles loaded`;};
  for(const tile of tiles){
    const img=document.createElementNS(NS,'image');
    for(const [key,value]of Object.entries({x:tile.x,y:tile.y,width:tile.width+.2,height:tile.width+.2,href:tile.url,preserveAspectRatio:'none',referrerpolicy:'strict-origin-when-cross-origin'}))img.setAttribute(key,value);
    img.addEventListener('load',()=>{loaded++;report();});img.addEventListener('error',()=>{failed++;report();});group.append(img);
  }
}
export function renderSatellite(view,enabled){renderBasemap(view,enabled?'satellite':'coordinates');}
// Keep the geographic point underneath the zoom anchor at the same screen position.
export function zoomView(view,factor,anchor=[330,225]) {
  const scale=Math.max(12,Math.min(12000,view.scale*factor));
  return {scale,lon:view.lon+(anchor[0]-330)*(1/view.scale-1/scale),y:view.y+(225-anchor[1])*(1/view.scale-1/scale)};
}
export function wireMapNavigation(state,renderMap) {
  const map=document.getElementById('station-map');map.setAttribute('tabindex','0');
  const points=new Map();let gesture=null,moved=false,suppressClickUntil=0,paintPending=false;
  const local=event=>{const point=map.createSVGPoint();point.x=event.clientX;point.y=event.clientY;const position=point.matrixTransform(map.getScreenCTM().inverse());return [position.x,position.y];};
  const middle=values=>values.length===1?values[0]:[(values[0][0]+values[1][0])/2,(values[0][1]+values[1][1])/2];
  const distance=values=>values.length<2?1:Math.max(1,Math.hypot(values[1][0]-values[0][0],values[1][1]-values[0][1]));
  const clearPreview=()=>{for(const id of ['map-tiles','map-grid','map-shading','map-markers'])document.getElementById(id).removeAttribute('transform');};
  const resetGesture=()=>{const values=[...points.values()];gesture=values.length?{view:{...state.view},anchor:middle(values),distance:distance(values)}:null;};
  const queuePaint=()=>{if(paintPending)return;paintPending=true;setTimeout(()=>{paintPending=false;renderMap();},16);};
  map.addEventListener('pointerdown',event=>{
    if(!state.view || (event.pointerType==='mouse'&&event.button!==0))return;
    if(points.size>=2)return;
    if(points.size&&moved){clearPreview();renderMap();}
    else moved=false;
    points.set(event.pointerId,local(event));resetGesture();
    // Leave a marker tap intact; background drags capture the pointer outside the map too.
    if(!event.target.closest('.station-marker'))map.setPointerCapture(event.pointerId);
  });
  map.addEventListener('pointermove',event=>{
    if(!points.has(event.pointerId)||!gesture)return;
    points.set(event.pointerId,local(event));const values=[...points.values()],anchor=middle(values);
    const dx=anchor[0]-gesture.anchor[0],dy=anchor[1]-gesture.anchor[1];
    const factor=values.length===2?distance(values)/gesture.distance:1;
    if(Math.hypot(dx,dy)<3&&Math.abs(factor-1)<.015&&!moved)return;
    moved=true;
    const view=zoomView(gesture.view,factor,gesture.anchor);
    view.lon-=dx/view.scale;view.y+=dy/view.scale;
    view.lon=Math.max(-180,Math.min(180,view.lon));view.y=Math.max(-170,Math.min(170,view.y));state.view=view;
    // Preview the gesture as one transform; fetch new tiles only when it ends.
    const scale=view.scale/gesture.view.scale;
    const tx=330*(1-scale)+(gesture.view.lon-view.lon)*view.scale,ty=225*(1-scale)+(view.y-gesture.view.y)*view.scale;
    for(const id of ['map-tiles','map-grid','map-shading','map-markers'])document.getElementById(id).setAttribute('transform',`translate(${tx},${ty}) scale(${scale})`);
  });
  const end=event=>{
    if(!points.has(event.pointerId))return;
    points.delete(event.pointerId);clearPreview();
    if(moved){suppressClickUntil=Date.now()+350;renderMap();}
    resetGesture();
  };
  map.addEventListener('pointerup',end);map.addEventListener('pointercancel',end);
  window.addEventListener('pointerup',end);window.addEventListener('pointercancel',end);
  map.addEventListener('click',event=>{if(Date.now()<suppressClickUntil){event.preventDefault();event.stopPropagation();}},{capture:true});
  map.addEventListener('wheel',event=>{
    if(!state.view||points.size)return;event.preventDefault();
    const units=event.deltaMode===1?16:event.deltaMode===2?450:1;
    state.view=zoomView(state.view,Math.exp(Math.max(-.7,Math.min(.7,-event.deltaY*units*.002))),local(event));queuePaint();
  },{passive:false});
  map.addEventListener('dblclick',event=>{if(!state.view)return;event.preventDefault();state.view=zoomView(state.view,2,local(event));queuePaint();});
  map.addEventListener('keydown',event=>{
    if(event.target!==map||!state.view)return;
    if(['+','=','-','_'].includes(event.key)){event.preventDefault();state.view=zoomView(state.view,['-','_'].includes(event.key)?.5:2);renderMap();return;}
    const keys={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]};
    if(!keys[event.key])return;event.preventDefault();const [x,y]=keys[event.key];state.view.lon+=x*80/state.view.scale;state.view.y+=y*80/state.view.scale;renderMap();
  });
}
