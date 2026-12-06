from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import fix_dst_change_times

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_CAL_COLS = ["service_id", *_DAYS, "start_date", "end_date"]
_TRIP_COLS = ["trip_id", "service_id", "trip_short_name"]
_TIME_COLS = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]

# Train 4 on standard time: Needles, Kingman (no DST), Gallup
_REGULAR = [("NDL", "26:20:00"), ("KNG", "27:27:00"), ("GLP", "33:36:00")]
# 1004 on 2027-03-13, the night clocks go forward: Gallup an hour late
_CHANGE_NIGHT = [("NDL", "26:20:00"), ("KNG", "27:27:00"), ("GLP", "34:36:00")]


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed(trips):
    """trips: (trip_id, start_date, end_date, [(stop_id, time)])"""
    return Feed(
        {
            "agency.txt": _table(["agency_timezone"], [["America/New_York"]]),
            "stops.txt": _table(
                ["stop_id", "stop_timezone"],
                [
                    ["NDL", "America/Los_Angeles"],
                    ["KNG", "America/Phoenix"],
                    ["GLP", "America/Denver"],
                ],
            ),
            "calendar.txt": _table(
                _CAL_COLS,
                [[t, *["1"] * 7, start, end] for t, start, end, _ in trips],
            ),
            "trips.txt": _table(_TRIP_COLS, [[t, t, t] for t, *_ in trips]),
            "stop_times.txt": _table(
                _TIME_COLS,
                [
                    [t, time, time, stop_id, str(i)]
                    for t, *_, times in trips
                    for i, (stop_id, time) in enumerate(times, 1)
                ],
            ),
        }
    )


def _times(feed, trip_id):
    return [
        (r["stop_id"], r["arrival_time"])
        for r in feed.tables["stop_times.txt"].rows
        if r["trip_id"] == trip_id
    ]


def test_corrects_times_after_the_change():
    feed = _feed(
        [
            ("regular", "20270301", "20270311", _REGULAR),
            ("night", "20270313", "20270313", _CHANGE_NIGHT),
        ]
    )
    fix_dst_change_times.apply(feed, [])
    assert _times(feed, "night") == _REGULAR
    assert _times(feed, "regular") == _REGULAR


def test_rerun_changes_nothing():
    feed = _feed(
        [
            ("regular", "20270301", "20270311", _REGULAR),
            ("night", "20270313", "20270313", _REGULAR),
        ]
    )
    fix_dst_change_times.apply(feed, [])
    assert _times(feed, "night") == _REGULAR


def test_needs_a_sibling_with_the_corrected_times():
    feed = _feed([("night", "20270313", "20270313", _CHANGE_NIGHT)])
    fix_dst_change_times.apply(feed, [])
    assert _times(feed, "night") == _CHANGE_NIGHT


def test_leaves_a_trip_running_on_and_off_the_change_night():
    feed = _feed(
        [
            ("regular", "20270301", "20270311", _REGULAR),
            ("both", "20270312", "20270314", _CHANGE_NIGHT),
        ]
    )
    fix_dst_change_times.apply(feed, [])
    assert _times(feed, "both") == _CHANGE_NIGHT
