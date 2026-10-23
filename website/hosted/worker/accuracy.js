import {updateJSON,listMetadata} from './store.js';
const HOUR=3600000,thresholds=[15,25,35,50];
function freshStats(){return {n:0,ae:0,se:0,bias:0,negative:0,events:Object.fromEntries(thresholds.map(t=>[t,{tp:0,fp:0,fn:0,tn:0}]))};}
function add(s,p,y){s.n++;s.ae+=Math.abs(p-y);s.se+=(p-y)**2;s.bias+=p-y;if(p<0)s.negative++;for(const t of thresholds){const a=p>=t,b=y>=t;s.events[t][a?(b?'tp':'fp'):(b?'fn':'tn')]++;}}
function finish(s){return {...s,mae:s.n?s.ae/s.n:null,rmse:s.n?Math.sqrt(s.se/s.n):null,bias:s.n?s.bias/s.n:null,negative_rate:s.n?s.negative/s.n:null,events:Object.fromEntries(Object.entries(s.events).map(([t,c])=>[t,{...c,precision:c.tp+c.fp?c.tp/(c.tp+c.fp):null,recall:c.tp+c.fn?c.tp/(c.tp+c.fn):null,false_positive_rate:c.fp+c.tn?c.fp/(c.fp+c.tn):null}]))};}
export async function storeEvaluation(bucket,run,result){
  const f=run.forecast,hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(f.run_key)))).map(b=>b.toString(16).padStart(2,'0')).join('');
  const row={station_id:f.station.station_id,country:f.station.country,model_version:f.model_version,mode:f.mode,reference:f.nominal_reference_time_utc,asof:result.evaluated_at_utc,complete:Date.parse(f.target_end_utc)<=Date.parse(result.evaluated_at_utc),eligible:f.hours.filter(h=>Date.parse(h.target_time_utc)<=Date.parse(result.evaluated_at_utc)).length,pred:result.pairs.map(h=>h.predicted_pm25),truth:result.pairs.map(h=>h.observed_pm25),baseline:result.baseline_pm25};
  const encoded=JSON.stringify(row);if(new TextEncoder().encode(encoded).length>1850)throw new Error('Accuracy metadata exceeds bound');
  const key=`evaluation-latest/${f.model_version}/${f.nominal_reference_time_utc.slice(0,10)}/${hash}.json`;
  await updateJSON(bucket,key,old=>old&&Date.parse(old.observations_fetched_at_utc||old.evaluated_at_utc)>Date.parse(result.observations_fetched_at_utc||result.evaluated_at_utc)?null:{...result,mode:f.mode,reference:f.nominal_reference_time_utc},{metadata:()=>({scores:encoded})});
  return row;
}
export function aggregateScores(rows,{partial=false}={}){
  const protocols={};
  for(const row of rows){
    const group=protocols[row.mode]??={runs:0,partial_runs:0,observed_hours:0,eligible_hours:0,model:freshStats(),persistence:freshStats(),countries:{},horizons:{},concentrations:{},rises:{}};
    if(!row.complete){group.partial_runs++;if(!partial)continue;}
    group.runs++;group.eligible_hours+=row.eligible;
    if(!Number.isFinite(row.baseline))continue;
    for(let i=0;i<24;i++){
      const y=row.truth[i],p=row.pred[i];if(!Number.isFinite(y)||!Number.isFinite(p))continue;
      group.observed_hours++;add(group.model,p,y);add(group.persistence,row.baseline,y);
      const concentration=y<15?'below15':y<25?'15to25':y<35?'25to35':y<50?'35to50':'50plus';
      const rise=y-row.baseline,bin=rise<3?'below3':rise<5?'3to5':rise<10?'5to10':rise<15?'10to15':rise<25?'15to25':rise<40?'25to40':'40plus';
      for(const [container,key]of [[group.countries,row.country],[group.horizons,String(i+1)],[group.concentrations,concentration],[group.rises,bin]]){
        const sub=container[key]??={model:freshStats(),persistence:freshStats()};add(sub.model,p,y);add(sub.persistence,row.baseline,y);
      }
    }
  }
  for(const g of Object.values(protocols)){g.model=finish(g.model);g.persistence=finish(g.persistence);for(const container of [g.countries,g.horizons,g.concentrations,g.rises])for(const v of Object.values(container)){v.model=finish(v.model);v.persistence=finish(v.persistence);}}
  return {protocols,include_partial:partial,semantics:'Paired hourly target support; provisional observations; rise bins are target-hour change from observed issue baseline, not episode counts.'};
}
export async function accuracyDashboard(bucket,version,{now=Date.now(),partial=false}={}){
  const lists=await Promise.all(Array.from({length:14},(_,i)=>listMetadata(bucket,`evaluation-latest/${version}/${new Date(now-i*86400000).toISOString().slice(0,10)}/`)));
  const rows=lists.flatMap(l=>l.objects).map(o=>{try{return JSON.parse(o.customMetadata?.scores||'null');}catch{return null;}}).filter(Boolean);
  return {...aggregateScores(rows,{partial}),model_version:version,evaluated_runs:rows.length,latest_evaluation_utc:rows.map(r=>r.asof).sort().at(-1)||null,truncated:lists.some(l=>l.truncated),window_days:14};
}
