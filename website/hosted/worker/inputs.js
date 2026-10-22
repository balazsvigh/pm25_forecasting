// Explicitly source-shifted operational experiment; no ERA5/previous-run equivalence claim.
export const WEATHER_VARS=['temperature_2m','relative_humidity_2m','pressure_msl','precipitation','wind_speed_10m','wind_direction_10m'];
export const HOUR=3600000;
export function weatherRows(payload){
  if(payload?.utc_offset_seconds!==0||payload?.hourly_units?.wind_speed_10m!=='km/h')throw new Error('Unexpected weather timezone or wind units');
  const h=payload.hourly;if(!h?.time||h.time.length>240)throw new Error('Invalid weather hours');
  for(const key of WEATHER_VARS)if(!Array.isArray(h[key])||h[key].length!==h.time.length)throw new Error('Incomplete weather schema');
  return new Map(h.time.map((time,i)=>{
    const v=WEATHER_VARS.map(k=>typeof h[k][i]==='number'&&Number.isFinite(h[k][i])?h[k][i]:null);
    const angle=v[5]===null?null:v[5]*Math.PI/180;
    // Training pipeline kept the Open-Meteo default km/h for wind components.
    return [Date.parse(time+'Z'),[...v.slice(0,4),v[4]===null||angle===null?null:-v[4]*Math.sin(angle),v[4]===null||angle===null?null:-v[4]*Math.cos(angle)]];
  }));
}
export async function getWeather(station,{fetcher=fetch,now=Date.now(),bucket}={}){
  if(bucket){const cached=await bucket.get(`weather/${station.station_id}.json`);if(cached){const record=await cached.json();if(now-Date.parse(record.fetched_at_utc)<=3*HOUR&&Date.parse(record.fetched_at_utc)<=now){weatherRows(record.payload);return record;}}}
  const url=new URL('https://api.open-meteo.com/v1/forecast');
  for(const [k,v] of Object.entries({latitude:station.latitude,longitude:station.longitude,hourly:WEATHER_VARS.join(','),past_days:3,forecast_days:2,timezone:'UTC',wind_speed_unit:'kmh'}))url.searchParams.set(k,v);
  const res=await fetcher(url,{signal:AbortSignal.timeout(20000)});
  if(!res.ok)throw new Error(`Weather source HTTP ${res.status}`);
  const text=await res.text();if(text.length>150000)throw new Error('Weather response too large');
  const payload=JSON.parse(text);weatherRows(payload);
  return {payload,source_url:url.href,fetched_at_utc:new Date(now).toISOString(),source_kind:'Open-Meteo live forecast and modelled past weather; not ERA5 or fixed-lead previous runs'};
}
export function buildInputs(model,station,aq,weather,reference){
  if(reference%HOUR!==0)throw new Error('Reference must be a whole UTC hour');
  const wx=weatherRows(weather.payload),byEnd=new Map(aq.hours.map(h=>[Date.parse(h.end_utc),h.values]));
  const raw=Array.from({length:48},(_,i)=>{
    const t=reference-(47-i)*HOUR;return [...(byEnd.get(t)||[null,null,null,null]),...(wx.get(t)||Array(6).fill(null))];
  });
  let crossQC=0;
  for(const row of raw)if(row[0]!==null&&row[1]!==null&&row[0]>=50&&row[0]>1.5*row[1]&&row[0]>row[1]+20){row[0]=null;crossQC++;}
  const histMask=raw.map(r=>r.map(v=>v===null?0:1));
  const interpolated=raw.map(r=>r.slice());
  // Match pandas legacy interpolate(limit=2, limit_area='inside'): first 2 of
  // an internal run can be filled, even when the complete missing run is longer.
  for(let c=0;c<10;c++)for(let i=0;i<48;i++){
    if(raw[i][c]!==null)continue;const start=i;while(i<48&&raw[i][c]===null)i++;
    if(start>0&&i<48)for(let j=start;j<Math.min(i,start+2);j++)interpolated[j][c]=raw[start-1][c]+(raw[i][c]-raw[start-1][c])*(j-start+1)/(i-start+1);
  }
  const fcRaw=Array.from({length:24},(_,i)=>wx.get(reference+(i+1)*HOUR)||Array(6).fill(null));
  const fcMask=fcRaw.map(r=>r.map(v=>v===null?0:1));
  const normalize=(rows,features,section)=>rows.map(r=>r.map((v,j)=>v===null?0:Math.fround(Math.fround(Math.fround(v)-Math.fround(model.scalers[section][features[j]].mean))/Math.fround(model.scalers[section][features[j]].std))));
  const d=new Date(reference),start=Date.UTC(d.getUTCFullYear(),0,0),doy=Math.floor((Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate())-start)/86400000);
  const cal=[Math.sin(2*Math.PI*doy/365.25),Math.cos(2*Math.PI*doy/365.25),Math.sin(2*Math.PI*d.getUTCHours()/24),Math.cos(2*Math.PI*d.getUTCHours()/24)].map(Math.fround);
  const sc=model.scalers.static_context;
  const staticCtx=station.static_context.map((v,i)=>Math.fround(Math.fround(Math.fround(v)-Math.fround(sc.mean[i]))/Math.fround(sc.std[i])));
  const pm25Hours=histMask.reduce((n,r)=>n+r[0],0),last=raw.map(r=>r[0]).findLastIndex(v=>v!==null),age=last<0?null:47-last;
  const weatherHistoryHours=histMask.reduce((n,r)=>n+(r.slice(4).every(Boolean)?1:0),0),forecastWeatherHours=fcMask.filter(r=>r.every(Boolean)).length;
  const reasons=[];
  if(pm25Hours<36)reasons.push('Fewer than 36 valid PM2.5 history hours');
  if(age===null||age>6)reasons.push('Latest valid PM2.5 is more than 6 hours before reference');
  if(weatherHistoryHours<42)reasons.push('Fewer than 42 complete weather history hours');
  if(forecastWeatherHours!==24)reasons.push('Incomplete 24-hour forecast weather');
  return {input:{hist:normalize(interpolated,model.hist_features,'history'),hist_mask:histMask,fc:normalize(fcRaw,model.fc_features,'forecast'),fc_mask:fcMask,station_idx:station.station_idx,cal,static_ctx:staticCtx},
    readiness:{ready:!reasons.length,reasons,pm25_history_hours:pm25Hours,pm25_age_at_reference_hours:age,weather_history_complete_hours:weatherHistoryHours,forecast_weather_complete_hours:forecastWeatherHours,optional_pollutant_hours:[1,2,3].map(c=>histMask.reduce((n,r)=>n+r[c],0)),pm25_pm10_qc_removed:crossQC},
    raw_history:raw,raw_forecast_weather:fcRaw};
}

