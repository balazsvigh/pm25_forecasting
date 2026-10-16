# How this Git history was created

Git was initialized2026-10-16 after the research described inAGENTS.md. There
was no prior repository history or recoverable exact source snapshots for each
past turn. The ordered commits group surviving files by their first documented
research milestone; all commit timestamps are actual commit-creation times.
No historical authorship, dates, test execution or source versions are invented.

Important limitations:

- Source/tests/run guides use the current surviving versions. In particular,
  the pre-existing train_pm25_tcn.py snapshot already contains later weather and
  weighted-loss changes. The sequence does not pretend those hunks were recovered
  as separate historical patches. Optional APIs can reference later milestones;
  earlier reconstructed commits are not certified historical runnable states.
- AGENTS.md is staged as cumulative prefixes of its actual numbered milestone
  sections. The final working copy remains complete throughout; the final commit
  contains the complete current memory plus the Git initialization record.
- Selected small outputs retain original bytes and paths. Large datasets,
  caches, model weights/predictions, per-example exports and credentials remain
  local/ignored. Source or artifact content was not rewritten to manufacture
  a past state. Existing results and frozen protocols remain intact.
- Old baseline tools and compact model/dataset metadata whose detailed creation
  order is unavailable are grouped into the foundation snapshot.
- No remote/push, training, inference or downloads were performed for Git setup.

## Ordered milestones

- AGENTS sections through15: chore: capture existing forecasting pipelines and model foundation
- AGENTS sections through16: feat(audit): audit expanded data and aligned persistence
- AGENTS sections through17: feat(weather): trace forecast missingness through local caches
- AGENTS sections through18: feat(weather): prepare controlled forecast-input comparison
- AGENTS sections through19: docs(weather): record completed GPU weather comparison
- AGENTS sections through20: feat(events): enrich pollution rises from existing local caches
- AGENTS sections through21: feat(events): replicate seasonal diagnostics with clustered uncertainty
- AGENTS sections through22: feat(evaluation): compare saved held-out forecasts with persistence
- AGENTS sections through23: feat(precursors): audit signals available before forecast issuance
- AGENTS sections through24: feat(objective): audit label coverage loss and checkpoint selection
- AGENTS sections through25: feat(experiment): prepare paired weighted-loss development runs
- AGENTS sections through26: docs(experiment): record GPU results and failed acceptance gates
- AGENTS sections through27: feat(diagnostics): examine rescued highs and added false alarms
- AGENTS sections through28: feat(diagnostics): compare discrimination at matched false-alarm budgets
- AGENTS sections through29: docs: document reconstructed Git history and artifact boundaries

The first15 commits are the milestone capture described above. Subsequent
commits record ordinary current development. The user has requested that
completed logical changes continue to be committed after relevant checks;
pushing or publishing remains separate.
