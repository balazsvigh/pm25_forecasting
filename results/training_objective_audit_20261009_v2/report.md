# Training objective and checkpoint audit

**The audit finds substantial elevated-label training coverage, a large validation distribution shift, and a selection metric that does not explicitly assess elevated pollution. It does not prove that changing the loss will fix missed events.**

Training contains **760,382 hourly labels ≥25 (10.65%)** and **126,597 ≥50 (1.77%)**. Validation contains **67,450 ≥25 (3.81%)** and **7,029 ≥50 (0.40%)**. Test shares are **11.18% ≥25** and **2.08% ≥50**. The validation issue window is April8–December18,2025 and omits January–March. These differences combine season/year/station effects; season alone is not proven to explain the shift.

Both completed runs use unweighted masked Huber δ=1 on unscaled targets. A 10µg/m³ error and a100µg/m³ error have the same per-label loss derivative magnitude before minibatch normalization. Elevated labels are still penalized: at the saved static checkpoint, ≥50 hours contribute **15.91% of test Huber loss** but only **2.39% of summed output-gradient magnitudes**. This is a retrospective test decomposition, not evidence of the gradients seen during training or their effect on parameter updates.

Checkpoint reconstruction exactly matches saved runs: none best31/stopped46; static best21/stopped36. Minimum validation RMSE occurs at35 and23, respectively, but the improvements are small and RMSE is not event recall. No full validation predictions or elevated-hour metrics were saved by epoch; **we cannot establish that an alternative checkpoint detects peaks better**.

Full-test static ≥25 recall is **57.72%**, whereas all-country July2026 recall is **11.46% (155/1,353 true hours)**. The earlier selected PL/DE/CZ July enrichment cases had0–3.1% recall, a different denominator. Global performance hides substantial seasonal variation; the model is not uniformly at near-zero recall.

A controlled loss-function experiment is justified as a hypothesis to test, with an unchanged baseline, development validation covering winter as well as summer, and per-epoch elevated-hour errors, precision/recall and false alarms. Specify weighting and selection criteria before confirmation; evaluate only after development choices are frozen. Do not tune on the already inspected2026 test. No experiment was launched by this audit.

## Elevated-label coverage

| split | station_days | valid_hours | hours_ge15 | fraction_ge15 | hours_ge25 | fraction_ge25 | hours_ge35 | fraction_ge35 | hours_ge50 | fraction_ge50 |
|---|---|---|---|---|---|---|---|---|---|---|
| test | 76375 | 1808661 | 473441 | 0.26176 | 202286 | 0.11184 | 98860 | 0.05466 | 37646 | 0.02081 |
| train | 309768 | 7136523 | 1947157 | 0.27284 | 760382 | 0.10655 | 345988 | 0.04848 | 126597 | 0.01774 |
| val | 75051 | 1772522 | 256895 | 0.14493 | 67450 | 0.03805 | 24054 | 0.01357 | 7029 | 0.00397 |

## Code and saved configuration

Huber delta1 in unscaled PM25 units; mean of finite masked labels within each minibatch. sign(error)*min(abs(error),delta)/valid_batch_labels; target concentration does not directly multiply weight. uniform sample shuffle; no class/severity/sample weights, no special elevated or onset loss. Equal-label weights within a batch; exact epoch weights depend on shuffled batch valid-label denominators.

global finite-label validation MAE; save if improvement >1e-4, patience15; LR ReduceLROnPlateau MAE patience5 factor0.5; train loss logged as mean batch means

## Saved best-checkpoint test concentration decomposition

| model | group | valid_hours | label_fraction | mae | bias | huber_loss_share | output_gradient_magnitude_share | threshold_recall | threshold_precision |
|---|---|---|---|---|---|---|---|---|---|
| none | all | 1808661 | 1.0 | 4.0161 | -1.01709 | 1.0 | 1.0 | nan | nan |
| none | ge25 | 202286 | 0.11184 | 13.37674 | -10.42728 | 0.40454 | 0.12638 | 0.57081 | 0.77088 |
| none | ge35 | 98860 | 0.05466 | 17.98385 | -15.51195 | 0.26835 | 0.06225 | 0.48349 | 0.71802 |
| none | ge50 | 37646 | 0.02081 | 26.58504 | -24.97734 | 0.15243 | 0.0239 | 0.37157 | 0.68234 |
| static | all | 1808661 | 1.0 | 3.97806 | -0.85399 | 1.0 | 1.0 | nan | nan |
| static | ge25 | 202286 | 0.11184 | 13.18213 | -10.74093 | 0.40269 | 0.12658 | 0.5772 | 0.77536 |
| static | ge35 | 98860 | 0.05466 | 18.08984 | -16.2383 | 0.27286 | 0.06244 | 0.467 | 0.73587 |
| static | ge50 | 37646 | 0.02081 | 27.43746 | -26.3859 | 0.15909 | 0.02394 | 0.33605 | 0.71962 |

