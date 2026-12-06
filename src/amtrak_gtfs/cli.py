"""`amtrak-gtfs fetch` mirrors Amtrak's zip into upstream/; `reference` stores
what later fixes need from it; `build` writes the repaired zip."""

from __future__ import annotations

import argparse
import io
import logging
import os
import urllib.request
import zipfile
from pathlib import Path

from amtrak_gtfs.feed import Feed, history
from amtrak_gtfs.fixes import STEPS, fix_no_dst_stops

UPSTREAM_URL = "https://content.amtrak.com/content/gtfs/GTFS.zip"

log = logging.getLogger(__name__)


def fetch(url: str, dest: Path) -> None:
    """Replace dest's .txt files with the ones in the zip at url."""
    req = urllib.request.Request(url, headers={"User-Agent": "gtfs.zone"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".txt") and "/" not in n]
        if "trips.txt" not in names:
            raise RuntimeError(f"{url} has no trips.txt: {zf.namelist()}")
        dest.mkdir(parents=True, exist_ok=True)
        for old in dest.glob("*.txt"):
            old.unlink()
        for name in names:
            (dest / name).write_bytes(zf.read(name))
    log.info("fetched %d files from %s", len(names), url)


def build(src: Path, out: Path, history_count: int) -> None:
    feed = Feed.read_dir(src)
    previous = history(os.path.relpath(src), feed, history_count)
    log.info(
        "previous versions: %s",
        ", ".join(f.feed_info("feed_version") for f in previous) or "none",
    )
    for name, step in STEPS:
        step(feed, previous)
        log.info("applied %s", name)
    feed.write_zip(out)
    log.info("wrote %s", out)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="amtrak-gtfs")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_fetch = sub.add_parser("fetch", help="mirror Amtrak's zip into upstream/")
    p_fetch.add_argument("--url", default=UPSTREAM_URL)
    p_fetch.add_argument("--dest", type=Path, default=Path("upstream"))
    p_ref = sub.add_parser(
        "reference", help="store upstream's standard-time Arizona stop times"
    )
    p_ref.add_argument("--src", type=Path, default=Path("upstream"))
    p_ref.add_argument("--out", type=Path, default=fix_no_dst_stops.REFERENCE)
    p_build = sub.add_parser("build", help="apply the fix steps and write the zip")
    p_build.add_argument("--src", type=Path, default=Path("upstream"))
    p_build.add_argument("--out", type=Path, default=Path("dist/amtrak_gtfs.zip"))
    p_build.add_argument(
        "--history",
        type=int,
        default=7,
        help="earlier upstream versions to read from git for gap filling",
    )
    args = parser.parse_args()
    if args.cmd == "fetch":
        fetch(args.url, args.dest)
    elif args.cmd == "reference":
        fix_no_dst_stops.update_reference(Feed.read_dir(args.src), args.out)
    else:
        build(args.src, args.out, args.history)
