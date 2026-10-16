# Prepared calibration and historical website data

             partition  station_days  valid_target_hours  high25_hours  positive_stations  positive_3day_blocks
           calibration         53556             1270285        179151                297                    61
      policy_selection         27129              640820          5097                215                    31
development_evaluation         23084              543581         54830                283                    27

Prepared only: no probability fit, training or test evaluation. Three blocks separate calibrator fitting, policy choice and development reporting, but all influenced original TCN checkpoint selection. October–December evaluation cannot establish summer calibration.

Demo: 24 forecasts at 8 stations,24 targets each. Probabilities null/not_fitted; observations hindsight only. Public manifest has no local filesystem paths.
