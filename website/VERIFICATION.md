# Website verification — 2026-10-22

## Live city-labelled colour map

- Three new unit tests pass for decimal band boundaries, observed zero versus
  invalid/missing values, stale/error/future greying, and city-label coverage.
- Thirteen live browser groups pass: real readings for all eight configured
  stations, city labels, all six actual computed CSS colours, selection preserving
  colour, grey missing/stale/error states, source age, retry and responsive views.
  One initial Slovak source timeout occurred; its error was explicit and grey.
  A later run received its valid feed. Checks match each actual response rather
  than assuming the upstream provider is always available.
- Five map browser groups and all 33 historical groups pass. Three tile/zoom
  tests and three Python packaging tests pass; historical JSON remains unchanged.
- An authenticated production probe returned a real recent Cottbus observation:
  interval end 2026-10-22T14:00Z, 4.371349 µg/m³. Temporary access was passed via
  hidden stdin and not saved. Updated deployment metadata is retained separately.
- City labels were verified from the existing local EEA municipality metadata.
  EEA hourly PM2.5 bands were verified against the official methodology page;
  the custom palette is labelled as PM2.5 only, not the complete multi-pollutant index.

## Station-map correction

Country-name labels replaced with individual station IDs; selected station name
and ID shown beside a Zoom to station control. Satellite mode hides the coordinate
grid. Added cursor-anchored wheel zoom, double-click and keyboard zoom, two-pointer
pinch, drag panning and a local satellite view centred on the selected station.

Five map browser check groups passed, including all eight station identities,
real browser pointer coordinates, cursor anchoring, zoom/centering, simulated
two-pointer pinch, drag and 390/800/1300-pixel layouts. Three projection/zoom unit
tests, three Python packaging tests and all 33 historical browser check groups
passed. Desktop satellite/station preview inspected. The same private Site was
updated through the source helper and native deployment; no data/model changes.
Authenticated production `/app.js` returned HTTP 200 and confirmed the new
station labels and Zoom to station wiring. Temporary Site test access was
passed through hidden stdin and never persisted.

## Satellite/live extension

- Deployed privately through Sites; successful deployment recorded in
  `hosted/deployment.json`. Research Git history, weights, tensors and caches
  were excluded from the separate, sanitized Site source repository.
- Real EEA audit: five recent pilot feeds and three unavailable feeds; compact
  provenance in `live_pilot_audit_20261022.json`. At audit time, the five latest
  valid measurement intervals ended at 12:00 UTC on 22 October 2026.
- Six backend unit tests pass: mask/zero/negative/future/identity/unit handling,
  duplicate conflict rejection, measurement-age freshness, URL allowlisting,
  byte limits and explicit unavailable/error handling with caching. One additional
  test checks satellite tile/station projection consistency and tile bounds.
- **12 live browser check groups passed** using the real local Worker backend:
  real satellite image loading, dated attribution, offline-map fallback, all
  eight station API/UI comparisons, missing/stale/error/retry behavior, historical
  separation, probability-unavailable labeling and 390/800/1300-pixel layouts.
- The original **33 historical browser check groups passed** after the new map
  and live tab were added. All 24 archived forecasts still agree with their
  source JSON. Three Python packaging tests passed for the expanded public build.
- Desktop satellite/live screenshot visually inspected. Hosted Worker artifact
  imports successfully and exports `default.fetch`; source push and archive
  identity were verified by the Sites source helper.
- Production access is owner-private. An unauthenticated production API probe
  correctly returned HTTP 401, so the live EEA response was verified through
  the identical local Worker, not an authenticated production browser session.
- Small current EEA requests, one current-weather probe and build dependencies
  were fetched for this authorized live extension. No training, inference,
  probability fitting, bulk historical downloads or new model evaluation.

## Original historical implementation

- Python packaging tests: **3 passed**. Public build includes only the five
  frontend assets, its ownership marker and 26 original JSON files. Every JSON
  byte matches its source; corrupt hashes, path escapes, unmanaged output and
  output symlinks are rejected. Managed rebuild verified.
- Installed Microsoft Edge headless, using an isolated ignored profile:
  **33 browser check groups passed** via `browser-checks.html`.
  All 24 forecasts checked against original JSON for chart points, hourly table,
  means/denominators, UTC dates and download links. Missing measurements remain
  gaps, not zero; path helpers retain zero and negative values. Invalid horizon,
  masks, forecasts and fabricated probabilities rejected.
- Country filtering, keyboard map selection, projection direction/fit, zoom/reset,
  hourly slider, bookmark reload, rapid station changes and simulated request
  failure/retry passed. Failed loads clear the previous station's values.
- No horizontal page overflow at **390, 800 or 1300 CSS pixels**. Desktop and
  exact-width mobile iframe screenshots visually inspected. A separate mobile
  iframe avoids Windows Edge's minimum desktop window width.
