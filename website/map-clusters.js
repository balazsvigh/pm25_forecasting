import {project,mercatorY} from './data.js';
import {readingBand,concentrationBand} from './air-quality.js';
// Merge the closest screen-space groups until their centres have room for
// readable badges. Geometry depends on station locations, never concentrations.
export function clusterStations(stations,view,unitsPerPixel=1){
  const radius=56*unitsPerPixel;
  const groups=stations.slice().sort((a,b)=>a.station_id.localeCompare(b.station_id)).map(station=>{
    const [x,y]=project(station,view);return {x,y,members:[station]};
  }).filter(g=>g.x>=-radius&&g.x<=660+radius&&g.y>=-radius&&g.y<=450+radius);
  while(groups.length>1){
    let best=radius*radius,ai=-1,bi=-1;
    for(let a=0;a<groups.length;a++)for(let b=a+1;b<groups.length;b++){
      const dist=(groups[a].x-groups[b].x)**2+(groups[a].y-groups[b].y)**2;
      if(dist<best){best=dist;ai=a;bi=b;}
    }
    if(ai<0)break;
    const a=groups[ai],b=groups[bi],n=a.members.length+b.members.length;
    groups[ai]={x:(a.x*a.members.length+b.x*b.members.length)/n,y:(a.y*a.members.length+b.y*b.members.length)/n,members:[...a.members,...b.members].sort((a,b)=>a.station_id.localeCompare(b.station_id))};groups.splice(bi,1);
  }
  return groups.map(g=>({...g,key:g.members.map(s=>s.station_id).join('|')}));
}
export function mapPointBand(data,mode='measurements',now=Date.now()){
  if(mode!=='forecast')return readingBand(data,now);
  if(data?.kind!=='experimental_forecast_map'||data.status!=='issued')return {key:'unknown',label:'No forecast'};
  return concentrationBand(data.latest?.pm25)||{key:'unknown',label:data.latest?.pm25<0?'Negative forecast flagged':'No forecast'};
}
export function summarizeReadings(stations,readings,now=Date.now(),mode='measurements'){
  const recent=stations.map(station=>({station,data:readings.get(station.station_id)})).filter(({data})=>mapPointBand(data,mode,now).key!=='unknown');
  const values=recent.map(r=>r.data.latest.pm25),times=recent.map(r=>Date.parse(r.data.latest.end_utc));
  const mean=values.length?values.reduce((a,b)=>a+b,0)/values.length:null;
  return {mean,min:values.length?Math.min(...values):null,max:values.length?Math.max(...values):null,valid:values.length,total:stations.length,
    oldest:times.length?new Date(Math.min(...times)).toISOString():null,newest:times.length?new Date(Math.max(...times)).toISOString():null,
    band:concentrationBand(mean)||{key:'unknown',label:'No recent data'}};
}
export function zoomToGroup(group,view){
  const xs=group.members.map(s=>s.longitude),ys=group.members.map(s=>mercatorY(s.latitude));
  const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
  return {lon:(xmin+xmax)/2,y:(ymin+ymax)/2,scale:Math.min(12000,Math.max(view.scale*2,Math.min(420/Math.max(.01,xmax-xmin),270/Math.max(.01,ymax-ymin))))};
}
