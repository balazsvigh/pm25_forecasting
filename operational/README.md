# Prospective live forecasting experiment

The hosted service can now run the frozen static TCN on CPU for the
**298 trained station identities**. It does not need a laptop, GPU or retraining.
The map catalogue is distinct from the immutable eight-station historical demo.
A discovered feed is not a fresh reading or a guarantee of forecast readiness.

## Input and timing contract

- History: 48 hourly intervals ending at the reference hour, using EEA **End**
  timestamps, matching the training pipeline; PM2.5 / PM10 / NO2 / O3.
- Targets: reference +1 through +24 hours. No later observed pollutants enter inputs.
- EEA UTD/E2a: Validity=1, hourly aggregation, recognized µg/m³ units, finite
  non-negative values, completed one-hour intervals, exact station/pollutant
  identity. Conflicting duplicates become missing; no arbitrary upper cutoff.
- PM2.5/PM10 QC matches actual v6 code: PM2.5 >=50 **and** >1.5×PM10 **and**
  >PM10+20. This differs from the shorthand formula in early project memory.
- History interpolation matches actual legacy pandas behavior: at most the first
  two positions of an internal missing run are interpolated, even for longer
  runs. Original observation masks are retained. This implementation detail is
  documented rather than silently changing preprocessing of the frozen model.
- Weather: Open-Meteo Forecast API, `past_days=3`, `forecast_days=2`, UTC,
  **wind_speed_unit=kmh**, six weather features with meteorological u/v.
  Training used default km/h wind components; converting to m/s would break
  scaling. The past is modelled weather, **not ERA5**, and future weather is
  latest available forecast, **not fixed-lead previous runs**.
- Frozen train-only history/forecast/static scalers and all 298 embedding indices
  are reused. No fit, calibration, clipping or model selection occurs.
- Initial readiness policy, not a scientifically optimized classifier: at least
  36/48 observed PM2.5 hours; latest valid PM2.5 no more than 6h before reference;
  at least 42 complete history-weather hours; all 24 forecast-weather hours.
  Optional pollutants may be absent, retaining their masks.
- `rolling`: current whole-hour reference, next 24 whole future hours. Its issue
  hour can differ from the trained 08:00 hour: an additional distribution shift.
- `daily`: reference08:00UTC, only callable08:00–08:45UTC. Actual collection and
  generation times/delays are recorded. This is a **late prospective experiment**,
  never a claim that post08:00 downloads were known exactly at08:00. A run cannot
  start after the window or emit a first target that has already elapsed.

All outputs say experimental, operational=false, source-shifted and probability
not fitted. An exact08:00 service still needs pre-issue input capture and a
verified on-time scheduler, plus evaluation of that input protocol.

## Reproduce and verify

From the repository root, with the existing model environment:

```bash
PYTHONPATH=. .venv_pm25/bin/python operational/export_runtime.py
node website/hosted/tests/tcn.test.js
node website/hosted/tests/inputs.test.js
python3 website/build.py
node website/hosted/scripts/build.mjs
bash website/run_live.sh
```

Use Node22+; the local adapter has a temporary **in-memory development store**,
cleared on restart. Hosted execution uses Sites-provisioned R2 (`BUCKET`).
Exported serving weights, oracle cases and local probe snapshots stay ignored
under `website/hosted/runtime/`; the private server bundle embeds the weights
but does not expose them as a public asset. Research Git/checkpoints/datasets
are never pushed to the Site source repository.

