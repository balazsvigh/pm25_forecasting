# Prepared probability calibration and historical website data

Preparation only: no calibrator was fitted, no new TCN training or inference,
no downloads, and no test evaluation. The unweighted static TCN remains the
reference. The weighted-loss experiment remains failed under its frozen gates.

Prepared protocol and coverage:
`results/probability_calibration_prepared_20261016/`.
Website fixture: `web_data/demo_20261016/manifest.json`.
Interface: [web_data/README.md](web_data/README.md) and schemas in`schemas/`.

## Chronological development blocks

| Role | Issue dates in2025 | Station-days | Valid hours | True≥25 hours |
|---|---|---:|---:|---:|
| Calibrator fitting | Jan1–Jun30 | 53,556 | 1,270,285 | 179,151 |
| Warning-policy selection | Jul1–Sep30 | 27,129 | 640,820 | 5,097 |
| Development evaluation | Oct1–Dec18 | 23,084 | 543,581 | 54,830 |

All issue times08UTC; target windows09UTC through next-day08UTC. There are no
shared target hours across these boundaries; preceding-history overlap is
legitimate. The row assignment CSV is local/ignored; small protocol and coverage
are versioned. Missing targets are masked and never imputed.

**This is exploratory, not an untouched evaluation.** The base checkpoint was
already selected using all these2025 validation labels, and these periods have
been inspected in earlier diagnostics. A later chronological split prevents
calibrator/policy label reuse across blocks but cannot undo checkpoint selection
or prior analysis. Evaluation lacks spring/summer; policy-selection summer data
must not be called independent summer evaluation. Previously inspected2026 test
is also not pristine and is not accessed by this preparation.

## One fixed candidate, to fit only if separately requested

A score-only logistic sigmoid on`predicted_pm25/25`, with an intercept, L2
regularization,C1,lbfgs,max_iter1000; no class weights or oversampling. Fit only
finite observed calibration-block target hours. Require a positive coefficient;
otherwise the candidate fails. The constant reference probability is calibration
prevalence frozen before later blocks, not evaluation prevalence.

A positive scalar sigmoid preserves score ranking. It cannot improve ROC/AP;
its purpose is probability reliability and a separate alert operating point,
not a claim of newly predictable events. Do not present raw concentration
predictions or a simple concentration ratio as calibrated probabilities.

Use policy-selection labels only to select the maximum-recall deterministic
probability cutoff under a1% false-alarm ceiling, keeping ties together. If no
nonzero policy meets the budget, report the no-alert policy. Freeze before the
October–December report; do not reselect or refit after seeing that report.
The1% budget is an illustrative engineering choice, not a legal/health standard.

Report Brier score, skill versus the frozen calibration-prevalence reference,
clipped log loss(eps1e-6), fixed10-bin reliability, ROC/AP, support and frozen-
policy precision/recall/FAR. Screen for finite[0,1] probabilities, positive pooled
Brier skill and evaluation FAR≤1%; require≥100 positive hours from≥5 stations
and≥5 three-day UTC blocks, otherwise inconclusive. Conditional paired station/
three-day-block intervals do not include base-model/calibrator refit uncertainty.

Strong seasonal prevalence shift remains:calibration14.1%,policy0.8%,evaluation
10.1%. A summer-selected budget may fail in winter; report that failure without
moving the cutoff. Any further method choice needs its own development protocol.
Clean confirmation needs genuinely excluded future forecasts/observations or a
new base-model selection protocol. Calibration cannot resolve retrospective ERA5
or real-time EEA/forecast release/delivery limitations.

## Website-ready historical fixture

Eight stations, one per country, selected lexicographically among stations
covering fixed issue dates2025-02-15,2025-08-15,2025-11-15 with valid coordinates.
Selection does not inspect errors, target values or forecast severity.24 forecast
files,576 hourly points, versioned model ID from the actual checkpoint SHA256.
Null probability status is`not_fitted`; observations are explicitly hindsight.
Negative point forecasts are preserved and flagged, not silently clipped.
Public JSON omits local filesystem paths. This is data preparation, not a site
build, live service, deployment or publication.

## Reproduce into new destinations

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_prepare_pm25_probability_demo.py'
OPENBLAS_NUM_THREADS=1 python prepare_pm25_probability_demo.py \
  --out-dir results/probability_prepared_new \
  --demo-dir web_data/demo_new
```

Both destinations must be new. Preparation verifies saved validation targets,
masks,times and station indices against source arrays; no test prediction file
is read.6 unit tests passed. Draft7 schema validation used the already-installed
system jsonschema offline; no dependency download. All24 exports/catalog passed
schema, semantic, linkage and content-hash checks. All source hashes preserved.
Main5.18s,peakRSS213,076KiB(~208MiB). Probability fits and optimizer steps:zero.