export async function saveWeather(bucket,station,record,now=Date.now()){
  if(!bucket)throw new Error('Durable storage required');
  const fetched=Date.parse(record.fetched_at_utc);
  if(!Number.isFinite(fetched)||fetched>now+30000||now-fetched>10*60000)throw new Error('Weather upload must be freshly fetched within 10 minutes');
  weatherRows(record.payload);
  if(!Number.isFinite(record.payload.latitude)||!Number.isFinite(record.payload.longitude)||Math.abs(record.payload.latitude-station.latitude)>1||Math.abs(record.payload.longitude-station.longitude)>1)throw new Error('Weather coordinates do not match station');
  const safe={payload:record.payload,fetched_at_utc:new Date(fetched).toISOString(),received_at_utc:new Date(now).toISOString(),source_kind:'Open-Meteo live forecast and modelled past weather; client-delivered, not ERA5 or fixed-lead previous runs',source_url:'https://api.open-meteo.com/v1/forecast',delivery:'authenticated private updater or same-origin browser; caller-declared fetch timestamp'};
  const key=`weather/${station.station_id}.json`;
  for(let attempt=0;attempt<4;attempt++){
    const previous=await bucket.get(key),old=previous?await previous.json():null;
    if(old&&Date.parse(old.fetched_at_utc)>=fetched)return {status:'retained_newer',station_id:station.station_id};
    const result=await bucket.put(key,JSON.stringify(safe),{onlyIf:previous?{etagMatches:previous.etag}:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'}});
    if(result)return {status:'stored',station_id:station.station_id,fetched_at_utc:safe.fetched_at_utc};
  }throw new Error('Weather cache update conflict; retry');
}
