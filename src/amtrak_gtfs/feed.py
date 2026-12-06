"""A GTFS feed held as text tables, read from a directory or a git revision and
written to a zip."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import subprocess
import zipfile
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

log = logging.getLogger(__name__)

# Fixed timestamp for zip entries so identical tables give an identical zip.
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


@dataclass
class Table:
    columns: list[str]
    rows: list[dict[str, str]] = field(default_factory=list)


def _parse(f: io.TextIOBase) -> Table:
    reader = csv.DictReader(f)
    columns = [c.strip() for c in reader.fieldnames or []]
    rows = [
        {c: (v or "").strip() for c, v in zip(columns, row.values(), strict=False)}
        for row in reader
    ]
    return Table(columns, rows)


def _csv(table: Table) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf, table.columns, lineterminator="\n", extrasaction="ignore"
    )
    writer.writeheader()
    writer.writerows(table.rows)
    return buf.getvalue()


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


@dataclass
class Feed:
    tables: dict[str, Table]

    @classmethod
    def read_dir(cls, path: Path) -> Feed:
        tables: dict[str, Table] = {}
        for txt in sorted(path.glob("*.txt")):
            with txt.open(newline="", encoding="utf-8-sig") as f:
                tables[txt.name] = _parse(f)
        return cls(tables)

    @classmethod
    def read_git(cls, rev: str, path: str) -> Feed:
        """Read the .txt files under path as they were at git revision rev."""
        names = _git("ls-tree", "--name-only", f"{rev}:./{path}").decode().split()
        tables: dict[str, Table] = {}
        for name in sorted(n for n in names if n.endswith(".txt")):
            text = _git("show", f"{rev}:./{path}/{name}").decode("utf-8-sig")
            tables[name] = _parse(io.StringIO(text, newline=""))
        return cls(tables)

    def feed_info(self, column: str) -> str:
        """A column of the first feed_info.txt row, or "" if there is none."""
        table = self.tables.get("feed_info.txt")
        return table.rows[0].get(column, "") if table and table.rows else ""

    def digest(self) -> str:
        """SHA-256 of every table as written, in name order."""
        h = hashlib.sha256()
        for name in sorted(self.tables):
            h.update(name.encode())
            h.update(_csv(self.tables[name]).encode())
        return h.hexdigest()

    def write_zip(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(self.tables):
                zf.writestr(
                    zipfile.ZipInfo(name, _ZIP_EPOCH),
                    _csv(self.tables[name]),
                    compress_type=zipfile.ZIP_DEFLATED,
                )


def history(path: str, current: Feed, count: int) -> list[Feed]:
    """Up to count earlier versions of the feed committed under path, newest
    first, told apart by feed_info.feed_version."""
    try:
        revs = _git("log", "--format=%H", "--", f"{path}/feed_info.txt")
    except subprocess.CalledProcessError as e:
        log.warning("no git history for %s: %s", path, e.stderr.decode().strip())
        return []
    seen = {current.feed_info("feed_version")}
    feeds: list[Feed] = []
    for rev in revs.decode().split():
        if len(feeds) == count:
            break
        info = _git("show", f"{rev}:./{path}/feed_info.txt").decode("utf-8-sig")
        rows = _parse(io.StringIO(info, newline="")).rows
        version = rows[0].get("feed_version", "") if rows else ""
        if version in seen:
            continue
        seen.add(version)
        feeds.append(Feed.read_git(rev, path))
    return feeds
