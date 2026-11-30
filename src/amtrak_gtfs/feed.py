"""A GTFS feed held as text tables, read from a directory and written to a zip."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# Fixed timestamp for zip entries so identical tables give an identical zip.
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


@dataclass
class Table:
    columns: list[str]
    rows: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Feed:
    tables: dict[str, Table]

    @classmethod
    def read_dir(cls, path: Path) -> Feed:
        tables: dict[str, Table] = {}
        for txt in sorted(path.glob("*.txt")):
            with txt.open(newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                columns = [c.strip() for c in reader.fieldnames or []]
                rows = [
                    {
                        c: (v or "").strip()
                        for c, v in zip(columns, row.values(), strict=False)
                    }
                    for row in reader
                ]
            tables[txt.name] = Table(columns, rows)
        return cls(tables)

    def write_zip(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(self.tables):
                table = self.tables[name]
                buf = io.StringIO()
                writer = csv.DictWriter(
                    buf, table.columns, lineterminator="\n", extrasaction="ignore"
                )
                writer.writeheader()
                writer.writerows(table.rows)
                zf.writestr(
                    zipfile.ZipInfo(name, _ZIP_EPOCH),
                    buf.getvalue(),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
