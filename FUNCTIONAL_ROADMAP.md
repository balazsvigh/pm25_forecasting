# Functional priorities after the first live rollout

Status assessed2026-10-23. This is an implementation order, not a claim that the
research forecast is already a validated operational product. Existing system:
298 trained identities,228 current feed discoveries,224 issued/4 withheld in the
first prospective rolling rollout. The daily08UTC task is now paused; its
execution remains unverified. A separate hourly measurement task is registered
and enabled; its first unattended execution is also unverified. Deployment/evidence identifiers live
in `website/hosted/deployment.json` and `operational/deployment_audit_20261022.json`.

## 1. Make operation observable and verify the daily cycle

Implemented: independent durable observation storage/collection for298 stations,
hourly maintenance registration, run heartbeat/counts and service status.
Prepared/tested: pre08 capture with hard cutoff and08 release; not scheduled.
Remaining: observe unattended execution, decide when to resume forecasting,
validate provider quotas and delivery timeliness, add retention policy.

- Verify the first unattended run, its supported service access, provider quota,
  weather upload and immutable readback. Registration is not an execution test.
- Add network-wide observation collection independently of the daily forecast.
  Current archived network readings age after6h; foreground refresh covers only
  the selected/visible subset. A daily forecast job is not hourly monitoring
  of all298 stations. Store latest measurements separately from forecast pointers.
- Persist a per-run heartbeat/summary: intended issue, start/finish, model version,
  countries/stations attempted, issued, withheld, errors and reason counts.
- Show website service status and last successful network update, separately
  from each reading's measurement age. Flag missed runs and expired forecasts.
- Capture inputs before08UTC and freeze the as-of snapshot for a strict08UTC
  product. Current08:00–08:45 experiment records late collection accurately;
  it does not prove information was known exactly at08.
- Plan provider quotas, retry/backoff and storage retention for sustained use.
  Open-Meteo shared hosted egress already returned429; external updater/browser
  delivery works, but does not guarantee future quota or availability.

## 2. Measure prospective skill before promoting the product

Implemented: deduplicated latest evaluation summaries, completed/partial window
separation, paired persistence, country/horizon/concentration/rise diagnostics,
threshold recall/false alarms and negative-output counts. Still required:
sufficient completed prospective coverage and source-shift validation.

- Let saved forecasts mature; score against subsequently reported EEA targets
  with the existing identical-support persistence comparison. Report coverage
  alongside errors and distinguish missing truth from an accurate forecast.
- Add monitoring by station/country, horizon, baseline concentration and rise
  severity, including elevated-value recall/false alarms and negative outputs.
- Compare the live modelled-weather protocol with training inputs explicitly.
  Original ERA5/fixed-lead validation metrics do not certify the live source.
- Fit uncertainty/probabilities only under an appropriate new frozen protocol;
  retain not-fitted status until then. Do not infer probabilities from point values.

## 3. Make the map a forecast tool

Implemented: Measurements/Forecast selector, exact-cohort+1..24h playback,
bounded matrix API, city/site search, local saved places and shared extent/layer/
cohort/hour state. Forecast matrices reuse immutable saved outputs. Richer
station summaries and browser-permission location centring remain optional.

- Add a **Measurements / Forecast** layer selector and a+1..+24-hour timeline.
  All forecast markers at a selected time must share the target timestamp and
  compatible issue/model version; missing or withheld forecasts stay absent.
- Publish a compact, bounded network forecast matrix instead of downloading
  every full input archive on each slider movement. Show generation time and
  forecast age independently of target time. Preserve negative-output flags.
- Add a selected-station summary of the next6/24h, highest forecast hour and
  history/forecast transition, with persistence visible as a reference.
- Add city/site search, shareable map extent/layer/hour and optional saved places.
  Location centring should use browser permission, not silent location collection.

## 4. Extend coverage deliberately

- Investigate why the configured70 AT/CZ/HR stations have no current file under
  the tested EEA query. Do not interpret this as those countries having no data.
- Validate municipality metadata fallbacks and station continuity/relocations.
- New untrained stations require an embedding/generalization strategy and
  evaluation; never assign an arbitrary trained station's embedding.

## Map design implemented now

Street map is the default, with borders/city labels supplied by OpenStreetMap;
satellite and offline coordinates remain optional. Screen-space groups declutter
wide views, separating naturally on zoom. Circle numbers are rounded PM2.5
concentrations in µg/m³, **not AQI scores**. Group values are arithmetic means of
recent valid reports; the badge shows recent/total station support. Missing,
failed, negative/invalid or>6h-old reports do not enter the mean; measured zero does.
The drill-down exposes range, measurement-time span and all member stations.
These are station samples, not population-weighted regional air quality.

Soft colour halos can be switched off. They are a visual station/group layer,
not a continuous concentration estimate, a plume boundary or proof of conditions
in unmeasured areas. A continuous IQAir-style pollution field would need a
separate evaluated spatial model or independently sourced gridded product, with
its own coverage, time and provenance labels. Do not colour administrative areas
as though sparse station averages establish conditions everywhere inside them.

Visible map tiles are browser-fetched and use normal browser caching; no bulk
prefetch/offline tile download. See the official
[OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/).
For a larger public service, choose a tile provider/service arrangement that
matches its traffic and availability requirements.
