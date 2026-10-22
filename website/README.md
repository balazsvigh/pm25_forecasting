# PM2.5 Atlas — local historical website

Run from the repository root (Python standard library only):

```bash
python3 website/build.py --serve
```

Open **http://127.0.0.1:8765/** in your browser. Stop with Ctrl+C. No Node,
package installation, GPU, model inference, API key, downloads or map provider
is needed. Opening `index.html` directly as a file does not work because the
browser fetches local JSON and JavaScript modules over HTTP.

The builder validates catalog identities and SHA256 hashes, then copies only
the five frontend assets and referenced JSON files into ignored `website/dist/`.
The server exposes that public directory, not the research repository. Managed
builds can be rebuilt; other existing output directories are refused. Use
`--data-dir`, `--output`, `--host` or `--port` as needed; see `--help`.
The default binds to loopback only. Nothing is published or pushed.

## Explore

- Select a geographic station marker or use country/station selectors.
- Choose an available issue date. Station/date selections persist in the URL
  so the current example can be bookmarked or shared on a future hosted copy.
- Zoom the station coordinate map or use Fit stations to restore the view.
  Mercator-projected locations and latitude/longitude grid work offline.
  Country labels identify stations, not administrative boundaries. There are
  no area pollution estimates, map tiles, third-party scripts or tracking.
  A geographic basemap can be added later with a reviewed local asset/license.
- Inspect chart hours by pointer or keyboard-operated slider. The data table
  provides all 24 values, and the JSON download preserves the source export.
- Forecasts are green; later observed measurements are dashed purple. Missing
  observations create gaps; observed zero is retained. Negative forecasts are
  shown and flagged. Probability is unavailable, not zero.

All issue/target dates and hours are UTC regardless of browser timezone. The
observed mean uses only available measurements and displays its denominator;
the forecast mean uses all 24 forecasts. They may cover different hours when
observations are missing. No health categories or model skill claims are inferred
from individual examples. No future observations enter the forecast.

## Checks

```bash
python3 -m unittest discover -s tests -p 'test_website.py' -v
python3 website/build.py
```

The browser checks are in `browser-checks.html` (development source only, not
copied to the public build). When browser automation is available, serve the
`website/` source directory temporarily and open that page. It tests JavaScript
gap/zero/negative preservation, UTC horizon validation, map projection and
actual station/date interactions across all 24 forecasts using a test iframe
pointed at `dist/`. Production uses no test runner or dependencies.

To run those checks interactively after building:

```bash
python3 -m http.server 8766 --bind 127.0.0.1 --directory website
```

Open `http://127.0.0.1:8766/browser-checks.html` and wait for **ALL CHECKS PASSED**.
Stop this development server afterward. Use `build.py --serve` for normal browsing.

Scientific scope and the immutable fixture contract:
[web data](../web_data/README.md), [calibration protocol](../PROBABILITY_CALIBRATION.md).
The checkpoint was selected on these validation periods. Real-time weather and
observation delivery remain unresolved. This is a historical research demo,
not an independently evaluated operational service.
