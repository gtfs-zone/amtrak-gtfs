from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import fix_stops

_STOP_COLS = ["stop_id", "stop_name", "stop_timezone", "stop_lat", "stop_lon"]
_TIME_COLS = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]


def _feed(timezone="America/New_York", lbo_time="35:05:00"):
    stops = [
        ["MCD", "Merced", "America/Los_Angeles", "37.3", "-120.5"],
        ["LBO", "Lbo", timezone, "54.77395978", "-101.84806319"],
        ["GLY", "Gilroy", "America/Los_Angeles", "37.0", "-121.6"],
    ]
    times = [
        ["t", "13:15:00", "13:15:00", "MCD", "1"],
        ["t", lbo_time, lbo_time, "LBO", "2"],
        ["t", "39:05:00", "39:10:00", "GLY", "3"],
        ["u", "8:00:00", "8:00:00", "MCD", "1"],
        ["u", "30:00:00", "30:00:00", "GLY", "2"],
    ]
    return Feed(
        {
            "stops.txt": Table(
                list(_STOP_COLS), [dict(zip(_STOP_COLS, r, strict=True)) for r in stops]
            ),
            "stop_times.txt": Table(
                list(_TIME_COLS), [dict(zip(_TIME_COLS, r, strict=True)) for r in times]
            ),
        }
    )


def _stop(feed, stop_id):
    return next(r for r in feed.tables["stops.txt"].rows if r["stop_id"] == stop_id)


def _times(feed, trip_id):
    return [
        (r["arrival_time"], r["departure_time"])
        for r in feed.tables["stop_times.txt"].rows
        if r["trip_id"] == trip_id
    ]


def test_corrects_stop_fields():
    feed = _feed()
    fix_stops.apply(feed, [])
    lbo = _stop(feed, "LBO")
    assert lbo["stop_name"] == "Los Banos"
    assert lbo["stop_timezone"] == "America/Los_Angeles"
    assert (lbo["stop_lat"], lbo["stop_lon"]) == ("37.064129", "-120.859168")


def test_shifts_by_zone_difference_and_removes_day_jump():
    feed = _feed()
    fix_stops.apply(feed, [])
    assert _times(feed, "t") == [
        ("13:15:00", "13:15:00"),
        ("14:05:00", "14:05:00"),
        ("15:05:00", "15:10:00"),
    ]


def test_leaves_trips_without_corrected_stops():
    feed = _feed()
    fix_stops.apply(feed, [])
    assert _times(feed, "u") == [("8:00:00", "8:00:00"), ("30:00:00", "30:00:00")]


def test_no_retiming_when_upstream_timezone_is_already_right():
    feed = _feed(timezone="America/Los_Angeles", lbo_time="14:05:00")
    fix_stops.apply(feed, [])
    assert _stop(feed, "LBO")["stop_name"] == "Los Banos"
    assert _times(feed, "t")[1] == ("14:05:00", "14:05:00")
    assert _times(feed, "t")[2] == ("39:05:00", "39:10:00")


def test_vancouver_wa_moves_to_pacific_and_loses_the_day_jump():
    stops = [
        ["PDX", "Portland", "America/Los_Angeles", "45.5", "-122.7"],
        ["VAN", "Vancouver", "America/Vancouver", "45.6", "-122.7"],
        ["KEL", "Kelso", "America/Los_Angeles", "46.1", "-122.9"],
    ]
    times = [
        ["t", "9:45:00", "9:45:00", "PDX", "1"],
        ["t", "33:01:00", "33:03:00", "VAN", "2"],
        ["t", "34:36:00", "34:38:00", "KEL", "3"],
    ]
    feed = Feed(
        {
            "stops.txt": Table(
                list(_STOP_COLS), [dict(zip(_STOP_COLS, r, strict=True)) for r in stops]
            ),
            "stop_times.txt": Table(
                list(_TIME_COLS), [dict(zip(_TIME_COLS, r, strict=True)) for r in times]
            ),
        }
    )
    fix_stops.apply(feed, [])
    assert _stop(feed, "VAN")["stop_timezone"] == "America/Los_Angeles"
    assert _times(feed, "t") == [
        ("9:45:00", "9:45:00"),
        ("10:01:00", "10:03:00"),
        ("10:36:00", "10:38:00"),
    ]


def test_names_stops_sharing_a_name_apart():
    rows = [
        ["BBY", "Boston", "America/New_York", "42.3", "-71.1"],
        ["BOS", "Boston", "America/New_York", "42.4", "-71.1"],
        ["BON", "Boston North", "America/New_York", "42.4", "-71.1"],
    ]
    feed = Feed(
        {
            "stops.txt": Table(
                list(_STOP_COLS), [dict(zip(_STOP_COLS, r, strict=True)) for r in rows]
            ),
        }
    )
    fix_stops.apply(feed, [])
    assert [_stop(feed, s)["stop_name"] for s in ("BBY", "BOS", "BON")] == [
        "Boston Back Bay",
        "Boston South Station",
        "Boston North",
    ]
