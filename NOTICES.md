# Notices

The MIT licence covers this plugin's source. It does not cover the data it shows, or the
names of the agencies and services that provide it.

- **Alerts and outlooks** come from the US National Weather Service, Storm Prediction Center
  and Weather Prediction Center. US Government works, shown as published.
- **Model values** come from [Open-Meteo](https://open-meteo.com/), which serves NOAA HRRR and
  GFS data. Weather data by Open-Meteo.com, licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **The test fixture** in `tests/fixtures/2026-12-06/` holds saved responses from the NWS,
  SPC and Open-Meteo archives. Its WPC outlook history comes from the
  [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/), an unofficial archive used
  only for testing.
- **Offline location index** (`worker/us-locations.tsv.gz`) uses the US Census Bureau's
  [2025 Places and ZIP Code Tabulation Area Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2025.html),
  US government data. The index keeps geographic IDs, place names, state abbreviations
  and internal points rounded to four decimals. It omits common Census name suffixes.
  To regenerate it with fresh archives, run `bin/build-location-index places.zip zcta.zip`
  in a checkout without an existing index.

Uses the installed Omarchy and Quickshell APIs. The plugin structure follows Omarchy's
first-party widgets and the author's Nearest Aircraft plugin. No Omarchy runtime source is
redistributed. Icons are Nerd Font glyphs drawn by the installed system font.
