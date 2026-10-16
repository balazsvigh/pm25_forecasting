# Offline seasonal event replication

Completed Poland, Germany and Czechia for January and July 2025. Canonical
comparison report:
`results/event_replication_202501_202507_20261009_v2/report.md`.
The six immutable enrichment case folders and their logs are under
`results/event_replication_202501_202507_20261009/`.

The study contains 11,124 source-usable station-days, 6,554 broadly defined
rises and 4,322 matches to non-rise controls (with replacement). It preserves
the original 3 µg/m³ and 25% rise definition and three-hour baseline; rises are
station-days, not independent atmospheric episodes or necessarily anomalies.

The strongest replicated association is PM10: mean event-minus-control
changes at the same forecast horizon are positive in all six cases, with
95% crossed-cluster intervals above zero. NO2, O3 and humidity results vary.
Germany has no available O3 pairs. Causes remain unknown; no independent
emission/fire evidence is joined.

At 50 km, a majority of well-observed neighbors rise for 27–59% of all rises,
depending on case. Another 24–59% have insufficient well-observed neighbors.
Unknown neighborhoods are not called isolated. Replication classification
requires >=2 usable neighbors, each with >=12 paired observed future hours,
unlike the pilot's summaries with looser neighbor coverage. Distance
sensitivity uses 25/50/100 km. Neighborhoods are within-country only.

Confidence intervals use 500 crossed station and three-day UTC-block
bootstrap replicates. Matched pairs share station and both event/control
block weights; same-block pairs use their block once. Seasonal mean-change
contrasts share station weights across months and resample blocks separately
within each month. Matching is held fixed. Fewer than five stations or five
blocks results in an omitted interval. These approximate intervals do not
remove confounding, account for model-seed variability or capture all long
pollution-episode dependence. January-versus-July is not an annual estimate.

The original expanded static TCN checkpoint is reconstructed using its saved
scalers for inference only. **January 2025 is training data and July 2025 is
validation data. Neither is held-out test performance.** Diagnostic errors
are stratified jointly by rise magnitude and spatial support to expose
composition differences. Original model artifacts and the PL/January-2026
pilot remain unchanged. No training or downloads were launched.

## Run from scratch into a new directory

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_replicate_pm25_event_enrichment.py'
python -m unittest discover -s tests -p 'test_pm25_replication_uncertainty.py'
python replicate_pm25_event_enrichment.py --out-dir results/event_replication_new
```

The script runs enrichment cases sequentially, records logs/provenance, then
performs CPU checkpoint inference and exports CSVs, a Markdown report and
summary figures. It rejects existing output directories. The initial six-case
run took 7:03 and peaked at 556,076 KiB (~543 MiB). Refinement reused its case
outputs, took 1:14 and peaked at 543,968 KiB (~531 MiB).

To generate a new summary from completed case folders:

```bash
python replicate_pm25_event_enrichment.py \
  --reuse-case-root results/event_replication_202501_202507_20261009/cases \
  --out-dir results/event_replication_summary_new
```

Individual case `trajectories.parquet`, neighbor pairs, controls and six-bin
plots remain auditable. Cases excluded from the original source events file
are counted against prepared-country sample indices in `coverage.csv`.
All cache-only wind fields retain their unknown unit labels; no physical
low-wind threshold is inferred from them.

## Held-out January/July 2026 replication (completed 2026-10-09)

Canonical results: `results/event_replication_heldout_202601_202607_20261009/report.md`.
PL, DE and CZ: 11,067 usable station-days, 6,770 rises, 180 distinct stations,
4,064 matched controls and 262,343 common valid target hours. Coverage excludes
67 prepared days absent from the original usable-events source. The existing
PL/January pilot was read without modification; five other cases were enriched
sequentially from local caches.

```bash
source .venv_pm25/bin/activate
python replicate_pm25_event_enrichment.py \
  --months 2026-01 2026-07 --prediction-source saved_test \
  --existing-case PL_202601=results/event_enrichment_PL_202601_20261009_v2 \
  --out-dir results/event_replication_heldout_new
```

The new saved-test mode executes no model. `evaluate_pm25_saved_test.py` checks
all 76,375 saved test examples against the original expanded dataset (timestamps,
global station mapping, targets and masks), then selects these cases. Persistence
uses the last originally observed finite history PM2.5, excluding interpolation;
95 selected days use an observation one or two hours old. All selected days
have a baseline. Rise definitions retain the original three-hour issue median,
which is deliberately distinct from the persistence baseline.

TCN hourly MAE is lower in all six cases, but paired station-day MAE intervals
include zero for CZ/January and DE/January. July hourly >=25 recall is CZ 3.14%
(15/477), DE 0% (0/220), PL 0.8% (1/125). Persistence detects more of these hours
with more false alarms. Threshold metrics are point estimates without confidence
intervals. Shared-majority rise subsets support clear paired MAE improvement
only for PL/January and CZ/July. Future-observed spatial coherence is retrospective;
these results do not establish that neighboring precursors are available at 08.

`tcn_vs_persistence.csv` has common-hour MAE/RMSE/bias and peak errors by case,
rise severity, spatial support and their joint strata. `paired_model_comparisons.csv`
has 500 crossed station/three-day UTC-block bootstrap intervals for station-day
MAE differences. Those day-weighted intervals estimate a different quantity from
hour-weighted global MAE. Existing missingness, fixed-control matching, minimum
cluster rules and causal limitations above still apply. Germany O3 remains absent
from these caches; causes remain unknown.

The run took 7:22, peak RSS 586,824 KiB (~573 MiB). Eight unittest tests passed
across saved-test evaluation, event replication and uncertainty modules. Output
verification checked coverage, uniqueness, masks, exact error sums, threshold
counts, spatial denominators and interval ordering. Both held-out plots were
visually inspected. No training or downloads; previous outputs preserved.
