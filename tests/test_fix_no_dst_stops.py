import pytest

from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import fix_no_dst_stops

_CAL_COLS = ["service_id", "start_date", "end_date"]
_TRIP_COLS = ["trip_id", "service_id", "trip_short_name"]
_TIME_COLS = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]


@pytest.fixture(autouse=True)
def reference(tmp_path, monkeypatch):
    path = tmp_path / "no_dst_stops.csv"
    monkeypatch.setattr(fix_no_dst_stops, "REFERENCE", path)
    return path


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed(trips, times):
    return Feed(
        {
            "agency.txt": _table(["agency_timezone"], [["America/New_York"]]),
            "stops.txt": _table(
                ["stop_id", "stop_timezone"],
                [["NDL", "America/Los_Angeles"], ["KNG", "America/Phoenix"]],
            ),
            "calendar.txt": _table(
                _CAL_COLS,
                [
                    ["winter", "20261129", "20270311"],
                    ["summer", "20270314", "20271129"],
                ],
            ),
            "trips.txt": _table(_TRIP_COLS, trips),
            "stop_times.txt": _table(_TIME_COLS, times),
        }
    )


def _times(feed, trip_id):
    return [
        (r["stop_id"], r["arrival_time"], r["departure_time"])
        for r in feed.tables["stop_times.txt"].rows
        if r["trip_id"] == trip_id
    ]


def _train(summer_kng="26:27:00"):
    return _feed(
        [["w", "winter", "4"], ["s", "summer", "4"]],
        [
            ["w", "26:20:00", "26:22:00", "NDL", "1"],
            ["w", "27:27:00", "27:27:00", "KNG", "2"],
            ["s", "26:20:00", "26:22:00", "NDL", "1"],
            ["s", summer_kng, summer_kng, "KNG", "2"],
        ],
    )


def test_moves_summer_no_dst_stops_an_hour_later():
    feed = _train()
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s") == [
        ("NDL", "26:20:00", "26:22:00"),
        ("KNG", "27:27:00", "27:27:00"),
    ]
    assert _times(feed, "w")[1] == ("KNG", "27:27:00", "27:27:00")


def test_leaves_times_fixed_upstream():
    feed = _train(summer_kng="27:27:00")
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s")[1] == ("KNG", "27:27:00", "27:27:00")


def test_needs_a_standard_time_sibling():
    feed = _train()
    feed.tables["trips.txt"].rows[0]["trip_short_name"] = "1004"
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s")[1] == ("KNG", "26:27:00", "26:27:00")


def test_finds_sibling_in_earlier_version():
    earlier = _train()
    feed = _train()
    feed.tables["trips.txt"].rows.pop(0)
    feed.tables["stop_times.txt"].rows[:2] = []
    fix_no_dst_stops.apply(feed, [earlier])
    assert _times(feed, "s")[1] == ("KNG", "27:27:00", "27:27:00")


def test_undoes_midnight_wrap():
    feed = _feed(
        [["w", "winter", "8901"], ["s", "summer", "8901"]],
        [
            ["w", "0:15:00", "0:15:00", "KNG", "1"],
            ["s", "23:15:00", "23:15:00", "KNG", "1"],
        ],
    )
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s") == [("KNG", "00:15:00", "00:15:00")]


def test_removes_day_jump():
    feed = _feed(
        [["w", "winter", "8004"], ["s", "summer", "8004"]],
        [
            ["w", "25:45:00", "25:45:00", "NDL", "1"],
            ["w", "26:30:00", "26:30:00", "KNG", "2"],
            ["s", "25:45:00", "25:45:00", "NDL", "1"],
            ["s", "49:30:00", "49:30:00", "KNG", "2"],
        ],
    )
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s")[1] == ("KNG", "26:30:00", "26:30:00")


def test_finds_sibling_in_reference(reference):
    fix_no_dst_stops.update_reference(_train(), reference)
    feed = _train()
    feed.tables["trips.txt"].rows.pop(0)
    feed.tables["stop_times.txt"].rows[:2] = []
    fix_no_dst_stops.apply(feed, [])
    assert _times(feed, "s")[1] == ("KNG", "27:27:00", "27:27:00")


def test_reference_keeps_trains_the_feed_no_longer_has_on_standard_time(reference):
    fix_no_dst_stops.update_reference(_train(), reference)
    summer_only = _train()
    summer_only.tables["trips.txt"].rows.pop(0)
    summer_only.tables["stop_times.txt"].rows[:2] = []
    fix_no_dst_stops.update_reference(summer_only, reference)
    assert reference.read_text().splitlines() == [
        "trip_short_name,trip_id,stop_id,arrival_time,departure_time",
        "4,w,KNG,27:27:00,27:27:00",
    ]


def test_reference_replaces_a_trains_variants(reference):
    fix_no_dst_stops.update_reference(_train(), reference)
    retimed = _train()
    retimed.tables["stop_times.txt"].rows[1]["arrival_time"] = "27:30:00"
    fix_no_dst_stops.update_reference(retimed, reference)
    assert reference.read_text().splitlines()[1:] == ["4,w,KNG,27:30:00,27:27:00"]
