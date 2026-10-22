// Hourly PM2.5 component bands, not the complete multi-pollutant EEA index.
// Continuous upper-inclusive boundaries are explicit to avoid gaps for decimals.
export const BANDS=[
  {key:'good',label:'Good',max:5,range:'≤5',colour:'#2eaf69'},
  {key:'fair',label:'Fair',max:15,range:'>5–15',colour:'#9ed65c'},
  {key:'moderate',label:'Moderate',max:50,range:'>15–50',colour:'#f5d547'},
  {key:'poor',label:'Poor',max:90,range:'>50–90',colour:'#ed9038'},
  {key:'very-poor',label:'Very poor',max:140,range:'>90–140',colour:'#d9414e'},
  {key:'extremely-poor',label:'Extremely poor',max:Infinity,range:'>140',colour:'#8b439e'}
];
export function concentrationBand(value){
  if(typeof value!=='number'||!Number.isFinite(value)||value<0)return null;
  return BANDS.find(b=>value<=b.max);
}
export function readingBand(data,now=Date.now()){
  const unknown=label=>({key:'unknown',label,colour:'#909aa4'});
  if(!data)return unknown('Loading / unavailable');
  if(data.status==='error')return unknown('Refresh failed');
  if(!data.latest)return unknown('No recent data');
  const end=Date.parse(data.latest.end_utc),limit=data.freshness_limit_hours;
  if(!Number.isFinite(end)||end>now||!Number.isFinite(limit)||limit<=0)return unknown('Invalid timestamp');
  if(now-end>limit*3600000)return unknown('Stale reading');
  return concentrationBand(data.latest.pm25)||unknown('No valid measurement');
}
