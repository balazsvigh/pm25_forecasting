# PM2.5 Atlas — satellite map, live station pilot and historical forecasts

For the full local live website (Node 22+ and the two pinned dependencies):

```bash
cd website/hosted
npm ci
cd ../..
bash website/run_live.sh
```

If the dependencies are already installed, run only the last command. The launcher
also recognizes the checksum-verified temporary Node runtime used in this session;
set `PM25_NODE_BIN` if your Node executable is elsewhere. `--help` and `--port` are
supported. The live backend uses public EEA data without an API key.

For the historical view without a backend (Python standard library only):

```bash
python3 website/build.py --serve
```

Open **http://127.0.0.1:8765/** in your browser. Stop with Ctrl+C. The static
Python server opens historical mode; the Node backend opens the latest readings.
No GPU, model inference or training is needed. Satellite tiles require internet;
Offline coordinates remains available when the tile provider cannot be reached. Opening `index.html` directly as a file does not work because the
browser fetches local JSON and JavaScript modules over HTTP.

The builder validates catalog identities and SHA256 hashes, then copies only
the frontend assets, configuration and referenced JSON files into ignored `website/dist/`.
The server exposes that public directory, not the research repository. Managed
builds can be rebuilt; other existing output directories are refused. Use
`--data-dir`, `--output`, `--host` or `--port` as needed; see `--help`.
Both local servers bind to loopback only. The hosted version is separate from
these local servers. See [LIVE_DATA.md](LIVE_DATA.md) for source/QC rules and input
readiness, and `hosted/.openai/hosting.json` for the retained Sites project ID.

## Explore

- Select a geographic station marker or use country/station selectors.
- Choose an available issue date. Station/date selections persist in the URL
  so the current example can be bookmarked or shared on a future hosted copy.
- Zoom the station coordinate map or use Fit stations to restore the view.
  Markers show city names, with a readable site name in the detail strip.
  Labels were reviewed against cached EEA municipality metadata; station IDs
  remain internal data/selection keys. Coloured circles show the latest reported
  hourly PM2.5 band, with a legend including grey for missing, stale or failed
  data. Selection never changes the quality colour. These are PM2.5 component
  bands, not the full multi-pollutant index. Tooltips include values and times.
  Drag to pan; scroll, pinch or double-click to zoom. Use plus/minus buttons or
  the plus/minus keys on the focused map; arrow keys pan. Zoom to station opens
  local satellite detail centred on the selected monitoring site.
  Satellite mode loads EOX
  2016 Sentinel-2 imagery, with its CC BY 4.0 attribution displayed. It is a
  geographic background, not live satellite imagery. Offline coordinates uses
  only the grid. Markers are station locations; no area pollution is inferred.
- Latest measurements shows provisional EEA PM2.5, its completed measurement
  interval, age, source-check time, a 48-hour chart and missing/stale/error states.
  It refreshes every 15 minutes while open, with a 10-minute backend cache.
  Three of the eight demo stations had no current API feed at the initial audit;
  they stay explicitly unavailable. The site never substitutes gridded forecasts.
- Historical forecasts keeps the 24 saved forecasts separate from current data.
  The live backend can issue experimental current-hour TCN forecasts; probabilities remain unavailable.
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


## Live checks and hosting

After the build, run the backend unit checks and projection check:

```bash
node website/hosted/tests/live.test.js
node website/hosted/tests/satellite.test.js
```

For the real live browser integration harness, run
`node website/hosted/scripts/serve.mjs --checks` and open
`http://127.0.0.1:8765/__checks__/live-browser-checks.html`. The harness is only
served with that explicit development flag and is not in the hosted Worker.

For map interaction checks, serve `website/` on port 8766 as above and open
`http://127.0.0.1:8766/map-browser-checks.html`. These checks cover station labels,
cursor-anchored wheel zoom, keyboard/double-click zoom, local station centering,
dragging, two-pointer pinch, selection and responsive layouts.

`website/hosted/scripts/build.mjs` embeds only the public static build and the
bounded EEA reader into a self-contained Worker ESM. The Sites deployment source
is an isolated repository containing that bundle plus the hosting manifest and
build/validation scripts. Research checkpoints, tensors, caches, environments,
credentials and the research Git history are never pushed to the Site repository.
The main research repository remains local. See [VERIFICATION.md](VERIFICATION.md).

The hosted service now includes the298 trained-station catalogue and a separate
**Experimental forecast** tab, with frozen CPU inference, current input checks,
and durable forecast/input snapshots. The static-only server keeps the original
8-station historical demo. See [operational/README.md](../operational/README.md)
for the live source/timing limitations, daily cloud client and verification.

Map defaults to OpenStreetMap streets/borders/city labels. Nearby stations group
at wider zooms; the main number is rounded PM2.5 inµg/m³, and the small badge is
recent/total station support. Click a group to zoom and inspect its exact mean,
range, timestamp span and individual stations. Satellite/offline layers remain
available. Station shading is an optional visual halo, not a continuous pollution
estimate. Missing/stale/error reports are excluded from group means, never zero.

The hosted dashboard now supports independent measurement refresh, synchronized
forecast+1..24h playback, city search, local saved places and shareable map views.
Owner-only Administration tools show collection heartbeats, schedule state and
accuracy comparisons with persistence on identical observed hours. Public
visitors see the map, readings and forecasts without these diagnostics. Completed windows are the default; partial scores require explicit opt-in.
Forecast protocols remain separate. See [FUNCTIONAL_ROADMAP.md](../FUNCTIONAL_ROADMAP.md)
for the remaining operational and scientific work.

Development-only functional checks: run the hosted preview with `--checks`, then
open `/__checks__/functional-browser-checks.html`. The harness is excluded from
the production bundle. Browser test metrics are never written to production.

## Public W2 demonstration —2026-12-04

https://pm25-atlas-live.vigh2003.chatgpt.site/ is public for reading. Fresh
forecast generation, weather upload, job/evaluation/schedule writes require
the Sites-authenticated owner or X-PM25-Update-Key. Production owner identity
and updater key are native runtime secrets, never public assets. Local preview
authorizes writes only with explicit loopback configuration. Both cloud tasks
remain paused. The hand-in live mode is self-contained and keeps temporary
records only until the local process stops.
