# Paired objective prediction-change audit

Run on the existing selected-checkpoint validation predictions:

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_audit_pm25_prediction_changes.py'
OPENBLAS_NUM_THREADS=1 python audit_pm25_prediction_changes.py \
  --out-dir results/objective_prediction_changes_new
```

The destination must be new. Reads the original expanded dataset in streamed
mmap form and checks saved validation times, global stations, targets, masks,
last originally observed issue PM2.5 and observation age. Both arms must have
identical cohorts/scalers/configuration except objective weight/output path.
No existing results, model files or frozen screening gates are changed. No
training, inference, downloads or test-prediction reads.

Every valid hour belongs to exactly one of eight transitions for each of
15/25/35/50µg/m³: both correctly high; rescued high; lost high; both missed high;
both false alarm; new false alarm; removed false alarm; both correctly low.
Primary changed-hour rows retain dataset row, station, country, season, issue
and lead, actual and two predicted values, issue baseline/age/status, later
observed-high evidence and transition. All-hour partition tables provide the
denominators, avoiding selective interpretation of changed predictions alone.

Stratification:country, season, their joint groups, all24 leads, concentration,
issue status/age and change from issue. Station-days can belong to several
transition categories; counts are not independent regional episodes. Preserved
and lost hits/removed false alarms are reported alongside new gains/costs.

Post-issue means baseline<threshold, not an assertion of strict first onset.
First-observed-high timing is separately reported for qualifying station-days,
including a stricter cohort with every intervening target observed and a fresh
08UTC baseline. First predicted crossings are relative target-hour timing:
all forecasts were issued at08, so an earlier predicted crossing does not mean
an earlier-issued warning. An early false-alarm hour remains a false alarm in
the frozen hourly criterion even if high pollution occurs later in the day.
Missing baselines stay unknown; stale baseline ages stay explicit.

Crossed station/three-day UTC-block bootstrap (500 draws,seed42) gives exact
pooled recall/FAR differences and changed-hour composition ratios. Require≥5
support stations and blocks; omit unsupported intervals. Approximate dependence
handling, unadjusted descriptive intervals, no model-seed uncertainty. Future-
defined categories are retrospective, not deployment-time classifiers or causes.
An issue-high/target-low false alarm is consistent with predicting pollution
for too long; this alone does not prove a learned persistence mechanism.

Artifacts:transition_summary.csv, changed_hours_25.csv, station_day_changes.csv,
changed_hour_details.csv, post_issue_onset_timing.csv, onset_summary.csv,
paired_uncertainty.csv, metadata.json, report.md and illustrative example plots.
Scientific interpretation and completion details are recorded inAGENTS.md.

Completed2026-10-14:`results/objective_prediction_changes_20261014/report.md`.
Main audit1:40, peakRSS416,368KiB (~407MiB); timing postprocessing uses
`summarize_pm25_alarm_timing.py --audit-dir <new-audit-directory>` and must run
before the timing destination files exist. `net_changes_by_group.csv` derives
pooled rate differences and net hourly gains/costs from the partition tables.
Four tests and full output checks passed; plots inspected. All original inputs
and prior results unchanged. No training, inference, downloads or test reads.

Net≥25 result:+17,322 detected hours, +24,369 false alarms.60.4% of rescued hours
follow a below-threshold issue baseline. Only34.7% of new false alarms follow
an already-high baseline. New false-alarm targets have median17.85;64.5% below20.
Timing:35.8% after last observed high,26.9% between highs,13.8% before first,
23.5% with no observed high anywhere in the24-hour target window. Sensitivity
with fresh issue/fully observed horizon gives essentially the same composition.
Strict first-crossing recall rises9.22→17.05%; summer2.05→2.92%. The failed
screen remains failed; onset timing is still poor despite rescued later hours.
