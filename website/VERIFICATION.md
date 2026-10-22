# Local website verification — 2026-10-22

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
