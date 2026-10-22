import {project} from './data.js';
const NS='http://www.w3.org/2000/svg';
// WMTS source and 2016 CC BY 4.0 license verified against EOX GetCapabilities.
export function tileLayout(view) {
  const z=Math.max(1,Math.min(14,Math.floor(Math.log2(360*view.scale/256)))), count=2**z, width=360/count*view.scale;
  const centerX=(view.lon+180)/360*count, centerY=(180-view.y)/360*count;
  const tiles=[];
  for (let row=Math.max(0,Math.floor(centerY-225/width));row<=Math.min(count-1,Math.floor(centerY+225/width));row++) {
    for (let col=Math.floor(centerX-330/width);col<=Math.floor(centerX+330/width);col++) {
      const x=330+(col-centerX)*width,y=225+(row-centerY)*width, wrapped=((col%count)+count)%count;
      tiles.push({x,y,width,z,row,col:wrapped,url:`https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/${z}/${row}/${wrapped}.jpg`});
    }
  }
  return tiles;
}
let generation=0;
export function renderSatellite(view,enabled) {
  const current=++generation, group=document.getElementById('map-tiles'), map=document.getElementById('station-map'), label=document.getElementById('map-state');
  group.replaceChildren(); map.classList.toggle('satellite-map',enabled); document.getElementById('map-attribution').hidden=!enabled;
  if (!enabled) {label.textContent='Offline coordinate map. Eight pilot stations, not the full monitoring network.';return;}
  const tiles=tileLayout(view);let loaded=0,failed=0;
  label.textContent='Loading satellite imagery · 2016 mosaic, not a live satellite feed.';
  const report=()=> {if(current!==generation)return;label.textContent=failed?`Satellite tiles unavailable (${failed}). Station locations still work; choose Offline coordinates if needed.`:`Satellite background · 2016 imagery · ${loaded}/${tiles.length} tiles loaded. Station markers show locations only.`;};
  for (const tile of tiles) {
    const img=document.createElementNS(NS,'image');
    for (const [key,value] of Object.entries({x:tile.x,y:tile.y,width:tile.width+.2,height:tile.width+.2,href:tile.url,preserveAspectRatio:'none'})) img.setAttribute(key,value);
    img.addEventListener('load',()=>{loaded++;report();});img.addEventListener('error',()=>{failed++;report();});group.append(img);
  }
}
export function wireMapNavigation(state,renderMap) {
  const map=document.getElementById('station-map');map.setAttribute('tabindex','0');let drag=null;
  map.addEventListener('pointerdown',event=>{if(event.target.closest('.station-marker'))return;drag={x:event.clientX,y:event.clientY,view:{...state.view}};map.setPointerCapture(event.pointerId);});
  map.addEventListener('pointermove',event=> {
    if(!drag)return;const width=map.getBoundingClientRect().width,dx=(event.clientX-drag.x)*660/width,dy=(event.clientY-drag.y)*660/width;
    state.view={...drag.view,lon:Math.max(-170,Math.min(170,drag.view.lon-dx/drag.view.scale)),y:Math.max(-150,Math.min(150,drag.view.y+dy/drag.view.scale))};
    // Repaint on release, transform existing layers while dragging: no tile fetch storm.
    for(const id of ['map-tiles','map-grid','map-markers'])document.getElementById(id).setAttribute('transform',`translate(${dx},${dy})`);
  });
  const end=()=>{if(!drag)return;drag=null;for(const id of ['map-tiles','map-grid','map-markers'])document.getElementById(id).removeAttribute('transform');renderMap();};
  map.addEventListener('pointerup',end);map.addEventListener('pointercancel',end);
  map.addEventListener('keydown',event=>{if(event.target!==map)return;const keys={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]};if(!keys[event.key])return;event.preventDefault();const [x,y]=keys[event.key];state.view.lon+=x*80/state.view.scale;state.view.y+=y*80/state.view.scale;renderMap();});
}