## Checkpoint evidence

| model | reconstructed_best_epoch | reconstructed_stop_epoch | history_min_rmse_epoch | selected_val_rmse | min_val_rmse | selected_train_loss | last_train_loss |
|---|---|---|---|---|---|---|---|
| none | 31 | 46 | 35 | 5.02575 | 4.99382 | 3.2705 | 3.16468 |
| static | 21 | 36 | 23 | 4.97074 | 4.96778 | 3.32253 | 3.19701 |

## Static full-test monthly ≥25 detection

| group | true_high_hours | tp | fp | fn | recall | precision | false_alarm_rate | high_mae |
|---|---|---|---|---|---|---|---|---|
| 2025-12 | 11965 | 7198 | 3790 | 4767 | 0.60159 | 0.65508 | 0.04771 | 13.60787 |
| 2026-01 | 83148 | 53863 | 9811 | 29285 | 0.6478 | 0.84592 | 0.07198 | 14.87936 |
| 2026-02 | 45978 | 26040 | 8257 | 19938 | 0.56636 | 0.75925 | 0.05464 | 12.02577 |
| 2026-03 | 42967 | 25523 | 9715 | 17444 | 0.59401 | 0.7243 | 0.05513 | 10.60736 |
| 2026-04 | 9171 | 2880 | 1794 | 6291 | 0.31403 | 0.61617 | 0.00885 | 13.45853 |
| 2026-05 | 1834 | 168 | 119 | 1666 | 0.0916 | 0.58537 | 0.00055 | 16.63043 |
| 2026-06 | 3135 | 588 | 109 | 2547 | 0.18756 | 0.84362 | 0.00053 | 10.89086 |
| 2026-07 | 1353 | 155 | 64 | 1198 | 0.11456 | 0.70776 | 0.0003 | 15.44479 |
| 2026-08 | 2714 | 337 | 167 | 2377 | 0.12417 | 0.66865 | 0.00077 | 17.9145 |
| 2026-09 | 21 | 8 | 3 | 13 | 0.38095 | 0.72727 | 0.00043 | 13.25216 |

These use all countries in the original test split and differ from the earlier PL/DE/CZ event-enrichment subset.

## Interpretation

Test loss/output-gradient decomposition is retrospective for saved best checkpoints, not actual training gradients or parameter gradients. Unknown training error distribution prevents reconstructing actual training gradient/loss mass. Loss gradient magnitude does not give direction, parameter sensitivity, shared-parameter cancellation or optimizer update. Histories save only train_loss, val_mae, val_rmse, lr; no per-epoch thresholds or full validation predictions. Cannot establish another epoch improved tail recall, that loss caused misses, or that reweighting would improve skill. A change of loss/selection must be tested using development data; inspected test data cannot be used for tuning.

Country and issue-month coverage are in label_coverage.csv. Month is the issue month; targets can cross into the following month. Labels are hourly observations, not unique pollution episodes. Nominal loss fractions are counts under equal weights, not measured training-error shares. Expected elevated labels per batch is an expectation under uniform station-day sampling, not independent event probabilities. Full saved test files have exact time/station/target/mask alignment. Existing outputs preserved; no checkpoint loading, inference, training or downloads.

[Coverage and selection figure](objective_audit.png)


Execution:8.00s, peak RSS330,284KiB (~323MiB). Four unit tests passed, including masked-loss formula/gradient checks against the actual training function. Split/group counts, masks, loss/gradient partitions, confusion counts and early-stop reconstruction checked; all input size/mtime manifests unchanged. Figure visually inspected. Both audit versions preserved; v2 is canonical.
