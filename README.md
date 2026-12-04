# European PM2.5 forecasting research

## Course submission — 2026-12-04

Vigh Balázs, **Alkalmazott mesterséges intelligencia a gyakorlatban**:
**W2. Levegőminőség-előrejelző** (PM2.5 Atlas).
[Hungarian submission document](submission/2026-12-04/dokumentacio.html),
[PDF](submission/2026-12-04/Vigh_Balazs_PM25_Atlas.pdf) and
[portable-demo instructions](submission/2026-12-04/UTMUTATO.txt).
The submission includes a historical demo, selected unchanged evidence and a
Git bundle. `submission/2026-12-04/package_submission.py` builds the ZIP from a
clean committed revision. Large research arrays, original PyTorch checkpoints and credentials are excluded; the portable live demo includes a frozen inference export.
Current checks and access/schedule states are recorded in
[ellenorzes.json](submission/2026-12-04/ellenorzes.json); October operational
measurements remain explicitly dated historical evidence.

Forecast24 hourly PM2.5 values each day at08:00UTC, using preceding observations,
forecast weather and optional station/calendar context. Read [AGENTS.md](AGENTS.md)
for the task definition, constraints, verified results and scientific limitations.

The current reference is the unweighted staticTCN. Elevated-pollution detection,
onset timing, false alarms and real-time input availability remain research
questions; average MAE alone is insufficient. The paired weighted-loss candidate
failed its predefined screening criteria. No operational deployment is claimed.

## Repository contents

Acquisition/preparation scripts, model trainers, offline audits, diagnostics,
unit tests and experiment launchers are versioned. Small selected result
summaries, figures, dataset schemas and provenance are included at their original
paths; [RESEARCH_ARTIFACTS.json](RESEARCH_ARTIFACTS.json) inventories them.

Raw/processed arrays, downloaded caches, checkpoints, per-example exports,
virtual environments and local credentials remain on disk and are ignored.
Git is not a backup of those large research artifacts. Prepared manifests retain
original absolute paths/mtimes; regenerate preparation in a new output directory
when moving machines or rebuilding data instead of assuming they are portable.

## Research progression

- [Weather comparison](WEATHER_COMPARISON.md)
- [Event enrichment and replication](EVENT_REPLICATION.md)
- [Pre-issue precursor audit](PREISSUE_PRECURSORS.md)
- [Training objective audit](TRAINING_OBJECTIVE_AUDIT.md)
- [Controlled objective experiment](OBJECTIVE_EXPERIMENT.md)
- [Prediction-change audit](PREDICTION_CHANGE_AUDIT.md)
- [Discrimination audit](DISCRIMINATION_AUDIT.md)

Use the project's compatible virtual environment and consult the relevant
requirements files and script help. GPU runs require the compatible MX350/PyTorch
setup described inAGENTS.md. Read a launcher's defaults before running it; full
training and downloads are separate actions, never prerequisites for browsing.

This repository was initialized locally on2026-10-16. Commits follow the recorded
research milestones, using surviving current file snapshots. They do not recreate
unavailable historical revisions or backdate author/commit timestamps. See
[GIT_HISTORY.md](GIT_HISTORY.md). The configured GitHub remote is [balazsvigh/pm25_forecasting](https://github.com/balazsvigh/pm25_forecasting). Sites uses a separate sanitized source checkout. Remote configuration alone does not confirm a successful push.

## Live station network, experimental forecasts and prepared calibration

The public [PM2.5 Atlas website](https://pm25-atlas-live.vigh2003.chatgpt.site)
includes a street map with numbered station groups, latest provisional EEA measurements, and a
separate historical forecast explorer. City names/borders come from the basemap; circles show station values or group means
with PM2.5 colours and recent/total support. Missing/stale/error data is grey.
The catalogue covers all **298 trained stations**; current EEA PM2.5 files were
found for228. A separate Experimental forecast tab runs the frozen TCN with
live inputs and archives input/output snapshots in hosted R2. Forecasts are
withheld when inputs fail readiness checks. On2026-12-04 native Sites metadata
reports both the daily forecast and hourly observation tasks paused; their
configuration was preserved. Actual collection delays remain explicit. Live weather differs from
training, so prospective skill is not established. See the
[operational contract](operational/README.md) and [live data notes](website/LIVE_DATA.md).

For local live browsing, use Node 22+ and the pinned dependencies described in
[website/README.md](website/README.md), then `bash website/run_live.sh`.
For the historical-only local server:

```bash
python3 website/build.py --serve
```

Open http://127.0.0.1:8765/. The static server uses the small historical JSON
fixture and defaults to historical mode. No training or GPU is needed.
Satellite tiles require internet, with an offline coordinate-map option.

[PROBABILITY_CALIBRATION.md](PROBABILITY_CALIBRATION.md) specifies a chronological,
exploratory calibration study; no probability fit has run. A small versioned
historical fixture and frontend data contract are in
[web_data/README.md](web_data/README.md). The website keeps unavailable
probabilities explicit and historical results separate from live forecasts.

See [functional priorities](FUNCTIONAL_ROADMAP.md) for network-wide measurement refresh, forecast-hour playback, monitoring and prospective validation.

The final W2 hand-in includes `python3 bemutato.py --live` (Node22+, internet)
for local live observations/weather/frozen inference and a Python-only historical
fallback. Public hosted reads need no login; mutations require the owner or a
server-configured update key. See `operational/public_demo_audit_20261204.json`.

## Agent-free scheduled updates

`operational/scheduled_update.py` is the deterministic entrypoint for hourly
measurement collection and pre08UTC forecast preparation. It invokes only the
frozen network/data pipeline, has no LLM dependency and needs only the configured
PM25_UPDATE_KEY. The GitHub Actions workflow is prepared at
`.github/workflows/pm25-update.yml`. The public GitHub workflow is enabled, and
a manual cloud smoke run succeeded on2026-12-04; fresh Cottbus observations and
a new forecast were read back from the Site. No agent schedule was resumed.
See [scheduler setup and execution contract](operational/SCHEDULER.md) and
[real deterministic smoke evidence](operational/deterministic_runner_audit_20261204.json).

The scheduler is restricted to free public Actions compute: this public project
repository, a standard Linux runner, no artifact uploads/caches and a fail-closed
public-repository job guard. Bulk datasets, checkpoints and credentials remain
excluded by Git ignore rules. The first unattended hourly and preissue runs
still need verification; see [activation evidence](operational/github_actions_activation_20261204.json).
