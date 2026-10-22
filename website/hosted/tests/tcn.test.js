import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {decodeModel,predict} from '../worker/tcn.js';
const model=decodeModel(JSON.parse(readFileSync(new URL('../runtime/model.json',import.meta.url))));
const cases=JSON.parse(readFileSync(new URL('../runtime/parity.json',import.meta.url)));
let worst=0;const started=performance.now();
for(const input of cases){const actual=predict(model,input);actual.forEach((v,i)=>{worst=Math.max(worst,Math.abs(v-input.expected[i]));assert.ok(Math.abs(v-input.expected[i])<0.0002,`${v} vs ${input.expected[i]}`);});}
assert.throws(()=>predict(model,{...cases[0],station_idx:298}),/Unknown/);
console.log(JSON.stringify({cases:cases.length,hours:cases.length*24,max_abs_error:worst,ms:performance.now()-started,rss:process.memoryUsage().rss}));
