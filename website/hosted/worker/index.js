import assets from '../assets.json';
import {getLive} from './live.js';

const stations=JSON.parse(assets['/data/stations.json'].body).stations;
export default {
  async fetch(request) {
    const url=new URL(request.url);
    if (request.method!=='GET' && request.method!=='HEAD') return new Response('Method not allowed',{status:405});
    if (url.pathname==='/api/live') {
      const station=stations.find(s=>s.station_id===url.searchParams.get('station'));
      if (!station) return Response.json({error:'Unknown pilot station'},{status:400});
      const data=await getLive(station);
      return Response.json(data,{headers:{'cache-control':'no-store','x-content-type-options':'nosniff'}});
    }
    const asset=assets[url.pathname==='/'?'/index.html':url.pathname];
    if (!asset) return new Response('Not found',{status:404});
    return new Response(request.method==='HEAD'?null:asset.body,{headers:{'content-type':asset.type,'cache-control':'no-cache','x-content-type-options':'nosniff','referrer-policy':'strict-origin-when-cross-origin'}});
  }
};
