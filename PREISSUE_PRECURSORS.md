# Offline pre-issue precursor diagnostic

Run with the existing virtual environment and local enrichment/cache outputs:

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_diagnose_pm25_precursors.py'
/usr/bin/time -v python diagnose_pm25_precursors.py \
  --out-dir results/preissue_precursors_new
```

The output directory must be new. The script uses the existing twelve PL/DE/CZ
January/July 2025 and 2026 cases; it neither executes models nor requests data.
Definitions are written before extracting any case. Training January 2025 and
validation July 2025 complete before the unchanged test confirmation cases.
The 2026 outcomes were already inspected in prior research: this is temporal
replication with fixed definitions, not a pristine untouched test.

For each pollutant, compare medians in two three-hour observation windows six
hours apart. At zero delay the windows are 00–02 and 06–08 UTC; at one-hour
delay 23–01 and 05–07; at three-hour delay 21–23 and 03–05. Require at least two
original finite observations per window. Missing readings remain missing.
Neighbors are same-country stations in the combined dataset, within 25/50/100km,
excluding the focal station. Raw cleaned local AQ observations supply every
neighbor even if that neighbor has no usable source event that day. At least
two neighbors with valid trends are required. Record the mean neighbor change
and fraction rising by >=3 µg/m³ and >=25% of its earlier-window median
(denominator floored at1). Counts and delay sensitivity are explicit.

Forecast changes use fixed leads 19–24 minus 1–6, with at least four finite
values in each window. Precipitation totals require all24 values. There is no
observed-future-peak anchoring. Only forecast columns enter weather features;
ERA5 is excluded. Fixed-lead metadata imply nominal creation at target minus
24h, but model release/delivery timestamps are absent. Forecast availability
remains provisional; cache wind/precipitation units are not independently
certified. Observation-time cutoffs and 1/3h delay tests do not certify actual
EEA reporting latency or exclude later data revisions.

Controls: non-rising days from the same station/month, one match per rise,
closest one-hour-delayed recent PM2.5 baseline within ±5µg/m³; ties favor earliest
date, replacement allowed. Matching uses no future covariates, weather reanalysis,
or model outputs. Matching on baseline can create regression-to-the-mean and
does not establish added value beyond full local history.

Outputs:
- Per-case features, valid-window counts, neighbor counts and source labels.
- Feature distributions and missingness for rising and non-rising days.
- Fixed-match event-minus-control associations with 500 crossed station/3-day
  UTC-block bootstrap intervals, jointly resampling reused control dates.
- Primary-feature associations by all six rise bins; all-feature overall
  associations and spatial/delay sensitivity.
- Fixed, unfitted local-rise and neighbor-majority warning metrics for future
  station-day rises >=3/5/10/15/25/40. These are not hourly threshold metrics.
  Missing warnings are unknown and excluded with denominators reported.
- Coverage, exact matches, frozen definitions, provenance, report and figure.

Minimum five stations and five time blocks are required for intervals. Matching
is fixed, not repeated within bootstrap draws. Intervals are approximate,
feature-specific and unadjusted for multiple comparisons. No causal or fitted
prediction-skill claim follows from these associations. All previous outputs
remain unchanged. `AGENTS.md` records the completed run and verified findings.

Completed 2026-10-09: `results/preissue_precursors_20261009_v2/report.md`.
22,191 station-days, 13,324 rises, 10,795 baseline-only matched pairs across
180 stations. Overall lag1/50km neighbor mean-change and rising-fraction
intervals include zero in all twelve cases, as do local PM2.5 morning-change
intervals. Fixed neighbor warning recall on available 2026 days is4.8–18.8%.
Common-cohort precision lift versus rise prevalence is0.52–1.07. This does not
justify a neighbor-input training run on the tested definitions and does not
prove inherent unpredictability. An isolated PL/January2026 forecast-RH
association is exploratory, not repeated development evidence.

`common_warning_metrics.csv` compares local/neighbor warnings on identical
available days, reporting prevalence and precision lift. Warning metrics are
point estimates without intervals, distinct from matched-association bootstrap
intervals. The main run took3:34, peak RSS595,812KiB (~582MiB), plus a short
postprocessing pass for common-cohort rates. Eleven tests and output consistency
checks passed. The initial failed directory is retained; canonical output isv2.
