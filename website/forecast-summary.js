// Only future target hours contribute to the user-facing forecast summary.
export function summarizeForecast(hours,now=Date.now()){
  if(!Array.isArray(hours)||hours.length!==24)throw new Error('Expected 24 forecast hours');
  const parsed=hours.map(h=>({...h,time:Date.parse(h.target_time_utc)}));
  if(parsed.some((h,i)=>!Number.isFinite(h.time)||!Number.isFinite(h.predicted_pm25)||(i&&h.time!==parsed[i-1].time+3600000)))throw new Error('Invalid forecast timeline');
  const future=parsed.filter(h=>h.time>now);
  const mean=values=>values.length?values.reduce((sum,h)=>sum+h.predicted_pm25,0)/values.length:null;
  const first=future.slice(0,6),peak=future.reduce((best,h)=>!best||h.predicted_pm25>best.predicted_pm25?h:best,null);
  return {next6:{mean:mean(first),n:first.length},next24:{mean:mean(future),n:future.length},peak:peak?{value:peak.predicted_pm25,time:peak.target_time_utc}:null,negative:future.filter(h=>h.predicted_pm25<0).length};
}
