// Local adapter for the same fetch handler deployed to Sites.
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
const {default:worker}=await import('../dist/server/index.js');
const port=Number(process.env.PM25_PORT||8765);
createServer(async(req,res)=> {
  if(process.argv.includes('--checks') && ['/__checks__/live-browser-checks.html','/__checks__/live-browser-checks.js'].includes(req.url)) {
    const file=new URL('../../'+req.url.split('/').at(-1),import.meta.url);
    res.writeHead(200,{'content-type':req.url.endsWith('.js')?'text/javascript':'text/html'});res.end(await readFile(file));return;
  }
  try { const response=await worker.fetch(new Request(`http://127.0.0.1:${port}${req.url}`,{method:req.method}));res.writeHead(response.status,Object.fromEntries(response.headers));res.end(Buffer.from(await response.arrayBuffer())); }
  catch {res.writeHead(500);res.end('Unable to serve request');}
}).listen(port,'127.0.0.1',()=>console.log(`Live website: http://127.0.0.1:${port}/`));
