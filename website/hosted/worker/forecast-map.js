import {updateJSON,listMetadata,readJSON} from './store.js';
const hour=3600000;
export function compactForecast(data){
  const reference=Date.parse(data.nominal_reference_time_utc),times=data.hours?.map(h=>h.target_time_utc)||[];
  if(!Number.isFinite(reference)||reference%hour!==0)throw new Error('Invalid forecast reference');
  if(data.status==='issued'&&(times.length!==24||data.hours.some((h,i)=>Date.parse(h.target_time_utc)!==reference+(i+1)*hour||!Number.isFinite(h.predicted_pm25))))throw new Error('Invalid forecast horizon');
  return {station_id:data.station.station_id,model_version:data.model_version,mode:data.mode,reference_time_utc:new Date(reference).toISOString(),generated_at_utc:data.generated_at_utc,release_time_utc:data.release_time_utc||null,status:data.status,values:data.status==='issued'?data.hours.map(h=>h.predicted_pm25):null,run_key:data.run_key,reason:data.reason||null};
}
export function cohortID(row){return `${row.mode}~${row.reference_time_utc}`;}
export function validCohort(id){return /^[a-z0-9_]+~\d{4}-\d\d-\d\dT\d\d:00:00\.000Z$/.test(id||'');}
const root=version=>`map/${version}/`;
export async function indexForecast(bucket,data){
  const row=compactForecast(data),id=cohortID(row),base=root(row.model_version);
  const encoded=JSON.stringify(row);if(new TextEncoder().encode(encoded).length>1800)throw new Error('Map record exceeds metadata bound');
  await bucket.put(`${base}rows/${id}/${row.station_id}.json`,encoded,{onlyIf:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'},customMetadata:{row:encoded}});
  const descriptor={cohort_id:id,model_version:row.model_version,reference_time_utc:row.reference_time_utc,mode:row.mode,release_time_utc:row.release_time_utc,finalized:false};
  await bucket.put(`${base}catalog/${row.reference_time_utc.slice(0,10)}/${id}.json`,JSON.stringify(descriptor),{onlyIf:{etagDoesNotMatch:'*'},customMetadata:{cohort:JSON.stringify(descriptor)}});
  return row;
}
export async function forecastCatalog(bucket,version,now=Date.now()){
  const lists=await Promise.all(Array.from({length:14},(_,i)=>listMetadata(bucket,`${root(version)}catalog/${new Date(now-i*86400000).toISOString().slice(0,10)}/`)));
  const cohorts=lists.flatMap(l=>l.objects).map(o=>{try{return JSON.parse(o.customMetadata?.cohort||'null');}catch{return null;}}).filter(c=>c&&(!c.release_time_utc||Date.parse(c.release_time_utc)<=now)).sort((a,b)=>b.reference_time_utc.localeCompare(a.reference_time_utc));
  return {model_version:version,cohorts,window_days:14,truncated:lists.some(l=>l.truncated)};
}
export async function forecastGrid(bucket,version,id,now=Date.now()){
  if(!validCohort(id))throw new Error('Invalid cohort');
  const ref=id.split('~')[1],descriptor=await readJSON(bucket,`${root(version)}catalog/${ref.slice(0,10)}/${id}.json`);
  if(!descriptor)throw new Error('Unknown forecast cohort');
  if(descriptor.release_time_utc&&Date.parse(descriptor.release_time_utc)>now)return {...descriptor,status:'not_released',rows:[],targets:[]};
  const result=await listMetadata(bucket,`${root(version)}rows/${id}/`),rows=result.objects.map(o=>JSON.parse(o.customMetadata.row));
  if(rows.some(r=>r.model_version!==version||cohortID(r)!==id))throw new Error('Mixed forecast cohort refused');
  return {...descriptor,schema_version:'1.0.0',status:'available',targets:Array.from({length:24},(_,i)=>new Date(Date.parse(ref)+(i+1)*hour).toISOString()),rows,truncated:result.truncated};
}
export async function finishCohort(bucket,version,id,expected){
  if(!validCohort(id)||!Number.isInteger(expected)||expected<1||expected>298)throw new Error('Invalid cohort completion');
  const key=`${root(version)}catalog/${id.split('~')[1].slice(0,10)}/${id}.json`,old=await readJSON(bucket,key),list=await listMetadata(bucket,`${root(version)}rows/${id}/`);
  if(!old||list.truncated||list.objects.length<expected)throw new Error('Cohort row coverage does not match expected stations');
  const actual=list.objects.length;
  if(old.finalized&&actual===old.expected_stations)return old;
  return updateJSON(bucket,key,value=>({...value,finalized:true,expected_stations:actual}),{metadata:value=>({cohort:JSON.stringify(value)})});
}
