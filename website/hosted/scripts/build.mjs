// Standalone Worker ESM artifact, using the Sites no-dependency runtime format.
import {readFile,writeFile,mkdir,readdir,copyFile} from 'node:fs/promises';
import {resolve,relative} from 'node:path';
import {fileURLToPath} from 'node:url';
import {build} from 'esbuild';
const root=resolve(fileURLToPath(new URL('..',import.meta.url)));
const publicDir=resolve(root,'../dist');
const types={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json; charset=utf-8','.svg':'image/svg+xml'};
const assets={};
async function walk(path) { for (const item of await readdir(path,{withFileTypes:true})) { const file=resolve(path,item.name); if (item.isDirectory()) await walk(file); else if (!item.name.startsWith('.')) { const ext=item.name.slice(item.name.lastIndexOf('.')); if (!types[ext]) throw new Error('Unexpected public file '+file); assets['/'+relative(publicDir,file).replaceAll('\\','/')]={type:types[ext],body:await readFile(file,'utf8')}; } } }
await walk(publicDir);
assets['/api/runner.py']={type:'text/plain; charset=utf-8',body:await readFile(resolve(root,'../../operational/run_hosted.py'),'utf8')};
assets['/api/scheduled-runner.py']={type:'text/plain; charset=utf-8',body:await readFile(resolve(root,'../../operational/scheduled_update.py'),'utf8')};
assets['/config.json']={type:'application/json; charset=utf-8',body:JSON.stringify({live_api:true})};
await writeFile(resolve(root,'assets.json'),JSON.stringify(assets));
await mkdir(resolve(root,'dist/server'),{recursive:true}); await mkdir(resolve(root,'dist/.openai'),{recursive:true});
const notices=await readFile(resolve(root,'THIRD_PARTY_NOTICES.txt'),'utf8');
await build({entryPoints:[resolve(root,'worker/index.js')],outfile:resolve(root,'dist/server/index.js'),bundle:true,format:'esm',platform:'browser',target:'es2022',minify:false,legalComments:'inline',banner:{js:'/*!\n'+notices+'\n*/'}});
await copyFile(resolve(root,'.openai/hosting.json'),resolve(root,'dist/.openai/hosting.json'));
console.log('Built self-contained live Worker with '+Object.keys(assets).length+' public assets.');
