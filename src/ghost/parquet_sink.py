"""Local Parquet parts in the archive's exact schema: data/live/positions/YYYY-MM-DD/part-HHMMSS-<write_epoch>.parquet."""
import time
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ghost.config import CHICAGO, DATA_DIR
from ghost.feed import POSITIONS_SCHEMA

DEFAULT_ROOT = DATA_DIR / "live" / "positions"


class ParquetSink:
    """Buffers rows and writes one zstd Parquet part per flush (atomic: .tmp then rename)."""

    def __init__(self, root: Path = DEFAULT_ROOT) -> None:
        self.root = Path(root)
        self._rows: list[dict] = []

    def add(self, rows: list[dict]) -> None:
        self._rows.extend(rows)

    def flush(self, part_start: int) -> Path | None:
        """Write buffered rows to a part named by part_start's Chicago date and time; None if nothing buffered.
        The write epoch in the name keeps a restart within the same 10 minutes from overwriting a part."""
        if not self._rows:
            return None
        t = datetime.fromtimestamp(part_start, CHICAGO)
        path = self.root / t.strftime("%Y-%m-%d") / f"part-{t.strftime('%H%M%S')}-{int(time.time())}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pylist(
            [{name: r.get(name) for name in POSITIONS_SCHEMA.names} for r in self._rows], schema=POSITIONS_SCHEMA
        )
        tmp = path.with_suffix(".tmp")
        pq.write_table(table, tmp, compression="zstd")
        tmp.rename(path)
        self._rows.clear()
        return path
