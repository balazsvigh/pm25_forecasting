# Website verification — 2026-10-22

## Satellite/live extension

- Deployed privately through Sites; successful deployment recorded in
  `hosted/deployment.json`. Research Git history, weights, tensors and caches
  were excluded from the separate, sanitized Site source repository.
- Real EEA audit: five recent pilot feeds and three unavailable feeds; compact
  provenance in `live_pilot_audit_20261022.json`. At audit time, the five latest
  valid measurement intervals ended at 12:00 UTC on 22 October 2026.
- Six backend unit tests pass: mask/zero/negative/future/identity/unit handling,
  duplicate conflict rejection, measurement-age freshness, URL allowlisting,
  byte limits and explicit unavailable/error handling with caching. One additional
  test checks satellite tile/station projection consistency and tile bounds.
- **12 live browser check groups passed** using the real local Worker backend:
  real satellite image loading, dated attribution, offline-map fallback, all
  eight station API/UI comparisons, missing/stale/error/retry behavior, historical
  separation, probability-unavailable labeling and 390/800/1300-pixel layouts.
- The original **33 historical browser check groups passed** after the new map
  and live tab were added. All 24 archived forecasts still agree with their
  source JSON. Three Python packaging tests passed for the expanded public build.
- Desktop satellite/live screenshot visually inspected. Hosted Worker artifact
  imports successfully and exports `default.fetch`; source push and archive
  identity were verified by the Sites source helper.
- Production access is owner-private. An unauthenticated production API probe
  correctly returned HTTP 401, so the live EEA response was verified through
  the identical local Worker, not an authenticated production browser session.
- Small current EEA requests, one current-weather probe and build dependencies
  were fetched for this authorized live extension. No training, inference,
  probability fitting, bulk historical downloads or new model evaluation.

## Original historical implementation

- Python packaging tests: **3 passed**. Public build includes only the five
  frontend assets, its ownership marker and 26 original JSON files. Every JSON
  byte matches its source; corrupt hashes, path escapes, unmanaged output and
  output symlinks are rejected. Managed rebuild verified.
- Installed Microsoft Edge headless, using an isolated ignored profile:
  **33 browser check groups passed** via `browser-checks.html`.
  All 24 forecasts checked against original JSON for chart points, hourly table,
  means/denominators, UTC dates and download links. Missing measurements remain
  gaps, not zero; path helpers retain zero and negative values. Invalid horizon,
  masks, forecasts and fabricated probabilities rejected.
- Country filtering, keyboard map selection, projection direction/fit, zoom/reset,
  hourly slider, bookmark reload, rapid station changes and simulated request
  failure/retry passed. Failed loads clear the previous station's values.
- No horizontal page overflow at **390, 800 or 1300 CSS pixels**. Desktop and
  exact-width mobile iframe screenshots visually inspected. A separate mobile
  iframe avoids Windows Edge's minimum desktop window width.
- Public HTTP page/data delivery checked locally. Python compilation and
  `git diff --check` passed.

No model training, inference, calibration, new scientific evaluation, dependency
installation, data downloads or publication was performed. Original exported
data and scientific results were preserved. This verifies the historical
interface, not live availability or model performance.

See [README.md](README.md) for reproducible local commands. Browser checks are
development-only and excluded from the public build.
