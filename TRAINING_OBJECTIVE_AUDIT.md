# Expanded-data training objective audit

Canonical completed report:
`results/training_objective_audit_20261009_v2/report.md`.

```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_audit_pm25_training_objective.py'
/usr/bin/time -v python audit_pm25_training_objective.py \
  --out-dir results/training_objective_audit_new
```

Requires the original expanded dataset and completed none/static summary,
split, training-history and test-prediction files. Streams NPZ members into
temporary mmap files, processes labels in4096-row chunks, and reads saved test
predictions. No model execution, checkpoint loading, training or downloads.
Existing output directories are rejected; source files are read only.

Outputs: split/country/issue-month label coverage at15/25/35/50, disjoint
concentration bands and nominal equal-weight loss shares, per-batch expected
label counts, exact best-checkpoint test Huber/absolute-error/output-gradient
mass by band, monthly/country threshold confusion counts, selection-history
reconstruction, provenance, report and figure. Mask0/1 and source station/time/
target alignment are checked. Issue-month groups may contain next-month targets.
Hourly label counts are not independent event counts.

Training has760,382 labels≥25 (10.65%) vs validation67,450 (3.81%); ≥50 shares
are1.77% vs0.40%. Validation April8–December18,2025 lacks January–March. Both
runs used unweighted masked Huber δ1 and global-validation-MAE checkpoint/LR
selection. Huber caps the output derivative above1µg/m³ error, but still
penalizes large errors. Static≥50 saved-test labels represent2.08% of hours,
15.91% of Huber loss and2.39% of summed output-gradient magnitudes. Those are
retrospective test quantities, not training gradients or parameter influence.

Recorded history exactly reproduces none best31/stop46 and static best21/stop36.
The alternative minimum-RMSE epochs35/23 cannot be evaluated for elevated-hour
recall from available files. No per-epoch tail metrics or full validation
predictions were saved. The code has no severity/onset weighting or auxiliary
objective; sample shuffle is uniform. Logged train_loss averages batch means,
whereas validation MAE uses all finite valid labels. Within-batch weights are
equal, but epoch weights vary with shuffled valid-label denominators.

Full-test static≥25 recall57.72%; full-Europe July2026 recall11.46% (155/1,353).
These denominators differ from the earlier selected PL/DE/CZ enrichment study.
The findings support testing a loss/selection hypothesis, not asserting that
absence of training peaks or early stopping caused misses. A future comparison
should retain an unchanged baseline, use winter/summer development validation,
record tail errors and false alarms each epoch, freeze choices before confirmation,
and never tune on the inspected test. Such an experiment was not launched.

Four tests passed and output consistency/preservation checks passed. Canonical
run8.00s, peak RSS330,284KiB (~323MiB); summary figure visually inspected.