Explicit bounded network probe (8 country URL-list requests, followed by only
selected stations' current-year pollutant files and live weather):

```bash
node website/hosted/scripts/probe.mjs DEBB044 PL0008A
PYTHONPATH=. .venv_pm25/bin/python operational/verify_runtime.py
```

The parity verifier checks real live-input predictions against PyTorch and all
298 static vectors against streamed/mapped original NPZ members. It does not
train or evaluate scientific test targets.

## Hosted operation

`GET /api/health`, `/api/stations`, `/api/coverage?country=DE` provide readiness,
trained catalogue and current file discovery. Discovery lists are cached per
country/species group, reused across stations. Map requests are bounded to the
selected station plus23 in the country filter, three concurrent frontend requests.
Map labels are thinned at crowded zoom levels; all station points/choices remain.

`POST /api/forecast?station=DEBB044&mode=rolling` collects inputs, gates and infers.
`GET /api/forecast?station=DEBB044` reads the latest result. Forecasts and complete
input snapshots are stored **together in one immutable R2 object** per model,
station, mode and reference hour. Concurrent isolates use conditional writes;
first successful run wins, repeated calls reuse it. Latest pointers use ETag
compare-and-swap and cannot roll back to older generations. Withheld results
are archived too. Failed acquisition returns explicit503; it never fabricates a
forecast or overwrites an earlier run. New hours can retry.

`GET /api/archive?station=DEBB044` pages immutable run keys (50/page; opaque cursor).
`GET /api/run?station=DEBB044&key=...` reads the exact saved forecast/input bundle.
`POST /api/evaluate?station=DEBB044&days=2` scores a matured daily forecast using
currently reported EEA observations and the same cross-pollutant QC. Missing
labels remain missing; model and originally-observed-history persistence use
identical target support. Evaluation snapshots are appended, retaining provisional
truth and fetch date. Days2/3/4 allow follow-up on delayed reports. No independent
prospective performance exists until these forecast targets have matured.

`GET /api/automation` retains the cloud task instructions and
`GET /api/runner.py` the credential-free standard-library client. Obtain supported
service access from Sites `get_site` at each run; never paste tokens into source,
commands, schedule prompts or logs. The client reads hidden stdin or an explicitly
provided environment value, sends it only to the configured Site origin, and
refuses redirects. The owner-private Sites dispatch boundary authorizes shared
writes; browser writes additionally require a matching Origin if supplied.
**Do not make this Site public without adding writer authorization first.**

```bash
python3 operational/run_hosted.py                   # discovery only
python3 operational/run_hosted.py --run --mode rolling --station DEBB044
python3 operational/run_hosted.py --run --mode daily --evaluate --output /tmp/new-summary.json
```

The cloud task uses at most3 concurrent requests,90s timeouts, one transient
retry and exact archived readback. The daily window prevents retrospective
backdating if the task starts late. Schedule registration is recorded separately;
it is not proof that a future run executed on time.

## Remaining evidence needed

Gather prospective daily forecasts and matured observations; audit issuance delays,
country/station readiness, source failures, missingness and seasonal shifts.
Report global/conditional errors, high-value and rise detection, false alarms,
negative outputs and aligned persistence before promoting the service. Do not
transfer old validation metrics to this weather protocol. Wider untrained station
coverage requires a justified embedding/context strategy and new validation;
never invent an embedding index for a new location.

### Weather delivery and provider limits

Production verification found Open-Meteo HTTP429 from the shared hosted egress.
The standard-library updater therefore fetches weather **from its own execution
environment**, in batches of10 coordinates, and uploads each fresh result to
`POST /api/weather?station=ID`. This endpoint validates body size, UTC/wind units,
station coordinates and a declared fetch age<=10min. Weather cache updates use
ETag conditions and cannot replace a newer record. The browser uses the same
flow directly from Open-Meteo for on-demand forecasts. It requires network access
to `api.open-meteo.com`; it sends **no Site credential** to that provider.

Hosted inference can reuse a delivered weather record for at most3h; every input
snapshot preserves its original fetch/receipt times and delivery provenance.
The caller's declared fetch time is not proof of exact historical availability.
If the updater/browser also receives429, the run fails explicitly; this is not
an unlimited-data service. Sustained/expanded use needs a provider quota plan.

`GET /api/network` reads bounded R2 summary metadata for the last collected
observations across the network, avoiding a new yearly-file download for every
map marker. Original measurement times age normally; observations older than6h
turn grey. Foreground country/selected-station refresh still queries EEA.

## First deployed rollout and schedule

On2026-10-22 the real hosted rollout issued224 forecasts (including2 reused
smoke runs) and withheld4, with zero request errors and228 exact immutable
input/output readbacks. See `initial_rollout_20261022.csv` and
`deployment_audit_20261022.json`. Targets16UTC22Oct through15UTC23Oct were
still future; these are live forecasts rather than historical replay.

Sites cloud task `Automation_744072ab7d7881919ae3433811ce464a` was registered daily
at08:00UTC, DTSTART2026-10-23. Its linked registration was read back using
`get_site`. It retrieves the exact published client/instructions and obtains
supported Site access at runtime. The writer/weather-upload/readback paths
were exercised before registration. On2026-10-23 native Sites metadata reports
this task **paused**; that state is preserved. Its unattended execution and
timeliness have not been verified.

## Independent measurements, playback and monitoring (2026-10-23)

`run_hosted.py --collect` refreshes all298 configured identities independently
of forecasting. Each durable observation write is read back; missing feeds stay
explicit, and source errors retain prior measurements with an error flag.
Three concurrent client requests and serialized bounded Parquet decoding per
Worker isolate limit memory pressure. Original measurement times age normally;
a recent collection attempt does not make an old reading fresh.

Hourly Sites task `Automation_af287360d6308191a8b874c6f5dba393` is enabled at
minute15UTC, starting2026-10-23T10:15UTC. It runs the published client's
`--maintenance` mode: measurements only, with recent-issue evaluation additionally
at10/16UTC. It does not generate forecasts or fetch weather. Registration and
manual writer/readback verification do not certify the first unattended run.

`--index-forecasts` exposes existing immutable outputs through compact map
matrices; it does not run inference. Forecast playback selects one model/issue
cohort and one exact target hour. Unavailable, withheld and negative values stay
out of group means. Measurement and forecast layers have distinct provenance.

`--evaluate --recent-evaluation` scores all indexed issues from the last four
days, so a newer forecast cannot prevent an older issue receiving its completed
score. `--latest-evaluation` selects only each station's current run. Both use subsequently reported
EEA observations. `/api/accuracy` defaults to completed windows; `?partial=1`
explicitly includes incomplete windows. Protocols remain separate. TCN and
persistence share identical hourly support. Coverage, MAE/RMSE/bias, negative
outputs, country/horizon/concentration/rise bins and threshold false alarms/
recall are exposed. Rise bins describe hourly change, not distinct episodes.
Revised evaluations replace only the latest summary for that exact immutable
run; evaluation archives remain separate. The dashboard summarizes14 issue days.

`/api/service-status` distinguishes run heartbeats, source counts and last
verified schedule configuration. A paused schedule is not a successful run.

`--run --mode preissue` is available07:00–07:55UTC. It refuses any processing or
source receipt crossing08UTC and holds prepared results until08UTC. This path
is prepared and tested, **not scheduled or certified on time**. The current
post-reference daily protocol remains separately labelled. Weather source shift
and prospective skill still require validation; probabilities remain not fitted.

## Public read access and authorized updates —2026-12-04

Canonical Site URL: https://pm25-atlas-live.vigh2003.chatgpt.site/ (returned by
the native deployment). Anonymous reading is enabled; all API mutations fail
closed unless Sites supplies the configured owner identity or the caller sends
the configured X-PM25-Update-Key. Secrets PM25_OWNER_EMAIL and PM25_UPDATE_KEY
are native server-only runtime values. Do not copy them into files/bundles.
The CLI reads PM25_UPDATE_KEY from process memory/environment when supplied;
service bearer access alone does not grant writes after public publication.
Obtain the key through the owner's secret-management process; do not resume
paused automations without restoring their authorized updater configuration.
The CLI uses its own PM25-Atlas-Research/1.0 identity: the default urllib client
was denied by the edge while the JavaScript client and identified Python
client succeeded. Redirects remain refused to avoid forwarding credentials.

Real current Cottbus inputs produced24 hours,2026-12-04T11UTC–12-05T10UTC;
immutable input/output readback verified. All298 measurement checks/readbacks
completed:194recent,1stale,103unavailable,0request errors. This is coverage/
execution verification, not prospective skill validation. Both schedules stay
paused. Public reads and forged-identity/mutation-denial checks are recorded
in public_demo_audit_20261204.json.

## Deterministic runner

Use `python3 operational/scheduled_update.py --task measurements` for collection
and `--task preissue` during07:00–07:55UTC for a prepared08UTC issue released at08.
PM25_UPDATE_KEY in the process environment is sufficient; no Site service token
or agent is required. `--task smoke --station DEBB044` exercises a single rolling
forecast without retraining. Unique execution logs capture failures and timeouts;
missing feeds/withheld cases remain distinct from request errors.

The repository includes ordinary GitHub Actions cron and a minimal source exporter.
They are prepared/tested, not an activated cloud schedule until an authorized
GitHub repository/secret and enabled Actions have been verified. See SCHEDULER.md.
The legacy agent schedules remain paused. CLI partial reports survive failures,
closed capture windows stop new requests and map-cohort finalization handles
partial retries without retaining stale station counts.
