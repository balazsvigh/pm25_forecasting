import test from 'node:test';
import assert from 'node:assert/strict';
import {tileLayout,zoomView} from '../../satellite.js';
import {project,fitView} from '../../data.js';
test('Satellite tiles use the same Mercator geometry as station markers',()=>{
 const station={latitude:50,longitude:18},view=fitView([station,{latitude:44,longitude:26}]);
 const tiles=tileLayout(view);assert(tiles.length<40);const [x,y]=project(station,view);assert(tiles.some(t=>x>=t.x&&x<=t.x+t.width&&y>=t.y&&y<=t.y+t.width));
 for(const tile of tiles){assert(tile.url.startsWith('https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/'));assert(tile.row>=0&&tile.row<2**tile.z);assert(tile.col>=0&&tile.col<2**tile.z);}
});
test('Zoom preserves the geographic point under the cursor',()=>{
 const view={lon:18,y:50,scale:30},anchor=[130,310];
 const geographic={longitude:view.lon+(anchor[0]-330)/view.scale,latitude:0};
 const y=view.y+(225-anchor[1])/view.scale;
 for(const factor of [.2,2,100000]){
  const next=zoomView(view,factor,anchor);
  assert(Math.abs(330+(geographic.longitude-next.lon)*next.scale-anchor[0])<1e-8);
  assert(Math.abs(225-(y-next.y)*next.scale-anchor[1])<1e-8);
  assert(next.scale>=12&&next.scale<=12000);
 }
});
test('Zooming back out at the same anchor restores the original view',()=>{
 const view={lon:14.3,y:60,scale:100},anchor=[250,100];
 const restored=zoomView(zoomView(view,2,anchor),.5,anchor);
 for(const key of ['lon','y','scale'])assert(Math.abs(view[key]-restored[key])<1e-9);
});
