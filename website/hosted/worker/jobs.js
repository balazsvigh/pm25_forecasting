import {updateJSON,readJSON} from './store.js';
export const JOB_KINDS=['observations','forecasts','evaluation','preissue'];
function validateCounts(counts){
  if(!counts||typeof counts!=='object'||Array.isArray(counts)||Object.keys(counts).length>20)throw new Error('Invalid job counts');
  for(const [k,v]of Object.entries(counts))if(!/^[a-z_]{1,32}$/.test(k)||!Number.isInteger(v)||v<0||v>100000)throw new Error('Invalid job count');
  return counts;
}
export async function recordJob(bucket,kind,body,now=Date.now()){
  if(!bucket||!JOB_KINDS.includes(kind))throw new Error('Invalid job kind or storage');
  const action=body.action;if(!['start','heartbeat','finish'].includes(action))throw new Error('Invalid job action');
  const id=action==='start'?crypto.randomUUID():body.job_id;
  if(!/^[0-9a-f-]{36}$/.test(id||''))throw new Error('Invalid job id');
  const key=`jobs/${kind}/${id}.json`,time=new Date(now).toISOString();
  const record=await updateJSON(bucket,key,old=>{
    if(action!=='start'&&!old)throw new Error('Unknown job');
    if(old&&old.state!=='running')return null;
    const counts=validateCounts(body.counts||{});
    if(old&&Number(counts.attempted??old.counts.attempted??0)<Number(old.counts.attempted??0))throw new Error('Job progress cannot move backwards');
    const state=action==='finish'?(body.state==='failed'?'failed':'completed'):'running';
    return {...old,job_id:id,kind,state,started_at_utc:old?.started_at_utc||time,heartbeat_at_utc:time,finished_at_utc:action==='finish'?time:null,counts:{...old?.counts,...counts},error:typeof body.error==='string'?body.error.slice(0,200):null};
  });
  await updateJSON(bucket,`service/${kind}.json`,old=>{
    if(old&&Date.parse(old.started_at_utc)>Date.parse(record.started_at_utc))return null;
    if(old?.job_id===record.job_id&&Date.parse(old.heartbeat_at_utc)>Date.parse(record.heartbeat_at_utc))return null;
    return record;
  });return record;
}
export function jobHealth(record,kind,now=Date.now(),schedule){
  if(!record)return {state:schedule?.is_enabled===false?'paused':'not_run',record:null};
  if(record.state==='running'&&now-Date.parse(record.heartbeat_at_utc)>10*60000)return {state:'stalled',record};
  if(record.state==='running')return {state:'running',record};
  if(record.state==='failed')return {state:'failed',record};
  const maxAge=kind==='observations'?90*60000:30*3600000;
  if(now-Date.parse(record.finished_at_utc)>maxAge)return {state:'overdue',record};
  return {state:(record.counts.error||record.counts.weather_error||record.counts.window_closed)?'completed_with_errors':'completed',record};
}
export async function serviceStatus(bucket,schedules,now=Date.now()){
  const jobs={};
  for(const kind of JOB_KINDS)jobs[kind]=jobHealth(await readJSON(bucket,`service/${kind}.json`),kind,now,schedules?.[kind]);
  return {checked_at_utc:new Date(now).toISOString(),jobs,schedules,schedule_metadata_role:'last verified platform configuration; not proof of execution',experimental:true,strict_08_status:'Pre-issue preparation supported; on-time automated execution requires verification'};
}