- Public HTTP page/data delivery checked locally. Python compilation and
  `git diff --check` passed.

No model training, inference, calibration, new scientific evaluation, dependency
installation, data downloads or publication was performed. Original exported
data and scientific results were preserved. This verifies the historical
interface, not live availability or model performance.

See [README.md](README.md) for reproducible local commands. Browser checks are
development-only and excluded from the public build.

## Live forecasting expansion —2026-10-22

- All298 trained embedding identities and static-context vectors checked against
  original expanded NPZ using bounded streamed mapping; checkpoint unchanged.
- Frozen JavaScript CPU runtime vs PyTorch:4 normalized oracle cases/96 outputs,
  max absolute difference1.91e-6µg/m³. Two real live-input cases independently
  checked, max difference3.82e-6µg/m³. No training or scientific test evaluation.
- Ten operational tests: input UTC/horizons/masks/zero/wind units, real v6 QC,
  legacy interpolation behavior, gating, exact station/pollutant identity,
  conflicting duplicates, country discovery coalescing, no backdating,
  immutable snapshot/output readback/idempotency, matched persistence support,
  fresh private weather delivery/location validation and cache ordering.
- Existing6 reader,3 air-quality,3 satellite and3 Python packaging checks pass.
- All33 historical browser groups still pass. New11 live network browser checks
  pass:298 options, separate prospective panel, real24-hour forecast/plot,
  generation timing, no archive leakage onto new stations,390/800/1300px layouts.
  Same checks pass after adding direct browser weather delivery. Desktop inspected.
- Native hosted deployment succeeded with R2 provisioned. Actual cloud weather
  request returned429; fixed with fresh client-delivered snapshots, not missing
  input substitution. Unattended-client smoke issued Cottbus/Katowice forecasts
  and independently read back both immutable inputs/output bundles from R2.

Country file discovery:228/298 configured stations (DE100,PL50,RO30,SI18,SK30;
AT0/30,CZ0/30,HR0/10). Discovery does not establish freshness or readiness.
All live forecasts remain explicitly experimental, source-shifted and without
calibrated probabilities. Future daily schedule execution/performance requires
later evidence, distinct from successful registration and this writer smoke test.

The initial whole-network hosted rollout completed at2026-10-22T15:32:53Z:
224 issued (DE100,PL47,RO30,SI18,SK29),4 withheld,0 request errors; all228
immutable input/output bundles independently read back. Two of the224 issued
runs reused the earlier hosted smoke. First targets16UTC22Oct, last15UTC23Oct;
no target observations were mature at verification. Per-station evidence is in
`operational/initial_rollout_20261022.csv`, with compact provenance in
`operational/deployment_audit_20261022.json`. Daily task registration/linked
readback confirms enabled08UTC schedule starting23Oct, not a completed future run.

## Clustered street map —2026-10-23 local /22UTC

Four new pure map tests pass: all298 identities represented once, deterministic
screen-space grouping with non-overlapping centres, responsive decluttering,
zoom/coincident sites, valid-only arithmetic means, observed zero, exclusion of
stale/error/invalid values, support/range and OSM tile geometry/official URL.
The representative298-station overview becomes9 desktop or6 mobile groups;
actual counts depend on viewport and zoom.

15 full-network browser checks pass, including rounded numeric circles, exact
mean and recent/total support from development-only synthetic readings, optional
shading, keyboard group drill-down, all member buttons, individual selection,
share links and390/800/1300px overflow. Real archived cloud summaries/current
EEA reads were used separately for the desktop preview; no test readings were
persisted, packaged or sent to a production writer.

Five updated navigation/layer browser groups pass (street default/attribution,
station coverage, anchored zoom, pan/pinch, optional satellite, offline fallback,
keyboard station choice and layouts). All33 historical browser groups and3
Python packaging tests pass. Existing3 satellite geometry and3 air-quality tests
pass. Desktop screenshot inspected: borders/cities render in street tiles,
clusters replace the many-station clutter, stale groups remain grey. Only visible
tiles are browser-requested with standard caching and origin referrer policy.
No model/training/inference protocol or cloud schedule change.


## Public interface cleanup —2026-12-04

12 anonymous-browser groups pass: owner/operations UI hidden, maintenance API
requests absent, assignment/model/debug text excluded from visible copy, update
time/summary/caveat retained, forecast timeline and historical data functional,
no overflow390/800/1300px. All20 owner functional and33 historical groups pass;
9 Node files and3 Python packaging tests also pass. User-facing probability
placeholder removed; data contract still rejects fabricated probabilities.
Administration remains owner-only and collapsed. Public access and backend
write authorization unchanged. The source archive/earlier course ZIP remains a
previous snapshot; current Site version is in hosted/deployment.json.
