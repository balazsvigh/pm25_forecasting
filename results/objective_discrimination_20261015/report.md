# Validation discrimination diagnostic

**The weighted arm does not give a consistent discrimination improvement at matched false-alarm budgets. Retain the unweighted baseline as the reference; the original frozen screen remains failed.**

Compared2,452,608 common valid target hours across103,649 station-days, with238,999 true≥25 labels. Excluded2,078 hours from120 days with missing persistence baselines for all three models. Thus these denominators differ slightly from the full original validation comparison. Stale but finite persistence baselines remain explicitly counted; source issue values were previously independently verified and all certified inputs are unchanged.

At the baseline's pooled native25 false-alarm ceiling **2.049%**, maximum attainable deterministic recall is **57.67% baseline,55.82% weighted,38.92% persistence**. At the fixed2% ceiling: **57.23%,55.33%,38.51%**. Weighted loses at every pooled0.1–2% budget, essentially ties at5% and gains0.63pp at10%. Native score25 weighted recall rises largely alongside a looser false-alarm operating point; it does not demonstrate better low-false-alarm discrimination. The weighted diagnostic cutoff near27.41 at the baseline ceiling is not a proposed deployed threshold or a change to the true≥25 definition.

Winter shows the clearest negative tradeoff:at its native baseline ceiling recall **68.39%→65.91%**; weighted is worse at all examined winter budgets. Spring and autumn vary by budget. Summer has modest point gains across the examined ceilings:AP **.221→.240**, and recall **10.27%→11.84%** at its native baseline ceiling. The conditional fixed-cutoff summer recall interval spans zero; no strong summer generalization claim follows. Both TCNs outperform persistence at every examined matched budget and cohort.

Overall AP worsens **.7308→.7240**, despite ROC AUC barely rising **.9477→.9485**. Winter AP worsens.8018→.7909. AP changes across seasons also reflect prevalence (winter26.8%,summer0.9%); compare arms within the same cohort. A global AUC alone hides the relevant false-alarm/seasonal tradeoffs.

Scores are not shifted uniformly:weighted raises57.0% of common predictions, with median shift+.166µg/m³; ranking improves in some regions of the curves and worsens elsewhere. A strict additive shift would leave exact ranking curves unchanged, which is explicitly unit tested. The evidence supports an uneven ranking change plus a different native operating point, not a universally better event detector or an exact constant-offset explanation.

At native-baseline full-cohort selected cutoffs, the conditional paired recall contrast is **−1.85pp**, approximate95% interval **[−3.43,−0.14]**. This is a fixed-cutoff bootstrap:the thresholds are not reselected and FPRs are not constrained to remain equal in each resample. It is **not** a CI for the optimally matched-FAR contrast, AUC/AP, seed variability or untouched test performance.

Do not increase weights or launch another full run based on these results. A next development design can separate calibrated exceedance-warning probabilities/decision thresholds from the concentration point forecast, using a chronological calibration/evaluation separation. No such fit was performed here, and current retrospective cohort cutoffs must not be deployed as calibrated alerts.

## Common coverage

| cohort | station_days | common_station_days | original_valid_hours | common_hours | excluded_hours | positive_hours | negative_hours | prevalence | missing_persistence_days | stale_persistence_days |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 103769 | 103649 | 2454686 | 2452608 | 2078 | 238999 | 2213609 | 0.097447 | 120 | 1412 |
| winter | 22835 | 22828 | 542880 | 542761 | 119 | 145408 | 397353 | 0.267904 | 7 | 258 |
| spring | 27167 | 27144 | 643483 | 643062 | 421 | 52140 | 590922 | 0.081081 | 23 | 320 |
| summer | 27262 | 27246 | 645824 | 645547 | 277 | 5811 | 639736 | 0.009002 | 16 | 316 |
| autumn | 26505 | 26431 | 622499 | 621238 | 1261 | 35640 | 585598 | 0.057369 | 74 | 518 |

## Ranking metrics and native score25 points

