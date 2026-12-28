"""Optional local retention for explicitly selected organ signals."""
from contextlib import closing
import logging
import os
import shutil
import sqlite3
import time

from hippocampus import Hippocampus, Sample


log = logging.getLogger(__name__)


class SQLiteHistory(Hippocampus):
    def __init__(self, path, allowed, seconds, max_bytes):
        super().__init__()
        self.path = path
        self.allowed = allowed
        self.disk_seconds = seconds
        self.disk_budget = max_bytes
        self.error = None
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            path.chmod(0o600)
            with closing(self._connect()) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS samples (
                    id TEXT PRIMARY KEY, organ TEXT, signal TEXT, binding TEXT,
                    received REAL, data BLOB)""")
                db.execute("CREATE INDEX IF NOT EXISTS samples_received ON samples(received)")
                self._prune_disk(db)
        except (OSError, sqlite3.Error) as error:
            self._failed(error)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=0.25)

    def _failed(self, error):
        self.error = type(error).__name__
        log.warning("海马体 SQLite 操作失败，设备采集继续运行", exc_info=True)

    def _prune_disk(self, db):
        db.execute("DELETE FROM samples WHERE received <= ?", (time.time() - self.disk_seconds,))
        db.execute("""DELETE FROM samples WHERE id IN (
            SELECT id FROM (
                SELECT id, SUM(length(data)) OVER (ORDER BY received DESC, rowid DESC) AS used
                FROM samples
            ) WHERE used > ?
        )""", (self.disk_budget,))

    def save(self, organ_id, signal, binding, data):
        sample = super().save(organ_id, signal, binding, data)
        if (organ_id, signal) not in self.allowed or len(data) > self.disk_budget:
            return sample
        try:
            with closing(self._connect()) as db, db:
                db.execute("INSERT INTO samples VALUES (?, ?, ?, ?, ?, ?)",
                           (sample.sample_id, organ_id, signal, binding, sample.received, data))
                self._prune_disk(db)
            self.error = None
        except (OSError, sqlite3.Error) as error:
            self._failed(error)
        return sample

    def history(self, organ_id, signal, since, until, limit, offset):
        memory = super().history(organ_id, signal, since, until, limit + offset, 0)
        if (organ_id, signal) not in self.allowed:
            return memory[offset:offset + limit]
        try:
            with closing(self._connect()) as db:
                wall, mono, now = self._clock.read()
                rows = db.execute("""SELECT id, received, length(data) FROM samples
                    WHERE organ=? AND signal=? AND received>? AND received BETWEEN ? AND ?
                    ORDER BY received DESC, rowid DESC LIMIT ?""",
                    (organ_id, signal, now - self.disk_seconds, since, min(wall, until),
                     limit + offset)).fetchall()
            combined = {item["sample_id"]: item for item in memory}
            for key, received, size in rows:
                if key not in combined:
                    sample = self._restore(key, organ_id, signal, "", received, b"", wall, mono)
                    combined[key] = {**sample.metadata(now=now), "bytes": size}
            return sorted(combined.values(), key=lambda item: item["received_at"],
                          reverse=True)[offset:offset + limit]
        except (OSError, sqlite3.Error) as error:
            self._failed(error)
            return memory[offset:offset + limit]

    def _restore(self, key, organ, signal, binding, received, data, wall, mono):
        # Disk rows have UTC timestamps only. Keep their age conservative if
        # the wall clock has gone backwards since this history was opened.
        return Sample(key, organ, signal, binding, received, mono - max(0, wall - received),
                      data, self._clock, received)

    def get(self, sample_id):
        sample = super().get(sample_id)
        if sample:
            return sample
        try:
            with closing(self._connect()) as db:
                wall, mono, now = self._clock.read()
                row = db.execute("SELECT * FROM samples WHERE id=? AND received>? AND received<=?",
                                 (sample_id, now - self.disk_seconds, wall)).fetchone()
            if row and (row[1], row[2]) in self.allowed:
                return self._restore(*row, wall, mono)
        except (OSError, sqlite3.Error) as error:
            self._failed(error)
        return None

    def usage(self):
        result = {"mode": "sqlite", "memory": super().usage(), "max_bytes": self.disk_budget,
                  "retention_seconds": self.disk_seconds}
        try:
            # Looking at the map must not delete expired samples or recreate a missing DB.
            uri = self.path.absolute().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
                wall, _, now = self._clock.read()
                rows = db.execute("""SELECT organ, signal, count(*), sum(length(data))
                    FROM samples WHERE received>? AND received<=? GROUP BY organ, signal""",
                    (now - self.disk_seconds, wall)).fetchall()
            rows = [row for row in rows if row[:2] in self.allowed]
            result["signals"] = [{"organ_id": organ, "signal": signal, "entries": entries, "bytes": size}
                                 for organ, signal, entries, size in rows]
            result["bytes"] = sum(row[3] for row in rows)
            result["disk_bytes"] = sum(p.stat().st_size for p in
                                       (self.path, self.path.with_name(self.path.name + "-journal")) if p.exists())
            result["disk_free_bytes"] = shutil.disk_usage(self.path.parent).free
        except (OSError, sqlite3.Error) as error:
            self._failed(error)
        result["error"] = self.error
        return result
