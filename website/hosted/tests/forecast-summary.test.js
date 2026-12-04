import test from 'node:test';import assert from 'node:assert/strict';
import {summarizeForecast} from '../../forecast-summary.js';
const ref=Date.parse('2026-12-04T10:00:00Z');
const hours=Array.from({length:24},(_,i)=>({target_time_utc:new Date(ref+(i+1)*3600000).toISOString(),predicted_pm25:i}));
test('Future-only means and peak exclude elapsed hours and preserve measured numerical zero',()=>{
 const first=summarizeForecast(hours,ref);assert.equal(first.next6.mean,2.5);assert.equal(first.next24.mean,11.5);assert.equal(first.peak.value,23);assert.equal(first.peak.time,hours[23].target_time_utc);
 const later=summarizeForecast(hours,ref+20*3600000);assert.equal(later.next6.n,4);assert.equal(later.next6.mean,21.5);assert.equal(later.next24.n,4);
 const ended=summarizeForecast(hours,ref+24*3600000);assert.equal(ended.peak,null);assert.equal(ended.next24.mean,null);
});
test('Missing/nonfinite/misaligned values are refused; negative model values are retained and flagged',()=>{
 const negative=structuredClone(hours);negative[0].predicted_pm25=-6;assert.equal(summarizeForecast(negative,ref).negative,1);assert.equal(summarizeForecast(negative,ref).next6.mean,1.5);
 for(const change of [h=>h.pop(),h=>h[0].predicted_pm25=null,h=>h[0].target_time_utc=h[1].target_time_utc]){const bad=structuredClone(hours);change(bad);assert.throws(()=>summarizeForecast(bad,ref));}
});
