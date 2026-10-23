// Forecast map contracts are separate from measured-air-quality freshness rules.
export function validateGrid(grid,modelVersion){
  if(grid.schema_version!=='1.0.0'||grid.model_version!==modelVersion||grid.status!=='available'||!Array.isArray(grid.targets)||grid.targets.length!==24||!Array.isArray(grid.rows))throw new Error('Unsupported forecast map data');
  const reference=Date.parse(grid.reference_time_utc);if(!Number.isFinite(reference)||reference%3600000)throw new Error('Invalid map issue time');
  const ids=new Set();
  grid.targets.forEach((t,i)=>{if(Date.parse(t)!==reference+(i+1)*3600000)throw new Error('Misaligned forecast target');});
  for(const row of grid.rows){
    if(ids.has(row.station_id)||row.reference_time_utc!==grid.reference_time_utc||row.mode!==grid.mode||row.model_version!==modelVersion)throw new Error('Mixed forecast cohort');ids.add(row.station_id);
    if(row.status==='issued'&&(!Number.isFinite(Date.parse(row.generated_at_utc))||Date.parse(row.generated_at_utc)>=Date.parse(grid.targets[0])))throw new Error('Forecast generation is not prospective');
    if(row.status==='issued'&&(!Array.isArray(row.values)||row.values.length!==24||row.values.some(v=>!Number.isFinite(v))))throw new Error('Invalid forecast values');
  }
  return grid;
}
export function forecastReadings(grid,lead,stations){
  if(!Number.isInteger(lead)||lead<1||lead>24)throw new Error('Invalid lead hour');
  const result=new Map(),byId=new Map(stations.map(s=>[s.station_id,s]));let negative=0;
  for(const row of grid.rows){
    const station=byId.get(row.station_id);if(!station)continue;
    if(row.status!=='issued')continue;
    const value=row.values[lead-1];if(value<0)negative++;
    result.set(row.station_id,{kind:'experimental_forecast_map',station,status:'issued',latest:{pm25:value,end_utc:grid.targets[lead-1]},reference_time_utc:grid.reference_time_utc,generated_at_utc:row.generated_at_utc,model_version:grid.model_version,mode:grid.mode});
  }
  return {readings:result,negative,target:grid.targets[lead-1]};
}
export function normalizeSearch(text){return String(text).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase().replace(/[łđøßæœ]/g,c=>({'ł':'l','đ':'d','ø':'o','ß':'ss','æ':'ae','œ':'oe'})[c]).trim();}
export function searchStations(stations,query){const q=normalizeSearch(query);return q?stations.filter(s=>normalizeSearch([s.city,s.site_name,s.name,s.station_id,s.country].join(' ')).includes(q)):stations;}
export function restoreView(params){
  const lon=Number(params.get('lon')),lat=Number(params.get('lat')),z=Number(params.get('z')),scale=256*2**z/360;
  return params.has('lon')&&params.has('lat')&&params.has('z')&&Number.isFinite(lon)&&Math.abs(lon)<=180&&Number.isFinite(lat)&&Math.abs(lat)<=85&&Number.isFinite(scale)&&scale>=12&&scale<=12000?{lon,y:Math.log(Math.tan(Math.PI/4+lat*Math.PI/360))*180/Math.PI,scale}:null;
}
