# European PM2.5 forecasting research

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
[GIT_HISTORY.md](GIT_HISTORY.md). No remote is configured or publication performed.

## Historical website and prepared calibration

The local [PM2.5 Atlas website](website/README.md) includes a clickable station
coordinate map, country/station/date selectors, and a 24-hour forecast versus
later-observed chart. Launch it with:

```bash
python3 website/build.py --serve
```

Open http://127.0.0.1:8765/. It uses only the small historical JSON fixture;
no training, downloads, database or GPU is needed. It is not a live forecast
service, and has not been published.

[PROBABILITY_CALIBRATION.md](PROBABILITY_CALIBRATION.md) specifies a chronological,
exploratory calibration study; no probability fit has run. A small versioned
historical fixture and frontend data contract are in
[web_data/README.md](web_data/README.md). The website keeps unavailable
probabilities explicit and historical results separate from live forecasts.