| cohort | model | positive_hours | negative_hours | prevalence | roc_auc | average_precision | native25_tp | native25_fp | native25_recall | native25_fpr | native25_precision |
|---|---|---|---|---|---|---|---|---|---|---|---|
| all | baseline | 238999 | 2213609 | 0.09745 | 0.94766 | 0.73076 | 137825 | 45352 | 0.57668 | 0.02049 | 0.75241 |
| all | weighted | 238999 | 2213609 | 0.09745 | 0.94854 | 0.72402 | 155123 | 69695 | 0.64905 | 0.03148 | 0.68999 |
| all | persistence | 238999 | 2213609 | 0.09745 | 0.89743 | 0.56173 | 137653 | 103159 | 0.57596 | 0.0466 | 0.57162 |
| winter | baseline | 145408 | 397353 | 0.2679 | 0.91271 | 0.80185 | 99449 | 30496 | 0.68393 | 0.07675 | 0.76532 |
| winter | weighted | 145408 | 397353 | 0.2679 | 0.91038 | 0.79087 | 109065 | 45406 | 0.75006 | 0.11427 | 0.70605 |
| winter | persistence | 145408 | 397353 | 0.2679 | 0.86412 | 0.68971 | 94550 | 45102 | 0.65024 | 0.11351 | 0.67704 |
| spring | baseline | 52140 | 590922 | 0.08108 | 0.93269 | 0.66348 | 23627 | 7444 | 0.45315 | 0.0126 | 0.76042 |
| spring | weighted | 52140 | 590922 | 0.08108 | 0.93324 | 0.66455 | 26537 | 10732 | 0.50896 | 0.01816 | 0.71204 |
| spring | persistence | 52140 | 590922 | 0.08108 | 0.8885 | 0.47631 | 30085 | 34362 | 0.577 | 0.05815 | 0.46682 |
| summer | baseline | 5811 | 639736 | 0.009 | 0.86894 | 0.22098 | 594 | 355 | 0.10222 | 0.00055 | 0.62592 |
| summer | weighted | 5811 | 639736 | 0.009 | 0.87446 | 0.24025 | 798 | 494 | 0.13733 | 0.00077 | 0.61765 |
| summer | persistence | 5811 | 639736 | 0.009 | 0.82827 | 0.11847 | 1143 | 5192 | 0.1967 | 0.00812 | 0.18043 |
| autumn | baseline | 35640 | 585598 | 0.05737 | 0.93683 | 0.56435 | 14155 | 7057 | 0.39717 | 0.01205 | 0.66731 |
| autumn | weighted | 35640 | 585598 | 0.05737 | 0.94132 | 0.56672 | 18723 | 13063 | 0.52534 | 0.02231 | 0.58903 |
| autumn | persistence | 35640 | 585598 | 0.05737 | 0.84274 | 0.31247 | 11875 | 18503 | 0.33319 | 0.0316 | 0.39091 |

## Recall at baseline native25 false-alarm ceiling

| cohort | model | fpr_budget | achieved_fpr | score_cutoff | recall | precision |
|---|---|---|---|---|---|---|
| all | baseline | 0.02049 | 0.02049 | 24.99978 | 0.57669 | 0.75242 |
| all | weighted | 0.02049 | 0.02049 | 27.41392 | 0.55817 | 0.74629 |
| all | persistence | 0.02049 | 0.02049 | 32.156 | 0.3892 | 0.67225 |
| winter | baseline | 0.07675 | 0.07675 | 24.99978 | 0.68394 | 0.76532 |
| winter | weighted | 0.07675 | 0.07675 | 27.41109 | 0.6591 | 0.75861 |
| winter | persistence | 0.07675 | 0.07662 | 28.602 | 0.54062 | 0.72082 |
| spring | baseline | 0.0126 | 0.0126 | 24.99958 | 0.45318 | 0.76044 |
| spring | weighted | 0.0126 | 0.0126 | 26.92656 | 0.44359 | 0.75652 |
| spring | persistence | 0.0126 | 0.01256 | 39.71178 | 0.24825 | 0.6356 |
| summer | baseline | 0.00055 | 0.00055 | 24.98324 | 0.10274 | 0.6271 |
| summer | weighted | 0.00055 | 0.00055 | 25.81628 | 0.1184 | 0.65964 |
| summer | persistence | 0.00055 | 0.00053 | 55.31867 | 0.05438 | 0.48097 |
| autumn | baseline | 0.01205 | 0.01205 | 24.99973 | 0.39722 | 0.66734 |
| autumn | weighted | 0.01205 | 0.01205 | 27.96062 | 0.39178 | 0.66427 |
| autumn | persistence | 0.01205 | 0.01197 | 31.339 | 0.18802 | 0.48873 |

## Matched-budget recall differences

