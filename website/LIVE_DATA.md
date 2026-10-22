# Live station pilot and input readiness — 2026-10-22

## Live map colours and city labels

All eight markers now load current observations, not just the selected station.
The map and selected panel share one request coordinator with up to three
concurrent map requests, in-flight request deduplication and foreground refresh
every 15 minutes. Refresh all stations is also available. Circle colours use
each station's latest completed hourly measurement, so timestamps can differ;
tooltips show the measurement time. In historical mode, the map remains clearly
labelled as latest reported measurements rather than recolouring by historical
targets or model forecasts.

The [EEA hourly PM2.5 component bands](https://airindex.eea.europa.eu/AQI/?webgl=0)
are applied with explicit continuous upper-inclusive boundaries to avoid gaps
for decimal measurements: good ≤5, fair >5–15, moderate >15–50, poor >50–90,
very poor >90–140, extremely poor >140 µg/m³. The UI uses a custom green-to-purple
palette and an explicit legend. This is **PM2.5 only**, not the complete EEA index,
which considers multiple pollutants. Missing, failed, future-dated, invalid and
more-than-six-hour-old readings are grey; zero is a valid measurement. Colours
age out every minute and are recomputed when readings refresh. Selected circles
keep their measured category colour; the surrounding ring indicates selection.

`places.json` stores reviewed city/site labels separately from the unchanged
historical export. Cached `cache/eea/metadata.csv` has municipality values for
all eight: Illmitz, Praha, Cottbus, Rijeka, Katowice, BUCURESTI, Celje and Ruzomberok.
Display labels normalize Praha to Prague, BUCURESTI to Bucharest and Ruzomberok
to Ružomberok. Station IDs remain internal keys, not primary user-facing labels.

An authenticated production request verified a real Cottbus reading ending
2026-10-22T14:00Z, PM2.5 4.371349 µg/m³. This dated probe is evidence that the
hosted reader works, not a fixed fixture replayed to visitors. Existing Site
privacy is retained; the website still needs account access. Live model forecasts
remain a separate input-readiness task.

The live view reads **EEA UTD/E2a station measurements**, not CAMS estimates or
TCN forecasts. The historical tab still uses the original immutable export.
Satellite imagery is a geographic **2016 mosaic**, not a live satellite feed or
pollution map. Attribution and its year stay visible beneath the map.

## Verified eight-station pilot

The compact source audit is [live_pilot_audit_20261022.json](live_pilot_audit_20261022.json).
The five available stations had latest completed intervals ending at
**2026-10-22 12:00 UTC** when checked. This is a dated availability check;
the website fetches current files again, rather than replaying this snapshot.

| Station | Country | Valid hours in last 48 | Audit outcome |
| --- | --- | ---: | --- |
| AT0ILL1 | AT | 0 | No hourly PM2.5 file returned |
| CZ0ALEG | CZ | 0 | No hourly PM2.5 file returned |
| DEBB044 | DE | 47 | Recent report |
| HR0005A | HR | 0 | No hourly PM2.5 file returned |
| PL0008A | PL | 48 | Recent report |
| RO0065A | RO | 48 | Recent report |
| SI0001A | SI | 48 | Recent report |
| SK0008A | SK | 45 | Recent report |

No nearby station, gridded estimate or old forecast substitutes for a missing
station. Availability may change. The absence of a file in this API query does
not prove that no national observation exists elsewhere.

## Runtime behavior and limits

The hosted Worker accepts only the eight configured station IDs. It queries
the official EEA `/ParquetFile/urls` API for the last seven days, then reads
only that station's allowlisted HTTPS UTD Parquet files. There are no user-supplied
upstream URLs, secrets, logins or paid APIs in the data reader.

The backend reads files sequentially, caps each at 8 MiB, restricts columns,
rejects more than 50,000 rows or four source files, applies request timeouts,
and coalesces concurrent requests for the same station. The parser is pinned
`hyparquet` 1.31.5; `esbuild` 0.28.2 is a build-only dependency. License notices
are included in the Worker bundle and [hosted/THIRD_PARTY_NOTICES.txt](hosted/THIRD_PARTY_NOTICES.txt).

Only pollutant 6001/PM2.5, the requested station, recognized µg/m³ units,
hourly aggregation, `Validity == 1`, finite non-negative values and completed
one-hour intervals are shown. Conflicting duplicate intervals become missing;
identical duplicates count once. The 48-hour plot preserves absent hours as
null/gaps and observed zero as zero. No arbitrary upper concentration cutoff.
This live display does **not** yet apply the training pipeline's PM10-based
cross-pollutant QC; PM10/NO2/O3 availability has not been audited here.

Recent means the measurement interval ended at most six hours ago. This is
an explicit display freshness rule, not a health standard or evidence that
all inputs were available at 08:00 UTC. Source fetch time is displayed separately.
Successful responses are reused for at most ten minutes per Worker instance;
the open live view checks every fifteen minutes and on return to the tab.
Errors are explicit; if a backend instance retains an older successful reading,
its original fetch time is retained and the refresh failure is shown.

No separate scheduled task is needed to display current observations: EEA
updates its source, and the hosted backend retrieves it when requested. This
does not archive observations while the page is closed. A persistent collection
job is a separate future step for measuring delivery delays and evaluating
future forecasts. The hosted website does not depend on the user's laptop.

## Our live TCN forecast remains disconnected

The existing TCN was developed with preceding ERA5 weather. Open-Meteo documents
about a five-day ERA5 delay, so current 48-hour histories cannot reproduce that
input stream at an 08:00 UTC issue. [Historical weather documentation](https://open-meteo.com/en/docs/historical-weather-api).

A small real request at DEBB044 verified that the current Open-Meteo Forecast
API returns 96 hourly values covering two past days plus two forecast days for
temperature, humidity, pressure, precipitation and wind. These are **modelled
weather values**, not newly available ERA5 observations. No such replacement was
fed to the TCN, and no equivalence or forecast skill was established.

Before issuing our model's daily 09:00–next-day 08:00 forecast:

1. Record delivery times and missingness for all required observed pollutants
   and weather inputs at the real 08:00 issue, including the history endpoint.
2. Define a live-available weather history/forecast source and run construction,
   wind-component conversion, QC, masks and stored scaler/context compatibility.
3. Evaluate the changed input source with a separate development protocol;
   preserve the old experiment and account for this distribution change.
4. Add versioned inference, input-freshness gating, durable issue snapshots and
   prospective monitoring before claiming operational performance.

No training, inference, probability calibration, test-set evaluation or bulk
historical download was performed for this pilot. Small live EEA files, one
current weather probe, map tiles and build dependencies were fetched as required
for the user-authorized live website.

## Sources

- [Official EEA data service](https://www.eea.europa.eu/en/datahub/datahubitem-view/778ef9f5-6293-4846-badd-56a29c70880d)
- [EEA download API schema](https://eeadmz1-downloads-api-appservice.azurewebsites.net/swagger/v1/swagger.json)
- [EOX capabilities](https://tiles.maps.eox.at/wmts/1.0.0/WMTSCapabilities.xml) and [usage documentation](https://cloudless.eox.at/documentation/usage)
- [Open-Meteo forecast documentation](https://open-meteo.com/en/docs)

## 298-station experimental forecasting service (2026-10-22)

The live catalogue now covers all298 trained stations, separately from the
unchanged historical8-station fixture. Country discovery found current PM2.5
files for228:DE100,PL50,RO30,SI18,SK30; none returned for configuredAT30,CZ30,HR10.
These are file-discovery counts, not certified recent readings or issued forecasts.

A frozen CPU TCN runtime runs on the hosted Worker, with real EEA pollutant and
Open-Meteo live-weather inputs. The Experimental forecast tab reads durable
results or generates/retrieves a current-hour run. Readiness gates can withhold
it. Inputs and outputs are archived atomically in R2. Live weather and rolling
issue hours differ from training; prospective performance is not yet established.
Actual generation times remain explicit. See [operational contract](../operational/README.md)
for reproducible export/parity checks, timing,QC,APIs,cloud runner and evaluation.
