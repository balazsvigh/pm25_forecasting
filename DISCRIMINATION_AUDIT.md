# Validation discrimination diagnostic

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_audit_pm25_discrimination.py'
OPENBLAS_NUM_THREADS=1 /usr/bin/time -v python audit_pm25_discrimination.py \
  --out-dir results/objective_discrimination_new
```

Canonical run: `results/objective_discrimination_20261015/report.md`.
Compares baseline, weighted TCN and last-original-observation persistence for
true hourly PM2.5≥25. Overall and winter/spring/summer/autumn cohorts follow
issue-month UTC. All three models use the same finite observed target hours;
missing persistence excludes those hours for every arm, with counts reported.
Saved validation target/mask/time/station alignment is rechecked against the
source NPZ. Original issue-value/mask verification from the October14 audit is
reused only when every certified input remains unchanged.

Exact ROC and precision–recall curves keep score ties together. AP is the
non-interpolated sum of precision times recall increments; ROC AUC uses
trapezoids across tied groups. Persistence's many ties are not randomized or
split. Fixed FPR ceilings:0.1%,0.5%,1%,2%,5%,10%, plus each cohort's empirical
baseline score25 FPR. Select maximum attainable recall under the same integer
FP ceiling; report actual FPR and unused tie-related budget. Baseline can
include a few extra positives below25 without increasing FP at that ceiling.
All concentration cutoffs are retrospective curve descriptions, not deployable
risk thresholds or changes to the physical target≥25 definition.

Report exact counts/metrics/cutoffs and full compressed curve arrays. Figures
thin only for rendering; ROC view emphasizes FPR0–15%. PR reference is cohort
prevalence, which differs sharply by season. AP comparisons between models
within one cohort are meaningful; differences in AP across seasons also reflect
prevalence. Concentration scores are not calibrated event probabilities.

500 crossed station/3-day UTC-block bootstrap draws give conditional paired
recall/FPR contrasts at the already selected fixed cutoffs. Cutoffs are not
reselected in bootstrap draws; FPRs need not remain matched in those draws.
These are not CIs for oracle matched-FPR maxima, ROC AUC or AP. No model-seed
variability, independent replication, untouched confirmation or fitted
probability calibration. Validation was already used to select checkpoints;
cutoffs selected and scored on these labels are optimistic/descriptive.

Results support retaining the unweighted baseline:at its pooled2.049% FPR
ceiling recall57.67% versus weighted55.82% and persistence38.92%. At2% ceiling,
recall57.23%/55.33%/38.51%. Weighted loses at pooled0.1–2% budgets and every
examined winter budget, essentially ties at pooled5%, gains slightly at10%.
Summer point gains are modest:AP.221→.240 and matched-ceiling recall10.27→11.84%,
but the conditional fixed-cutoff recall interval spans zero. Overall AP worsens
.731→.724 while AUC barely improves.948→.949; a single summary AUC hides relevant
low-FPR and seasonal tradeoffs. Both TCNs beat persistence at all examined
budgets/cohorts. This is not a uniform additive shift, since ranking changes
across seasons; native score25 recall improvement does not establish better
ranking at a fixed false-alarm budget. Original screening remains failed.

Source dataset and all previous outputs unchanged. No fitting, training,
inference, downloads or test evaluation. Five unit tests plus consistency and
input-preservation checks passed; both final figures inspected. Main21s,
peakRSS477,584KiB (~466MiB), plus a brief figure-layout refinement.