| cohort | budget_name | fpr_budget | baseline | persistence | weighted | weighted_minus_baseline | persistence_minus_baseline |
|---|---|---|---|---|---|---|---|
| all | baseline_native25_fpr | 0.02049 | 0.57669 | 0.3892 | 0.55817 | -0.01852 | -0.18749 |
| all | fpr_0.001 | 0.001 | 0.13509 | 0.03543 | 0.12034 | -0.01475 | -0.09966 |
| all | fpr_0.005 | 0.005 | 0.32054 | 0.14831 | 0.30214 | -0.01841 | -0.17224 |
| all | fpr_0.01 | 0.01 | 0.43994 | 0.25097 | 0.41627 | -0.02367 | -0.18897 |
| all | fpr_0.02 | 0.02 | 0.57229 | 0.38513 | 0.55327 | -0.01902 | -0.18716 |
| all | fpr_0.05 | 0.05 | 0.74094 | 0.59055 | 0.74131 | 0.00037 | -0.1504 |
| all | fpr_0.1 | 0.1 | 0.85156 | 0.73228 | 0.85787 | 0.00631 | -0.11929 |
| autumn | baseline_native25_fpr | 0.01205 | 0.39722 | 0.18802 | 0.39178 | -0.00544 | -0.2092 |
| autumn | fpr_0.001 | 0.001 | 0.08541 | 0.02189 | 0.07896 | -0.00645 | -0.06352 |
| autumn | fpr_0.005 | 0.005 | 0.25359 | 0.09725 | 0.23802 | -0.01557 | -0.15634 |
| autumn | fpr_0.01 | 0.01 | 0.36521 | 0.16437 | 0.35396 | -0.01125 | -0.20084 |
| autumn | fpr_0.02 | 0.02 | 0.4947 | 0.25359 | 0.49935 | 0.00466 | -0.24111 |
| autumn | fpr_0.05 | 0.05 | 0.67999 | 0.42997 | 0.70205 | 0.02205 | -0.25003 |
| autumn | fpr_0.1 | 0.1 | 0.81218 | 0.58412 | 0.82896 | 0.01678 | -0.22806 |
| spring | baseline_native25_fpr | 0.0126 | 0.45318 | 0.24825 | 0.44359 | -0.00959 | -0.20493 |
| spring | fpr_0.001 | 0.001 | 0.1398 | 0.0286 | 0.14342 | 0.00362 | -0.1112 |
| spring | fpr_0.005 | 0.005 | 0.30813 | 0.1202 | 0.30282 | -0.00531 | -0.18794 |
| spring | fpr_0.01 | 0.01 | 0.41442 | 0.21554 | 0.40491 | -0.00951 | -0.19889 |
| spring | fpr_0.02 | 0.02 | 0.5347 | 0.33203 | 0.52777 | -0.00692 | -0.20267 |
| spring | fpr_0.05 | 0.05 | 0.68742 | 0.54028 | 0.69593 | 0.00852 | -0.14714 |
| spring | fpr_0.1 | 0.1 | 0.79756 | 0.69778 | 0.8013 | 0.00374 | -0.09979 |
| summer | baseline_native25_fpr | 0.00055 | 0.10274 | 0.05438 | 0.1184 | 0.01566 | -0.04836 |
| summer | fpr_0.001 | 0.001 | 0.13423 | 0.07675 | 0.14989 | 0.01566 | -0.05748 |
| summer | fpr_0.005 | 0.005 | 0.26949 | 0.1652 | 0.28067 | 0.01119 | -0.10428 |
| summer | fpr_0.01 | 0.01 | 0.33591 | 0.21236 | 0.34951 | 0.01359 | -0.12356 |
| summer | fpr_0.02 | 0.02 | 0.41748 | 0.28756 | 0.4316 | 0.01411 | -0.12993 |
| summer | fpr_0.05 | 0.05 | 0.53106 | 0.439 | 0.55533 | 0.02426 | -0.09207 |
| summer | fpr_0.1 | 0.1 | 0.64619 | 0.58389 | 0.6634 | 0.01721 | -0.0623 |
| winter | baseline_native25_fpr | 0.07675 | 0.68394 | 0.54062 | 0.6591 | -0.02483 | -0.14332 |
| winter | fpr_0.001 | 0.001 | 0.06939 | 0.0137 | 0.06242 | -0.00697 | -0.05569 |
| winter | fpr_0.005 | 0.005 | 0.19743 | 0.06839 | 0.17541 | -0.02202 | -0.12904 |
| winter | fpr_0.01 | 0.01 | 0.28507 | 0.12193 | 0.26537 | -0.0197 | -0.16315 |
| winter | fpr_0.02 | 0.02 | 0.39983 | 0.21886 | 0.37486 | -0.02497 | -0.18097 |
| winter | fpr_0.05 | 0.05 | 0.59178 | 0.43535 | 0.56122 | -0.03056 | -0.15644 |
| winter | fpr_0.1 | 0.1 | 0.73824 | 0.61887 | 0.72057 | -0.01767 | -0.11937 |

## Interpretation limits

Retrospective in-sample validation ranking, with checkpoints already selected by these validation labels. Cohort-specific cutoffs chosen on the same data are descriptive/optimistic, not calibrated deployment thresholds. Original frozen point25 screen remains failed. Common labels for all3 models exclude missing persistence baselines. Single paired seed; no test evaluation. Conditional station/3-day-block CIs fix full-cohort selected cutoffs; cutoffs are NOT reselected and FPRs need not stay matched in resamples. No confidence intervals for AUC/AP or oracle matched-budget maxima. No calibration/model fitting or new weight/checkpoint search.

Average precision uses non-interpolated recall increments. ROC AUC uses trapezoids through complete tied-score groups. Exact attainable deterministic cutoffs can leave some budget unused, especially persistence; achieved FPR is reported. Cohorts share identical labels across all3 models. Seasons use issue-month UTC; hourly observations are dependent, not independent episodes. Full exact TP/FP/score curves are saved; plotting is thinned only for rendering. There is no probability calibration and concentration scores are not exceedance probabilities.

[ROC curves](roc_curves.png) (FPR0–15% view), [precision–recall curves](precision_recall_curves.png). Circles mark native score25; PR dashed lines show cohort prevalence.


Execution:21.17s main run, peak RSS477,584KiB (~466MiB), plus a short figure-layout refinement. Five unit tests passed; all source/common-cohort/curve/count/budget and input-preservation checks passed. Both final plots inspected. No training, model inference, downloads or test evaluation.
