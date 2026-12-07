# Which Open-Meteo model answers (Phase 0 finding)

Checked 7 December 2026 for the Mount Juliet, TN replay point (36.19, -86.52).
Raw responses: `spike/out/open_meteo/` (regenerate with `spike/fetch.py`).

## Result

| Request | What came back | Use it for |
| --- | --- | --- |
| `models=ncep_hrrr_conus` | Real HRRR. Grid point 36.18936, -86.52494. Values for about 42 hours, then `null` for the rest (18 of 60 hours null on a 60-hour request) | Hours 0 to about 42. Label "HRRR" |
| `models=gfs_seamless` | Same values as HRRR for the early hours, then fills the later hours with no nulls | Hours after HRRR ends. Label "GFS" for those hours |
| `models=gfs_global` | Different values, coarser grid point (36.14, -86.48) | Not used |
| `models=ncep_nbm_conus` | CAPE only; lifted index and pressure-level fields come back with unit `undefined` | Not used for ingredients |

## Decision for v1

Make two requests per refresh: `ncep_hrrr_conus` and `gfs_seamless`. For each hour, use the
HRRR value when it is not null and label it "HRRR <run time>"; otherwise use the
`gfs_seamless` value and label it "GFS". Never label a seamless value as HRRR without
checking, because the blend point is not stated in the response.

## Corrections to the plan doc

- The Open-Meteo docs page says pressure-level wind isn't listed for HRRR. In practice
  `ncep_hrrr_conus` returned `wind_speed_500hPa`, `temperature_500hPa` and
  `geopotential_height_500hPa`. Keep a test that fails loudly if this stops being true.
- The docs say HRRR will be replaced by RRFS. Keep the model name in config.

## Limits

- The free tier limits requests per address. The shared cloud address hit "Daily API
  request limit exceeded" during research; the local desktop test succeeded. Cache everything; poll
  at most hourly unless an NWS alert is active for the point.
