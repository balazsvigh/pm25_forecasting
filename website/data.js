// Pure data/geometry helpers. No fitted models or inferred probabilities.
export const countryNames = {AT:'Austria', CZ:'Czechia', DE:'Germany', HR:'Croatia', PL:'Poland', RO:'Romania', SI:'Slovenia', SK:'Slovakia'};
export const countryName = code => countryNames[code] || code;
export const displayName = station => station.site_name || station.name.replace(/^"(.*)"$/, '$1');
export const cityName = station => station.city || displayName(station);
export const dateLabel = value => new Intl.DateTimeFormat('en-GB', {day:'2-digit', month:'short', year:'numeric', timeZone:'UTC'}).format(new Date(value));
export const timeLabel = value => new Intl.DateTimeFormat('en-GB', {hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'UTC'}).format(new Date(value));
export const numberLabel = value => value === null ? 'Missing' : value.toFixed(1);
export const mean = values => values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
export const mercatorY = latitude => Math.log(Math.tan(Math.PI / 4 + latitude * Math.PI / 360)) * 180 / Math.PI;
export function project(station, view) {
  return [330 + (station.longitude - view.lon) * view.scale, 225 - (mercatorY(station.latitude) - view.y) * view.scale];
}
export function fitView(stations) {
  const xs = stations.map(s => s.longitude), ys = stations.map(s => mercatorY(s.latitude));
  const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  return {lon:(xmin+xmax)/2, y:(ymin+ymax)/2, scale:Math.min(38, 480/Math.max(1,xmax-xmin), 310/Math.max(1,ymax-ymin))};
}
// Starting a new subpath after a null preserves gaps, including single observations.
export function linePath(values, x, y) {
  let open = false;
  return values.map((value, i) => {
    if (value === null) { open = false; return ''; }
    const command = open ? 'L' : 'M'; open = true;
    return `${command}${x(i).toFixed(2)},${y(value).toFixed(2)}`;
  }).join(' ');
}
export function validateForecast(data, entry, manifest) {
  const fail = () => { throw new Error('This forecast does not match the supported historical data contract.'); };
  if (data.schema_version !== '1.0.0' || data.mode !== 'historical_research_demo' || data.operational !== false ||
      data.probability_status !== 'not_fitted' || data.observations_role !== 'retrospective_evaluation_only' ||
      data.units !== 'µg/m³' || data.forecast_id !== entry.forecast_id || data.station.station_id !== entry.station_id ||
      data.model_version !== manifest.model_version || data.issue_time_utc !== entry.issue_time_utc ||
      !Array.isArray(data.hours) || data.hours.length !== 24) fail();
  const issue = Date.parse(data.issue_time_utc);
  if (!Number.isFinite(issue) || new Date(issue).getUTCHours() !== 8 || issue % 3600000 !== 0) fail();
  data.hours.forEach((h, index) => {
    if (h.lead_hour !== index + 1 || Date.parse(h.target_time_utc) !== issue + (index + 1) * 3600000 ||
        !Number.isFinite(h.predicted_pm25) || h.exceedance_probability !== null ||
        h.negative_prediction !== (h.predicted_pm25 < 0) ||
        (h.observed_pm25 !== null && !Number.isFinite(h.observed_pm25)) ||
        h.observation_status !== (h.observed_pm25 === null ? 'missing' : 'observed')) fail();
  });
  if (data.target_start_utc !== data.hours[0].target_time_utc || data.target_end_utc !== data.hours[23].target_time_utc ||
      data.hours.filter(h => h.observed_pm25 !== null).length !== entry.observed_target_hours) fail();
  return data;
}
