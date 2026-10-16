# Retrospective event-enrichment pilot

PL, 2026-01: 1541 source station-days, 1077 rises, 443 matched rises, 50 stations.

```text
rise_bin  events  median_rise  median_pm10_change  pm10_peak_available  median_no2_change  no2_peak_available  median_rh_change  median_tcn_static_peak_underprediction  median_neighbors50km_rise_fraction
     3-5      43     3.800000                4.60                   40                1.7                  30              -2.0                                1.426606                            0.583333
    5-10     162     7.599999                8.10                  147                2.0                 124              -2.0                                4.946646                            0.583333
   10-15     173    12.200001               13.00                  162                3.2                 122               0.0                                9.297794                            1.000000
   15-25     213    19.400000               20.85                  189                4.4                 165               0.0                               17.127172                            1.000000
   25-40     191    32.999999               35.50                  178                7.8                 149               0.0                               28.025938                            1.000000
     40+     295    62.499992               63.60                  256                8.8                 222               2.0                               52.822699                            1.000000
```

Matched equal-horizon changes (event minus control):

```text
             feature  valid_pairs  median_paired_difference  mean_paired_difference
                pm10          388                     28.25               38.328866
                 no2          293                      7.80               10.010922
                  o3          189                    -14.20              -16.173545
relative_humidity_2m          443                      3.00                3.918736
      temperature_2m          443                      0.40                0.199097
```

All cause attributions remain **unknown**. Pollutant co-rises and weather/spatial signatures describe associations, not source attribution. Actual weather is ERA5 retrospective reanalysis, not station-measured meteorology. Forecast trajectories remain separately named. Exact issue/onset/peak/end observations and original three-hour median baselines are distinct. No future measurements enter training.

Cleaned AQ has inherited QC provenance; raw Validity/units/instrument flags are not retained, so their correctness cannot be re-certified here. QC-removal counts come from the saved flag CSV, not the entire raw-QC history. Wind values remain in explicitly unknown cache units, and no physical low-wind classification is made. Neighbor evidence uses same-country stations only and may miss border stations. Missing neighbor/pollutant data stay missing.

Controls are retrospectively selected non-rises matched with replacement on station/month/baseline/issue ERA5 temperature and RH; incomplete covariates or no matching controls exclude pairs. These are descriptive pilot associations, not causal estimates; no uncertainty intervals or population generalization are claimed. End fields denote 24h target end; event_end fields denote the last observed hour in the threshold run containing the peak, with right-censor flags. Duration is the longest observed run above the existing onset threshold; missing hours break runs. Plots select events near each bin median rather than only extremes. This pilot covers only station-days present in the source events file.

## Verified execution notes

Runtime: 33.70 seconds. Peak RSS: 411,744 KiB (~402 MiB).
Four unit tests passed; output checks verified all 49-hour trajectories,
source baseline/peak agreement, 443 control matches and six plots. One plot
was visually inspected. Existing results were preserved; no training/downloads.

The country dataset contains 1,547 January station-days; six are absent from
the source event table and are listed in `days_absent_from_source_events.csv`.
The pilot covers the 1,541 source-usable station-days, not all country days.
Among 1,077 rises, PM10 is missing at the PM2.5 peak in 105 cases, NO2 in 265,
and O3 in 591. Only 691 rises have at least one usable neighbor within 50 km;
neighbor summary fractions are conditional on usable neighbors, not all rises.

The observed larger-rise PM10/NO2 associations and small median RH changes
support investigating spatially coherent particulate and combustion-related
signatures. They do not identify an emissions source, establish combustion
as the cause, or rule out humidity effects. The matched O3 decrease is also
an association, not source attribution. Seasonal/country replication and
more complete controls are needed before generalizing this winter pilot.
