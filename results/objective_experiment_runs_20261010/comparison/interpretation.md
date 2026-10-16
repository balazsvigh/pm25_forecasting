# Interpretation of the paired seed42 objective experiment

Both GPU runs completed at epoch33, selected epoch18 by global validation MAE,
on the same winter/summer development split. Saved summaries report
`test_evaluated=false` and `test=null`. No test inference was used for comparison.

| Validation metric | Baseline | Weighted |
|---|---:|---:|
| Global MAE (µg/m³) | 3.8067 | 3.8605 |
| MAE conditional on true ≥25 | 12.8275 | 11.9145 |
| ≥25 recall | 57.66% | 64.90% |
| ≥25 precision | 75.24% | 68.99% |
| ≥25 non-event-hour false-alarm rate | 2.05% | 3.15% |
| ≥25 post-issue high-hour recall | 26.83% | 38.36% |
| Summer ≥25 recall | 10.22% | 13.73% |
| Winter ≥25 recall | 68.38% | 75.00% |
| Winter ≥25 false-alarm rate | 7.67% | 11.43% |

The frozen screen fails: conditional ≥25 MAE improves7.12% rather than the
required10%; false-alarm rate increases1.100percentage points rather than≤1.
Global MAE cost1.42% is acceptable under the5% limit; pooled recall improves
7.25pp, passing the5pp requirement; winter/summer recall do not decline.
Do not alter thresholds after observing this result or promote the weighted
arm as a successful candidate under the original protocol.

This paired seed provides evidence that weighting changes the detection/error
tradeoff: better detection and less high-value underprediction accompany more
false alarms and worse ordinary-case/global error. It does not isolate loss
from optimization/early-stopping trajectory effects or establish a causal
explanation for atmospheric rises. Summer still misses approximately86% of
true ≥25 hours. Per-epoch diagnostics now exist to investigate tradeoffs;
checkpoint selection remains the frozen global-MAE rule, not retrospectively
chosen for peak recall.

Next useful analysis is a paired audit of newly raised false alarms and rescued
high hours in the saved validation predictions: season, country, lead time,
true concentration, issue baseline and post-issue versus already-high cases.
Inspect whether gains represent useful advance warning or mostly predicting
high values for longer after existing pollution. Keep the criteria and test
boundary fixed; do not start a weight search or test evaluation from this
failed screen. Further experiment design should follow that diagnosis.

This is one seed, so uncertainty about reproducibility remains. Original
comparison outputs and protocol were preserved; this file adds interpretation.
User GPU logs identify PyTorch2.5.1+cu118 on MX350(sm61), successful matrix probe,
baseline3:23:20 and weighted2:03:32 elapsed, peakRSS3,618,868/3,577,116KiB,
exit0 for both. Runtime differences do not establish a loss-induced speedup.
