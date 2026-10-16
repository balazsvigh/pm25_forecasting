# Forecast-weather missingness trace

Checked 298 cleaned station caches, 1428 station/year dataset rows and 32 acquisition chunk caches.

Cleaned forecast trajectories match sampled NPZ values and masks exactly. The missing historical covariates are already missing in the earliest saved parsed acquisition frames, before station-cache merging and sample construction.

Acquisition-to-cleaned value mismatches: 0 (see acquisition_chunk_checks.csv).

The v4/v5/v6 parsers pass synthetic checks for populated values, null preservation, UTC timestamps and missing-column rejection. These checks do not certify the historical code version that produced each cache.

Earliest finite non-temperature features by country/station range:

```text
country                 feature                       min                       max
     AT        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     AT         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     AT relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     AT           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     AT           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     CZ        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     CZ         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     CZ relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     CZ           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     CZ           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     DE        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     DE         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     DE relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     DE           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     DE           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     HR        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     HR         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     HR relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     HR           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     HR           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     PL        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     PL         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     PL relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     PL           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     PL           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     RO        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     RO         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     RO relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     RO           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     RO           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SI        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SI         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SI relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SI           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SI           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SK        precipitation_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SK         pressure_msl_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SK relative_humidity_2m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SK           wind_u_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
     SK           wind_v_10m_fc 2024-01-19 12:00:00+00:00 2024-01-19 12:00:00+00:00
```

## Conclusion and limitations

The discontinuity predates processed sample assembly. No repair by renaming processed columns is supported by this evidence. Existing all-null values are preserved by the parser, and missing column names would raise an error. The local caches do not retain raw API responses or acquisition code revisions, so an upstream archive limitation remains a hypothesis rather than a proven cause. Do not replace missing forecasts with future ERA5 or observed weather.

## Next experiment

Use a separate dataset restricted to the common full-weather availability period after validating operational weather run availability; keep the current benchmark intact. Also compare forecast-temperature-only versus full-weather inputs on the same dates/splits to distinguish historical sample volume from weather-feature availability. Fit transformations only on each experiment’s training data. Future acquisition should retain request parameters, raw response checksums/schema/coverage and the producing code revision.

## Verified execution notes

All five non-temperature forecast features first become finite at exactly
**2024-01-19 12:00 UTC** in all 298 station caches. The on-disk v4/v5/v6
forecast naming, parsing and wind-conversion functions have identical AST
hashes. A synchronized archive boundary is plausible but cannot be proven
without original raw responses or an independent source check.

Runtime 62.99 seconds; peak RSS 381,948 KiB (~373 MiB).
Synthetic parser checks pass for all three versions.
