"""Fix steps applied to the upstream feed, in order."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import (
    backfill_calendar,
    clear_agency_route_urls,
    color_routes,
    cut_through_cars,
    drop_duplicate_trains,
    drop_expired_services,
    drop_unused,
    extend_short_shapes,
    feed_info,
    fill_schedule_gaps,
    fix_dst_change_times,
    fix_no_dst_stops,
    fix_stop_times,
    fix_stops,
    group_stations,
    merge_gold_runner,
    merge_partner_trips,
    move_stray_trips,
    name_routes,
    reverse_backwards_shapes,
    route_bus_shapes,
    route_shapes_on_rail,
    route_shapes_through_stops,
    set_optional_columns,
    split_bus_routes,
    stable_ids,
    stitch_missing_shapes,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from amtrak_gtfs.feed import Feed

STEPS: list[tuple[str, Callable[[Feed, list[Feed]], None]]] = [
    ("fill_schedule_gaps", fill_schedule_gaps.apply),
    ("fix_stops", fix_stops.apply),
    ("move_stray_trips", move_stray_trips.apply),
    ("fix_no_dst_stops", fix_no_dst_stops.apply),
    ("fix_dst_change_times", fix_dst_change_times.apply),
    ("fix_stop_times", fix_stop_times.apply),
    ("merge_gold_runner", merge_gold_runner.apply),
    ("merge_partner_trips", merge_partner_trips.apply),
    ("reverse_backwards_shapes", reverse_backwards_shapes.apply),
    ("extend_short_shapes", extend_short_shapes.apply),
    ("route_shapes_through_stops", route_shapes_through_stops.apply),
    ("stitch_missing_shapes", stitch_missing_shapes.apply),
    ("route_shapes_on_rail", route_shapes_on_rail.apply),
    ("route_bus_shapes", route_bus_shapes.apply),
    ("clear_agency_route_urls", clear_agency_route_urls.apply),
    ("color_routes", color_routes.apply),
    ("backfill_calendar", backfill_calendar.apply),
    ("drop_duplicate_trains", drop_duplicate_trains.apply),
    ("drop_expired_services", drop_expired_services.apply),
    ("cut_through_cars", cut_through_cars.apply),
    ("split_bus_routes", split_bus_routes.apply),
    ("drop_unused", drop_unused.apply),
    ("name_routes", name_routes.apply),
    ("group_stations", group_stations.apply),
    ("set_optional_columns", set_optional_columns.apply),
    ("stable_ids", stable_ids.apply),
    ("feed_info", feed_info.apply),
]
