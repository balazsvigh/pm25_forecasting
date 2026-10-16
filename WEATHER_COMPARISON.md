# Matched forecast-weather experiment

Prepared on 2026-10-08. Full training has not been started. CUDA is unavailable
in the current Codex session; the user chose preparation and smoke testing.

Run from the project directory in the compatible GPU environment:

```bash
source .venv_pm25/bin/activate
./run_pm25_weather_comparison.sh
```

The launcher checks CUDA with a real matrix multiplication, then trains
`temperature_only` and `full` sequentially. It refuses existing run roots and
smoke datasets, and does not fall back to CPU. Defaults:

- Shared cohort: `datasets_experiments/weather_complete_20261008/`.
- New run root: `results/weather_comparison_20261008/`.
- Output comparison: `results/weather_comparison_20261008/comparison/report.md`.
- Separate per-variant training logs, checkpoints, scalers, splits and predictions.
- Static context, channels 64, levels 4, kernel 3, dropout 0.15, batch 128,
  learning rate 0.001, Huber loss, seed 42, max 120 epochs, early stopping.

Use another new output path if the default run root already exists:

```bash
./run_pm25_weather_comparison.sh \
  datasets_experiments/weather_complete_20261008 \
  results/weather_comparison_second_run
```

`PM25_PYTHON` can override the interpreter; otherwise the launcher explicitly
uses `.venv_pm25/bin/python` rather than whichever Python is on PATH.

## Cohort and definitions

Issue dates start on 2024-01-20, after all five non-temperature forecast
features first become available on 2024-01-19 at 12 UTC. Every retained sample
has finite values and observed masks for all 24 × 6 forecast cells. There
were no completeness exclusions after the chosen start date.

| Split | Samples | First issue UTC | Last issue UTC |
|---|---:|---|---|
| Train | 125,321 | 2024-01-20 08:00 | 2025-04-07 08:00 |
| Validation | 75,051 | 2025-04-08 08:00 | 2025-12-18 08:00 |
| Test | 76,375 | 2025-12-19 08:00 | 2026-09-01 08:00 |

Both variants use the same cohort and explicit `processed/split.json`.
The source's array names, feature order, dtypes, station mapping, historical
inputs and context are retained. Source row indices and provenance are saved.
Validation/test boundaries are retained rather than recomputed as fractions
of the shorter cohort. Test timestamps, station indices, targets and masks
match the original expanded static run exactly.

Temperature-only disables the five **future forecast** non-temperature
channels by setting their values to NaN and masks to zero before scaler
fitting. They become zero-valued missing inputs after normalization. Historical
weather and pollutant inputs remain identical. The six-channel architecture
and parameter count stay the same across variants; this is a future-input
ablation, not a claim of weather-free forecasting. Only training rows fit
scalers, and validation selects each best checkpoint.

The comparison verifies run configuration and row alignment, uses the common
valid labels for both models and last-original-observation persistence, and
reports concentration/horizon/country/month metrics and hourly threshold
precision/recall. A paired issue-date bootstrap estimates a 95% interval for
MAE(full) − MAE(temperature-only). It groups all stations and 24 horizons at a
date together, but does not capture training-seed variability or longer
multi-day dependence. This initial comparison uses one seed.

Weather forecast issuance availability and publication delays remain separate
unresolved audits. Completeness-conditioned cohorts are not automatically
all-case operational evaluations. Existing datasets/results remain intact.

## Verification completed

- Eight unit tests passed across the audit, trace and comparison helpers.
- Disposable smoke cohort: 32 samples per split, 96 total.
- Both variants completed one epoch with channels 8 and levels 2 on CPU;
  same 5,529 parameters and same split/seed/settings. These are pipeline
  checks, **not scientific performance results**.
- Smoke comparison passed exact alignment and generated persistence,
  conditional metrics and the paired bootstrap output.
- All 13 prepared NPZ array headers validated; original test rows unchanged.
- GPU guard rejected CPU fallback without creating a run directory.
- Full cohort preparation used 88.66 seconds and 241,732 KiB peak RSS (~236 MiB).

Smoke output:
`results/weather_comparison_20261008_smoke/comparison/report.md`.

To reproduce cohort preparation, choose a new output directory:

```bash
python prepare_pm25_weather_comparison.py \
  --out-dir datasets_experiments/weather_complete_new
python -m unittest discover -s tests -p 'test_*pm25*.py'
```
