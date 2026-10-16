# Prepared static-TCN objective experiment

Prepared artifacts: `results/objective_experiment_prepared_20261010/`.
This is a development experiment, not a claim of improvement or an operational
forecast. No full training is launched by preparation or the default launcher.

## Frozen comparison

Use the original expanded dataset, with training issue times2022-01-01 through
2024-12-31 and validation2025-01-01 through2025-12-18. The original confirmation
boundary starts2025-12-19 and is kept separate. Validation includes all four
seasons (December is partial). There is no overlap of hourly target intervals:
December31 issue predicts through January1 08UTC, then validation starts at09.
Historical observations may overlap split boundaries as legitimate inputs.

Train both arms anew on the same split; original completed checkpoints are not
controls for this changed training cohort. The same full-weather static TCN,
channels64, levels4, kernel3, dropout.15, batch128, AdamW/LR settings, train-only
scalers and seed42 apply to both. Baseline is existing masked Huber δ1. Weighted
arm doubles weights for valid target labels≥25µg/m³, otherwise weight1:
`sum(weight * Huber) / sum(weight)`. Weights affect training loss only, never
inference features, masks or validation scores. Huber still caps each error's
loss derivative; this is a modest weighting hypothesis, not a switch to MSE.

Keep checkpoint selection, early stopping and learning-rate scheduling on
unchanged global validation MAE. This isolates the loss change; changing
selection at the same time would confound the experiment. Record every epoch's
validation diagnostics and save selected-checkpoint validation predictions.

## Decision rules before training

Screen the weighted arm against the new baseline using selected checkpoints:
- At least10% reduction in pooled validation hourly MAE conditional on true≥25.
- At least5 percentage points increase in pooled≥25 hourly recall.
- At most5% increase in global validation MAE.
- At most1 percentage point increase in≥25 non-event-hour false-alarm rate.
- No decrease in≥25 recall separately in winter or summer; missing support
  gives an inconclusive/failing screen, not a pass.

These are explicit engineering tolerances proposed for this experiment,
not scientifically established optimal thresholds. Do not change them after
seeing the arms. A single paired seed screens candidates; a favorable result
needs another predeclared paired seed and uncertainty analysis before a strong
conclusion. No architecture, weight, threshold or checkpoint search on2026.
The previously inspected test is not an untouched confirmation set.

## Evaluation and interpretation

Global MAE/RMSE/bias; conditional errors at15/25/35/50; TP/FP/FN/TN, precision,
recall and false-alarm rate; winter/spring/summer/autumn; retrospective rising
versus non-rising days; observed-peak errors and≥10 underprediction fractions;
post-issue threshold-crossing recall. The baseline is the last originally
observed finite history PM2.5, with age saved separately. Rise classification
uses peak minus this baseline >=max(3,.25*max(baseline,1)), which differs from
the earlier source-events06–08 median baseline and must not be conflated.
Post-issue high hours have a known baseline below the threshold. These
future-defined diagnostics are retrospective and are not inference features.

`--development-only` saves validation results and returns before test inference.
The launcher runs arms sequentially, checks CUDA by actual matrix multiplication,
refuses existing outputs and CPU fallback, verifies frozen input/code manifests,
then compares exactly aligned validation predictions and identical scalers.
It never calls the test evaluator. Historical ERA5 and actual EEA/forecast
reporting/release availability remain unresolved operational limitations.

## Commands

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_pm25_objective_experiment.py'
python prepare_pm25_objective_experiment.py --out-dir results/objective_prepared_new
bash run_pm25_objective_experiment.sh --check results/objective_prepared_new results/objective_runs_new
```

To intentionally start full GPU training after reviewing the protocol:

```bash
bash run_pm25_objective_experiment.sh --run \
  results/objective_experiment_prepared_20261010 \
  results/objective_experiment_runs_20261010
```

The default/no-argument launcher only checks readiness. The smoke dataset has
16 real train/validation samples and no test rows; it is not a training cohort.
Smoke uses train-only scaler fitting, real PMDataset/TCN forward, both losses
and diagnostics, no optimizer steps and no loaded checkpoint. Smoke outputs
are wiring checks, not scientific model scores. Existing results are preserved.

## Verified preparation —2026-10-10

Frozen split:281,050 train /103,769 validation /76,375 confirmation samples.
Valid development hourly labels:train6,454,359 (588,754≥25,9.12%);
validation2,454,686 (239,078≥25,9.74%). The extended validation window moves
2025 winter from training into development; the old trained checkpoints cannot
be reused as matched controls. Test rows remain entirely separate.

Twelve tests passed:weighted/default masked-loss behavior, empty-mask handling,
season/onset/missingness diagnostics, chronological split and decision gates,
original audit regressions, actual eval-only development boundary with no
optimizer/test prediction, fresh-output rejection and full aligned-comparison
integration with deliberately corrupted target rejection. Synthetic/untrained
fixtures are wiring tests, not model results. Readiness, forced-no-CUDA fallback
rejection and existing-output guards passed. CUDA is unavailable in this session;
full GPU execution was not tested here. Preparation took2:07, peak RSS481,252KiB
(~470MiB). The full-architecture real-data forward smoke uses16 samples and
zero optimizer steps. The boundary integration test loads only a locally
created untrained fixture checkpoint and never reads real confirmation labels.
