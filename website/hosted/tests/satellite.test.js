import test from 'node:test';
import assert from 'node:assert/strict';
import {tileLayout} from '../../satellite.js';
import {project,fitView} from '../../data.js';
test('Satellite tiles use the same Mercator geometry as station markers',()=>{
 const station={latitude:50,longitude:18},view=fitView([station,{latitude:44,longitude:26}]);
 const tiles=tileLayout(view);assert(tiles.length<40);const [x,y]=project(station,view);assert(tiles.some(t=>x>=t.x&&x<=t.x+t.width&&y>=t.y&&y<=t.y+t.width));
 for(const tile of tiles){assert(tile.url.startsWith('https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/'));assert(tile.row>=0&&tile.row<2**tile.z);assert(tile.col>=0&&tile.col<2**tile.z);}
});
