from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import fix_stop_times

_TRIP_COLS = ["trip_id", "trip_short_name"]
_TIME_COLS = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]


def _feed(wel_arrival="6:12:00"):
    trips = [["a", "8903"], ["b", "8904"]]
    times = [
        ["a", "6:00:00", "6:00:00", "WIC", "1"],
        ["a", wel_arrival, "6:37:00", "WEL", "2"],
        ["b", "6:12:00", "6:37:00", "WEL", "1"],
    ]
    return Feed(
        {
            "trips.txt": Table(
                list(_TRIP_COLS), [dict(zip(_TRIP_COLS, r, strict=True)) for r in trips]
            ),
            "stop_times.txt": Table(
                list(_TIME_COLS), [dict(zip(_TIME_COLS, r, strict=True)) for r in times]
            ),
        }
    )


def _times(feed):
    return [
        (r["trip_id"], r["stop_id"], r["arrival_time"], r["departure_time"])
        for r in feed.tables["stop_times.txt"].rows
    ]


def test_corrects_matching_trip_and_stop_only():
    feed = _feed()
    fix_stop_times.apply(feed, [])
    assert _times(feed) == [
        ("a", "WIC", "6:00:00", "6:00:00"),
        ("a", "WEL", "6:37:00", "6:37:00"),
        ("b", "WEL", "6:12:00", "6:37:00"),
    ]


def test_leaves_value_changed_upstream():
    feed = _feed(wel_arrival="6:30:00")
    fix_stop_times.apply(feed, [])
    assert _times(feed)[1] == ("a", "WEL", "6:30:00", "6:37:00")
