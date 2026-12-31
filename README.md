# Omarchy Weather Sentry

An Omarchy bar plugin for the United States. It shows official National Weather Service
alerts for up to three saved places, first and word for word. Below them it shows the Storm
Prediction Center and Weather Prediction Center outlooks and the model ingredients behind
them, explained in plain English.

> **Not a replacement for NOAA Weather Radio, Wireless Emergency Alerts or local officials.**
> Weather Sentry explains official alerts. It never issues, softens or replaces them, and it
> can fail: if your network, a data source or the plugin stops, you may not be warned.

## During an NWS outage in v0.8.2

Open the panel to see when the last alert check succeeded and when Weather Sentry can retry.
If the primary data goes stale, the panel can also show recent NWS tornado and severe
thunderstorm bulletins for your saved place. These can lag behind cancellations.
The archive cannot confirm which alerts are active or send desktop notifications.

The screenshots below use simulated data. See [how the backup works](#privacy-and-network-access).

![Simulated NWS outage and automatic retry](screenshots/v0.8.2/alerts-service-unavailable.png)

![Simulated outage with an archived tornado watch](screenshots/v0.8.2/recent-bulletins.png)

## Visual alerts in v0.8.1

Tornado and Severe Thunderstorm desktop notifications now show the bloodhound.
Yellow means a watch, red means a warning. Look for a funnel for tornadoes and
lightning for severe thunderstorms. The official event name stays in the text.

![Four labelled test notifications rendered by Omarchy](screenshots/v0.8.1/visual-alerts.png)

[Glance replay](screenshots/v0.8.1/glance-storm.png) · [Auto Geek replay](screenshots/v0.8.1/auto-geek-slight.png) · [City and ZIP setup](screenshots/v0.8.1/panel-location-zip.png)

[Live radar](#radar) opens paused on the latest scan. Press Play to see how the returns have moved.

![Expanded radar over Denver, 22 December 2026. NOAA MRMS returns over USDA and USGS imagery.](screenshots/v0.8.0/radar-denver-wide.png)

[Geek view](screenshots/v0.7.0/panel-mount-juliet.png) · [Winter](screenshots/v0.7.0/glance-winter.png) · [Heat](screenshots/v0.7.0/glance-heat.png) · [Cold](screenshots/v0.7.0/glance-cold.png)

## Choose a view

Use **Glance** or **Geek** under the location selector. Omarchy remembers the choice
in the widget settings. Both views put the same official alerts first. Changing views
leaves the weather worker, places and notifications alone.

- **Glance** opens on a fresh install. It shows day one, a 12-hour list of model highlights
  and six illustrated buttons. Choose a weather topic for a plain-English explanation,
  then **Show readings and sources** for the figures. **All days and update times** expands the outlooks.
- **Geek** keeps the original timeline and all six detailed cards open. Upgrading from
  v0.5.1 with `bin/install` starts here.

Use Tab to move between controls, the arrow keys to choose a view, and Enter or Space
to activate it. Page Up and Page Down scroll the panel.

### Auto Geek

Turn on **Auto Geek** beside Glance and Geek. Below the official alerts, choose a
minimum SPC Day 1 outlook for the selected place. The choices are 1 Marginal,
2 Slight (default), 3 Enhanced, 4 Moderate and 5 High. An outlook at or above
that level switches the panel to Geek. A lower outlook returns it to Glance.
Missing, stale or expired outlooks show as unavailable and do not trigger Geek.

Optionally turn on **Also switch for NWS warnings**. A current warning for the
selected place then switches to Geek regardless of the outlook. Both switches
start off. These preferences change only the panel layout. They never open the
popup or change alert delivery.

Choosing Glance or Geek turns automation off. Switching Auto Geek off directly
restores the previous manual view. Omarchy remembers your threshold and warning preference.

**See the same storm replay three ways** · [High threshold in Glance](screenshots/v0.7.0/auto-glance-high.png) · [Slight threshold in Geek](screenshots/v0.7.0/auto-geek-slight.png) · [NWS warning override](screenshots/v0.7.0/auto-geek-warning.png)

## Radar

[Compact map](screenshots/v0.8.0/radar-compact.png) · [Expanded map](screenshots/v0.8.0/radar-wide.png) · [Closer view](screenshots/v0.8.0/radar-zoom.png) · [Denver radar](screenshots/v0.8.0/radar-denver.png) · [Stale scan example](screenshots/v0.8.0/radar-stale.png)

The dark aerial map shows up to five town labels in compact view and nine when expanded.

In either view, open **Show radar** below the official alerts. The blue pin marks
the selected point. The map covers the contiguous United States and starts about
140 miles across. Use **+** or **−** for a closer look or a wider region. **Expand
map** makes the panel wider even if you have no other radar app installed.

- Choose **30**, **60** or **120 min**. The radar opens **paused on the latest scan**, including when Auto Geek expands it. Press **Play** to animate. The loop samples available NOAA MRMS base
  reflectivity scans in five-minute intervals, or ten minutes for the two-hour
  view. The first image is the newest available scan. Allow a few seconds for
  earlier frames to arrive. Times use the desktop time zone.
- Use **Pause** to stop the loop, drag the slider or focus it and use the arrow keys. **Latest**
  stops on the newest frame. A blank area can mean no coverage or no returns.
  Scans are observations, not a forecast. When the newest available scan is
  over 15 minutes old the loop is hidden.
- With Auto Geek enabled, turn on **Expand radar with Auto Geek** to show the
  loop whenever Auto Geek selects the detailed view. It starts off. The option
  never opens the popup itself. You can collapse the radar for the rest of that
  visit. No live radar is shown during a demonstration.
- **Open Omastorm · saved view** is available when the optional Omastorm plugin
  is installed. It opens Omastorm with its own settings. Weather Sentry does
  not send it a location. Its map may show a different place.

## Reading the storm ingredients

Both views show the [NWS damage threat](https://vlab.noaa.gov/web/nws-common-alerting-protocol/cap-documentation)
when a tornado, thunderstorm or flash flood alert carries a recognised damage tag.
The original event, headline and instructions stay intact. No tag is inferred from model data.

The following are display rules for the models, not official warning criteria.

- Below 250 J/kg of CAPE, the panel pairs low instability with surface-to-500 hPa shear
  of at least 40 knots in the **same hour**. It omits the standalone low-fuel line
  when strong shear appears in the window.
- A strong cap needs at least 100 J/kg each of CAPE and inhibition in the same hour.
  At 250 J/kg of CAPE or more the existing cap-and-fuel explanation takes over.
  The detailed readings remain available even when no sentence applies.

## What it shows

- **The bar pill** shows one of these, in order:
  1. The most serious active NWS alert across your places, in NWS's own words. Warnings are red and watches are yellow.
  2. Today's SPC risk category (Marginal and up).
  3. Today's WPC winter severity (Minor and up), shown as "Winter: MODERATE" with a snowflake.
  4. A quiet icon.

  Active official alerts take priority. A failed check or stale alert data never produces the quiet icon.
- **The panel**, in a fixed order:
  1. **Official NWS alerts.** The full text is one click away.
  2. **Outlooks**, as the agencies label them:
     - SPC days 1, 2 and 3.
     - WPC excessive rainfall, day 1.
     - WPC Winter Storm Severity Index, days 1, 2 and 3.
     - NWS HeatRisk (experimental): today's level, and the week's highest when it is higher.
  3. **A 12-hour timeline** showing when each ingredient peaks, against the SPC outlook window.
  4. **Six hazard cards:** Tornado, Large hail, Damaging wind, Flash flooding, Winter weather, and Heat and cold. Each card shows the official layer (SPC, WPC, WSSI or HeatRisk), the ingredients with units and times, and plain-English sentences. Every value names its model and run time, and every card shows how old its data is.
- **Notifications.** Each NWS warning or watch for a saved place notifies once, and again for each NWS update. A restart sends nothing again.
  - Tornado and Severe Thunderstorm notifications use four local bloodhound icons.
    Yellow indicates a watch and red indicates a warning. A funnel marks a tornado
    alert and lightning marks a severe thunderstorm alert. Read the official event
    name and text for details. Other events keep the standard alert symbol.
  - Warnings are critical: they stay on screen and get through Do Not Disturb and fullscreen windows.
  - Watches are normal and respect Do Not Disturb.
  - Advisories, statements, outlooks and ingredients never notify.

### How it stays honest

- **Fixed sentences.** Ingredient sentences come from a fixed, tested rule table (`rules/table.py`). They describe what the model shows and never forecast. Words like "likely" appear only when quoting SPC or NWS.
- **Missing data stays missing.** Missing or stale data is shown as missing, never guessed.
- **No estimates.** Storm-relative helicity, downdraught CAPE and updraft values are not available from the data source, so they are not shown or estimated.
- **Derived values are labelled.** Shear and lapse rate are worked out from other fields and say so.
- **Feels-like is Open-Meteo's.** Feels-like and wet-bulb temperatures are labelled as Open-Meteo values. NWS heat index and wind chill are not available, so they are never shown or estimated.
- **Experimental is marked.** NWS HeatRisk is experimental and, in NWS's words, supplementary to official NWS heat products. It never feeds the bar pill.

## Requirements

- **Omarchy** with the Quattro shell and `omarchy-plugin-validate`. Checked on Omarchy 4.6.0 with Quickshell 0.3.2.
- **Python 3** (standard library only) and **curl**.
- **A place in the United States.** NWS, SPC and WPC cover the US only.

## Install

From the source folder (a release archive or a clone):

```bash
./bin/install
omarchy restart shell
omarchy bar put shaggyrs6.weather-sentry --section right
```

`bin/install` runs the offline tests first, installs only the runtime files into
`~/.config/omarchy/plugins/shaggyrs6.weather-sentry`, and keeps any previous install as a
backup. Use `omarchy restart shell`, not a refresh, after installing or upgrading.

## Set your places

Open Weather Sentry from the bar. Enter a US city or a five-digit ZIP code, select
**Search**, then choose a match. Use a state abbreviation for a more specific search,
for example `Springfield, IL`. Your first place is home. Open **Manage locations**
to add or change up to three places.

Search runs on your device using bundled US Census data. Weather and alerts apply to
one reference point inside the selected city or ZIP area. Some postal ZIP codes,
including some used only for PO boxes, have no mapped area. If a place is missing or
you need a more precise point, use the coordinate command below.

Saved places are kept in a private file (`~/.local/state/weather-sentry/locations.json`,
readable only by you). They stay outside Omarchy's shell settings.

```bash
P=~/.config/omarchy/plugins/shaggyrs6.weather-sentry/worker/sentry.py
python3 $P locations set --slot 1 --name Home --lat 39.80 --lon -89.65
python3 $P locations set --slot 2 --name Office --lat 39.84 --lon -89.65
python3 $P locations list
python3 $P locations remove --slot 2
```

The plugin picks up changes within about a minute. Nothing is looked up from your IP address.

## Settings

In Omarchy's widget settings, or with `omarchy bar set shaggyrs6.weather-sentry <key> <value>`:

| Key | Values | Default |
| --- | --- | --- |
| `viewMode` | `auto` (installation default), `glance` or `geek` | `auto` |
| `autoGeek` | Automatic panel view | `false` |
| `autoRadar` | Expand radar when Auto Geek selects Geek | `false` |
| `autoGeekThreshold` | `marginal`, `slight`, `enhanced`, `moderate`, `high` | `slight` |
| `autoGeekWarning` | Also use Geek for active NWS warnings when automation is enabled | `false` |
| `units` | `us` (mph, inches, feet) or `metric` (km/h, mm, metres) | `us` |
| `notifyWarnings` | `true` or `false` | `true` |
| `notifyWatches` | `true` or `false` | `true` |
| `demoMode` | `true` replays 6 December 2026 from saved data, with no network requests and no notifications | `false` |

## Upgrade, roll back or remove

- **Upgrade:** `./bin/install` from the new version, then `omarchy restart shell`. Your places, notification history and cache are kept.
- **Roll back** to the install kept before the last upgrade: `./bin/rollback`, then `omarchy restart shell`.
- **Remove:** `omarchy plugin remove shaggyrs6.weather-sentry`. Omarchy unloads the plugin, which stops its worker, and keeps the folder as a backup. Your places and history stay in `~/.local/state/weather-sentry/` until you delete that folder yourself.

## Privacy and network access

The shared weather worker and an independent, on-demand radar helper use
`curl` with fixed HTTPS hosts, timeouts, size limits and no redirects:

| Host | What | How often |
| --- | --- | --- |
| `opengeo.ncep.noaa.gov` | NOAA radar timestamps and transparent image layers | While radar is open, check every two minutes and fetch missing frames |
| `basemap.nationalmap.gov` | Muted USGS aerial imagery with a few locally added town names | On demand, cached for 24 hours per map area |
| `api.weather.gov` | Active alerts and a weekly county and office lookup for each saved place | Targets 5 minutes normally, 2 minutes during other active alerts, and 1 minute during a watch. Places share one request slot every 30 seconds. |
| `tgftp.nws.noaa.gov` | National NWS CAP bulletin index and selected public bulletins, matched locally | During an alert outage only, at most once every 3 minutes per place, up to six bulletin downloads per check |
| `www.spc.noaa.gov` | Convective outlooks, days 1 to 3 (national files, tested locally) | Every 30 to 60 minutes; day 1 every 15 while an alert is active |
| `www.wpc.ncep.noaa.gov` | Excessive rainfall outlook, day 1, and Winter Storm Severity Index, days 1 to 3 (national files, about 0.6 MB each) | Every 30 minutes (rainfall); hourly to every 2 hours (winter) |
| `api.open-meteo.com` | HRRR and GFS model values for each saved place, and HRRR run time | Hourly; every 30 minutes while an alert is active |
| `mapservices.weather.noaa.gov` | NWS HeatRisk (experimental), 7 days, for each saved place | Every 3 hours |

- **What's shared:** city and ZIP searches run locally. NWS and Open-Meteo receive the saved coordinates rounded to 4 decimal places, which are used to look up alerts and model data. Saved names stay local.
- **Radar privacy.** Opening radar, manually or through Auto Geek, sends a map bounding box to NOAA and USGS. The centre is rounded to a 10 km Web Mercator grid, which still reveals the approximate area. The pin is positioned locally. Radar has its own lock, cache and budget in the private `radar/` state folder. It never holds up alert polling. Cached radar frames expire after three hours and old cache entries are pruned on use.
- **Request budget:** the budget is saved to disk before every request. Failures back off from 20 seconds to 10 minutes, and any `Retry-After` a server sends is honoured.
- **Alert delivery:** the worker updates the bar and panel and sends eligible notifications before refreshing outlooks. It checks again when a poll is due between outlook requests. Several watched places can take longer because they share the NWS request limit.
- **Alert freshness:** malformed responses leave the last valid check in place. Expired and cancelled messages drop out of the alert list. The desktop independently marks alert data stale after ten minutes, even during a slow refresh.
- **Winter totals:** snowfall uses the next 12 hourly accumulations. If an hourly value is missing, the affected snow total or freezing-rain count shows as unavailable.
- **Daily caps:** each source has a daily cap. With three places the worst case is about 430 Open-Meteo requests a day, well under its free limit.
- **Where data lives:** cached responses and the request budget stay in `~/.local/state/weather-sentry/`, readable only by you.
- **Safe text:** text from the network is only ever shown as plain text, never as markup, and is passed to notifications as separate arguments, never through a shell.

## Troubleshooting

- **Plugin status:** `qs ipc -i <instance> call shaggyrs6.weather-sentry.service status` prints the worker state, settings and data status for each place. The instance comes from `qs list --all`.
- **NWS bulletin archive** is a partial backup for tornado and severe thunderstorm watches and warnings during an outage. It appears only after a failed check with missing or stale primary data. It uses the saved point’s previously verified NWS office and county, so a new place must first connect successfully. Weather Sentry checks recent US bulletins from that office (up to six hours), matching warning polygons or watch counties locally. No coordinates go to the archive, though the requested bulletins can reveal the region.
- The archive time is the newest entry in the national listing. Entries disappear at expiry, on a failed archive refresh or when the listing is over five minutes old. The archive can lag or miss changes, including cancellations. **An empty list does not mean there are no alerts.** It cannot clear the outage message, change Auto Geek or send notifications. Check official sources for current alerts.
- **NWS alerts unavailable** means the NWS service returned a server error. **NWS check failed** covers connection problems, rate limits and unusable responses. Open the panel for the affected place, the last successful check and the earliest automatic retry in desktop local time. The message clears after a successful check. A recent, unexpired alert stays visible until it expires or the feed becomes stale after ten minutes.
- **No alert data** means the app cannot establish current alert coverage. Use [weather.gov](https://www.weather.gov/) or local media for current alerts. Outlooks and model data are checked separately and cannot establish that there are no warnings.
- **"Worker stopped":** the shell restarts the worker after 15 minutes without a valid update, including during startup. After three consecutive failures it retries every 10 minutes. Restarting the shell starts an immediate retry cycle.

## Development

```bash
./bin/test        # offline tests and manifest validation; exit 0 = pass
./bin/test-gui    # isolated Qt test of the pill and panel; writes screenshots/
python3 worker/sentry.py demo     # the 6 December 2026 storm replay as JSON
python3 worker/sentry.py demo --winter   # the 8 December 2026 winter replay as JSON
python3 worker/sentry.py replay --fixture tests/fixtures/2026-12-06 --start 06:00 --end 18:00
./bin/package     # source archive and SHA256SUMS in dist/
./bin/release-check dist/omarchy-weather-sentry-<version>.tar.gz   # install, upgrade and rollback checks
```

| Path | What it is |
| --- | --- |
| `manifest.json` | Plugin `shaggyrs6.weather-sentry`: a service plus a bar widget |
| `Service.qml` | Runs the one Python worker and keeps its latest snapshot |
| `BarWidget.qml`, `SentryPanel.qml`, `AlertItem.qml`, `HazardCard.qml`, `TimelineStrip.qml` | Bar pill and panel. They only draw what the worker produced |
| `worker/` | Fetching, cache, budget, lock, backoff, places, model merge, derived values, pill choice, notifications |
| `rules/` | The fixed rule table and the hazard cards |
| `tests/` | Offline tests, the GUI test, and the 6 December 2026 replay fixture |
| `spike/` | Phase 0 data research: `MODELS.md` and `VARIABLES.md` record what each source really provides |

## Data sources and attribution

- **[National Weather Service API](https://www.weather.gov/documentation/services-web-API):** official alerts. US Government work.
- **[Storm Prediction Center](https://www.spc.noaa.gov/gis/):** convective outlooks. US Government work.
- **[Weather Prediction Center](https://www.wpc.ncep.noaa.gov/qpf/excessive_rainfall_outlook_ero.php):** excessive rainfall outlook and [Winter Storm Severity Index](https://www.wpc.ncep.noaa.gov/wwd/wssi/wssi.php). US Government work.
- **[NWS HeatRisk](https://www.wpc.ncep.noaa.gov/heatrisk/):** experimental heat risk, 0 to 4, for 7 days. NWS describes it as supplementary to official NWS heat products. US Government work.
- **[Open-Meteo](https://open-meteo.com/):** model values from NOAA's HRRR and GFS. Weather data by Open-Meteo.com, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **[Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/):** the WPC outlook history in the 6 December 2026 test fixture only. It is unofficial and never used live.
- **[US Census Bureau Gazetteer Files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2025.html):** reference points for local city and ZIP-area search.

See `NOTICES.md`. The plugin's own source is MIT licensed (`LICENSE`); that licence does not
cover the data or the agencies' names.
