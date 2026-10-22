# Historical forecast interface for the small website

The committed fixture is`demo_20261016/`. It is a small static-data package,
not a live forecast API. The website can load these JSON files without exposing
large tensors, checkpoints, credentials or local filesystem paths.

Read`manifest.json`, load`stations.json`, let the visitor select a station and
available issue date, then load the corresponding`forecasts[].url` relative
to the manifest directory. Match records by station_id and forecast_id, not
array position. A catalog entry includes its file SHA256 for integrity checks.
There are8 stations,3 dates each,24 target hours per forecast. Future exports
can extend the catalog without requiring the frontend to scan directories.

Schemas: `../schemas/historical_manifest.schema.json` and
`../schemas/historical_forecast.schema.json` (JSON Schema Draft7).
The exporter's semantic validator additionally checks hour ordering, horizon
boundaries, mask/null consistency and negative-prediction flags.

Required presentation behavior:

- Render the historical-research notice prominently;`operational=false`.
- Label all issue/target times UTC. If local display is later added, label the
  timezone and convert timestamps explicitly.08UTC issue targets09UTC through
  next-day08UTC; do not shift the first target to08.
- Plot`predicted_pm25` and separately styled retrospective`observed_pm25` in
  µg/m³. An observed zero is a real value;null means missing and creates a gap.
- Preserve negative predictions and mark their quality flag; do not silently
  clip the exported curve or imply physical plausibility is guaranteed.
- `exceedance_probability` is always null and`probability_status=not_fitted`.
  Display probabilities as unavailable, not zero. Do not derive them from
  concentrations or show invented confidence bands. A future evaluated
  probability export requires a versioned schema/status update.
- Never include observed future pollutants or observations as available-at-issue
  input data. This package separates forecast and retrospective truth.
- Put model version/research status and data limitations in the details/about
  view. No claim of independent test performance or operational availability.

Example hourly record shape:

```json
{
  "lead_hour": 1,
  "target_time_utc": "2025-02-15T09:00:00Z",
  "predicted_pm25": 12.5,
  "negative_prediction": false,
  "observed_pm25": null,
  "observation_status": "missing",
  "exceedance_probability": null
}
```

This illustration is a schema example, not a model result. Actual files preserve
saved model predictions and masked observations. The source base model was
selected using these validation periods. The dates sample winter/summer/autumn
for interface testing; they do not establish annual model or probability skill.

The local buildless HTML/CSS/JavaScript consumer is in
[`../website/`](../website/README.md). It packages copies of these JSON files
without modifying them. The hosted site now also has a separate live EEA
measurement API; these historical fixture files are never presented as live
forecasts. See [`../website/LIVE_DATA.md`](../website/LIVE_DATA.md).
See`../PROBABILITY_CALIBRATION.md` for scientific scope and reproduction.
