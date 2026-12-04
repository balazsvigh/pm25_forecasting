// Local adapter for the same fetch handler deployed to Sites.
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
const {default:worker}=await import('../dist/server/index.js');
const values=new Map(),metadata=new Map();
const previewBucket={async get(k){const v=values.get(k);return v?{etag:v,json:async()=>JSON.parse(v)}:null;},async put(k,v,o={}){if(o.onlyIf?.etagDoesNotMatch==='*'&&values.has(k))return null;if(o.onlyIf?.etagMatches&&values.get(k)!==o.onlyIf.etagMatches)return null;values.set(k,v);metadata.set(k,o.customMetadata||{});return {etag:v};},async list({prefix,limit=50}){return {objects:[...values.keys()].filter(k=>k.startsWith(prefix)).slice(0,limit).map(key=>({key,customMetadata:metadata.get(key)||{}})),truncated:false};}};
if(process.argv.includes('--checks')&&process.env.PM25_PREVIEW_RUNS){const saved=JSON.parse(await readFile(process.env.PM25_PREVIEW_RUNS,'utf8'));for(const [key,value]of Object.entries(saved))values.set(key,value);const {indexForecast}=await import('../worker/forecast-map.js');for(const [key,value]of values)if(key.startsWith('forecasts/'))await indexForecast(previewBucket,JSON.parse(value).forecast);}
const port=Number(process.env.PM25_PORT||8765);
createServer(async(req,res)=> {
  if(process.argv.includes('--checks') && ['/__checks__/live-browser-checks.html','/__checks__/live-browser-checks.js','/__checks__/network-browser-checks.html','/__checks__/network-browser-checks.js','/__checks__/cluster-browser-checks.html','/__checks__/cluster-browser-checks.js','/__checks__/functional-browser-checks.html','/__checks__/functional-browser-checks.js','/__checks__/clean-browser-checks.html','/__checks__/clean-browser-checks.js'].includes(req.url)) {
    const file=new URL('../../'+req.url.split('/').at(-1),import.meta.url);
    res.writeHead(200,{'content-type':req.url.endsWith('.js')?'text/javascript':'text/html'});res.end(await readFile(file));return;
  }
  if(process.argv.includes('--checks')&&process.env.PM25_PREVIEW_NETWORK&&req.url==='/api/network'){res.writeHead(200,{'content-type':'application/json'});res.end(await readFile(process.env.PM25_PREVIEW_NETWORK));return;}
  try { let body; if(!['GET','HEAD'].includes(req.method)){const chunks=[];let size=0;for await(const chunk of req){size+=chunk.length;if(size>150000){res.writeHead(413);res.end('Request too large');return;}chunks.push(chunk);}body=Buffer.concat(chunks);}
    const response=await worker.fetch(new Request(`http://127.0.0.1:${port}${req.url}`,{method:req.method,headers:req.headers,...(body?.length?{body}:{})}),{BUCKET:previewBucket,PM25_LOCAL_PREVIEW:process.argv.includes('--public-preview')?'0':'1'});res.writeHead(response.status,Object.fromEntries(response.headers));res.end(Buffer.from(await response.arrayBuffer())); }
  catch {res.writeHead(500);res.end('Unable to serve request');}
}).listen(port,'127.0.0.1',()=>console.log(`Live website: http://127.0.0.1:${port}/`));
