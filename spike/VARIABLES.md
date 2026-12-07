# Ingredient availability (Phase 0 finding)

Checked 7 December 2026 with both `ncep_hrrr_conus` and `gfs_seamless`, 48-hour request,
point 36.19, -86.52. Evidence: `spike/out/summary.json` and `spike/out/open_meteo/*.json`.

All 25 requested variables returned values with real units from both models. HRRR's
values were null only after its forecast horizon (6 of 48 hours on that run).

## Available

| Ingredient | Variable | Unit | Hazard |
| --- | --- | --- | --- |
| Instability | `cape` | J/kg | Storms, hail |
| Cap strength | `convective_inhibition` | J/kg | Storms (what stops them forming) |
| Lifted index | `lifted_index` | none | Storms |
| Freezing level | `freezing_level_height` | m | Hail |
| Surface wind | `wind_speed_10m`, `wind_direction_10m` | km/h, deg | Wind, shear |
| Gusts | `wind_gusts_10m` | km/h | Wind |
| Low-level jet | `wind_speed_850hPa`, `wind_direction_850hPa` | km/h, deg | Tornado, wind |
| Mid-level wind | `wind_speed_500hPa`, `wind_direction_500hPa` | km/h, deg | Shear |
| Mid-level temperatures | `temperature_700hPa`, `temperature_500hPa` | degC | Lapse rate |
| Heights | `geopotential_height_700hPa`, `geopotential_height_500hPa` | m | Lapse rate |
| Moisture | `dew_point_2m`, `relative_humidity_2m` | degC, % | Storms, fire |
| Precipitable water | `total_column_integrated_water_vapour` | kg/m2 (= mm) | Flash flooding |
| Rain | `precipitation` | mm | Flash flooding |
| Temperature | `temperature_2m`, `apparent_temperature` | degC | Heat, cold |
| Snow and ice | `snowfall`, `categorical_freezing_rain` | cm, flag | Winter |
| Other | `boundary_layer_height`, `visibility` | m | Context |

Units can be switched per request (`wind_speed_unit`, `temperature_unit`,
`precipitation_unit`). Store SI internally; convert only for display.

## Derived (honest, label as derived)

| Ingredient | How | Label |
| --- | --- | --- |
| Deep-layer shear | Vector difference between 10 m and 500 hPa wind | "approx. surface to 500 hPa (~5.5 km) shear" |
| Mid-level lapse rate | (T700 - T500) / (Z500 - Z700) x 1000 | "700-500 hPa lapse rate, degC/km" |

## Not available: leave out, don't estimate

| Ingredient | Evidence |
| --- | --- |
| Storm-relative helicity | `storm_relative_helicity` rejected: "Invalid value" (saved in `spike/out/open_meteo/missing_storm_relative_helicity.json`) |
| Updraft velocity / helicity | `updraft_velocity` rejected the same way |
| Downdraught CAPE | Not offered |

## The 6 December replay, in one paragraph

HRRR for Mount Juliet shows CIN falling from 261 J/kg at 08:00 to 0 by noon while CAPE
rose to a modest 420 J/kg at 13:00. SPC had the point in an Enhanced risk overnight and at
13Z (30% wind, 5% tornado), then downgraded it to Slight at 16:30Z. WPC had a Slight
excessive-rainfall risk. What actually happened at the point: a Flood Watch and three
Flash Flood Warnings, no tornado or severe thunderstorm warning. The fixture is in
`tests/fixtures/2026-12-06/`; `tests/test_fixture.py` checks all of this offline.
