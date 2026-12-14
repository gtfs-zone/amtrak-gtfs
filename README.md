# Amtrak GTFS (gtfs.zone)

Amtrak's published GTFS, mirrored and repaired. The feed is published at:

```
https://gtfs-zone.github.io/amtrak-gtfs/amtrak_gtfs.zip
```

Validator reports for the upstream feed and this one are at
`validation/upstream.html` and `validation/output.html` next to the zip.

stop_ids (station codes) and trip_short_names (train numbers) are Amtrak's,
so realtime data matched on them (rt.gtfs.zone/amtrak) matches this feed.
Every other ID is this feed's own (see Stable IDs below).

## Changes from upstream

- **Schedule-change gaps**: each release drops some trains on the dates up to
  their new schedule's start (often the day after publishing), though the
  previous release ran them then. For each train that runs here only from a
  later date, the dates in between are filled with the trips of the newest of
  the last 7 releases (from git history) that ran it, keeping their trip_ids,
  as `calendar_dates.txt` services. Trains dropped entirely are not restored.
- **Calendar backfill**: Amtrak starts every calendar on the day it publishes,
  so a long-distance train that left before that day has no active service on
  its service date. Services starting on the feed's first date are moved back
  by the longest trip's span in days, keeping their weekday pattern.
- **Through cars**: Amtrak lists through cars as trains repeating their main
  train's stops (27 runs every stop of 7 from Chicago to Spokane). Here they
  run only on their own section (27 Spokane to Portland, 28, 448/449, 1027/1028),
  linked to the main train at the split or join by a `transfers.txt` row
  with transfer_type 4. 421 and 422 (Chicago to Los Angeles on the Texas Eagle
  and the Sunset Limited) have no section of their own and are removed;
  transfers link 21 to 1 and 2 to 22 at San Antonio instead.
- **Bus lines**: Amtrak files each Thruway operator's buses under one route
  named "Amtrak Thruway Connecting Service" (one of them runs from Seattle to
  Fort Myers). Here each is split into lines by stop pattern, named by their
  end stops ("Bakersfield - Los Angeles"), with the old name as route_desc.
- **Gold Runner**: Amtrak leaves the Gold Runner (Oakland/Sacramento -
  Bakersfield, trains 7xx) out of its feed. Its trains come from the San
  Joaquin Joint Powers Authority's feed (published by Trillium), on the
  Amtrak agency with station codes as stop_ids and times in Eastern time
  like Amtrak's. Train numbers come from `reference/gold_runner_trains.csv`
  by first stop, departure and last stop, as that feed lacks some and
  swaps others. Its buses are left out (Amtrak's Thruway lists them).
- **Stable IDs**: Amtrak renumbers trips, routes and services between
  releases. Here agency, route, service, shape and trip IDs are
  `<label>-<8 hex digits>`, the digits a hash of the row and what it refers
  to (stop_times for a trip, calendar_dates for a service, points for a
  shape), so an ID stays the same while its content does. Labels: agency or
  route name, service start-end date, shape end stops, train number
  (`171-1a2b3c4d`).

## How it works

The `Publish` workflow runs every 3 hours:

1. `uv run amtrak-gtfs fetch` mirrors Amtrak's zip into `upstream/`, committed
   when it changes, so git history is a record of Amtrak's releases, and the
   Gold Runner's into `partners/gold_runner/`;
   `uv run amtrak-gtfs reference` stores its standard-time Arizona stop times
   in `reference/` for when only summer schedules are left;
   `uv run amtrak-gtfs route` routes bus legs not yet in
   `reference/bus_legs.csv` with the public OSRM server, and rail shapes past
   stations they miss on OpenStreetMap tracks from Overpass
   (`reference/rail_detours.csv`)
2. `uv run amtrak-gtfs build` applies the steps in `src/amtrak_gtfs/fixes/`
   in order and writes the zip
3. The MobilityData validator checks both feeds; the run fails if the output
   has more errors than upstream
4. The zip and reports deploy to GitHub Pages

## Data

The data in `upstream/` and the published zip is Amtrak's, except the Gold
Runner trains, from the San Joaquin Joint Powers Authority (`partners/`), the bus
shapes, routed on OpenStreetMap roads, and rail detours on OpenStreetMap
tracks: © OpenStreetMap contributors, available
under the Open Database License (attributions.txt in the zip). The code is
AGPL-3.0-or-later.
