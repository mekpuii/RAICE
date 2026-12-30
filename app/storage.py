"""SQLite storage (single file, WAL). Thread-safe; samples are buffered and flushed in batches."""
from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples(
  ts REAL NOT NULL, machine TEXT NOT NULL, rms_ratio REAL, impact_rate REAL, persist REAL,
  crest REAL, kurt REAL, centroid REAL, ch_ratio REAL, current_a REAL, rms REAL, temp_c REAL, state TEXT);
CREATE INDEX IF NOT EXISTS ix_samples ON samples(machine, ts);
CREATE TABLE IF NOT EXISTS state_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, machine TEXT NOT NULL,
  state TEXT NOT NULL, level TEXT NOT NULL, reason TEXT);
CREATE INDEX IF NOT EXISTS ix_state ON state_log(machine, ts);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, machine TEXT NOT NULL, kind TEXT NOT NULL,
  level TEXT, state TEXT, message TEXT, source TEXT,
  ack_ts REAL, ack_reason TEXT, ack_by TEXT, ack_note TEXT);
CREATE INDEX IF NOT EXISTS ix_events ON events(ts);
CREATE TABLE IF NOT EXISTS weather_log(
  ts REAL NOT NULL, temp_c REAL, humidity REAL, rain_mm REAL, wind_kmh REAL, code INTEGER);
CREATE INDEX IF NOT EXISTS ix_weather ON weather_log(ts);
CREATE TABLE IF NOT EXISTS runtime(
  machine TEXT PRIMARY KEY, run_seconds REAL, screen_reset_ts REAL, screen_run_base REAL);
"""

SAMPLE_COLS = ["ts", "machine", "rms_ratio", "impact_rate", "persist", "crest", "kurt",
               "centroid", "ch_ratio", "current_a", "rms", "temp_c", "state"]


class Storage:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(samples)")}
            if "temp_c" not in cols:      # upgrade a database created before temperature was added
                self.db.execute("ALTER TABLE samples ADD COLUMN temp_c REAL")
            self.db.commit()
        self._buf: list[tuple] = []

    # ---- weather + learned statistics -----------------------------------
    def add_weather(self, ts: float, w: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT INTO weather_log VALUES(?,?,?,?,?,?)",
                            (ts, w.get("temp_c"), w.get("humidity"), w.get("rain_mm"), w.get("wind_kmh"), w.get("code")))
            self.db.commit()

    RUNNING = "('S2','S3','S4','S5','S6')"

    def leak_by_hour(self, machine: str, since: float) -> list[dict]:
        """Share of *running* samples that were leak states (S4/S5), by local hour of day."""
        with self.lock:
            self.flush()
            rows = self.db.execute(
                "SELECT CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER) AS h, "
                f"SUM(state IN ('S4','S5')) AS leak, COUNT(*) AS n FROM samples WHERE machine=? AND ts>=? "
                f"AND state IN {self.RUNNING} GROUP BY h ORDER BY h", (machine, since)).fetchall()
        got = {r["h"]: (r["leak"] or 0, r["n"]) for r in rows}
        return [{"h": h, "leak": got.get(h, (0, 0))[0], "n": got.get(h, (0, 0))[1]} for h in range(24)]

    def leak_by_weather(self, machine: str, since: float, bucket_fn) -> dict[str, dict[str, dict]]:
        """Attribute each weather interval's running samples to weather buckets.

        bucket_fn(row) -> {dimension: bucket_name}. Returns {dimension: {bucket: {leak, n}}}.
        """
        out: dict[str, dict[str, dict]] = {}
        with self.lock:
            self.flush()
            wl = [dict(r) for r in self.db.execute("SELECT * FROM weather_log WHERE ts>=? ORDER BY ts", (since - 3600,))]
            for i, w in enumerate(wl):
                t0 = w["ts"]
                t1 = wl[i + 1]["ts"] if i + 1 < len(wl) else t0 + 900
                t1 = min(t1, t0 + 3600)          # do not stretch one reading across a long gap
                r = self.db.execute(
                    f"SELECT SUM(state IN ('S4','S5')) AS leak, COUNT(*) AS n FROM samples WHERE machine=? AND ts>=? AND ts<? "
                    f"AND ts>=? AND state IN {self.RUNNING}", (machine, t0, t1, since)).fetchone()
                if not r or not r["n"]:
                    continue
                for dim, b in bucket_fn(w).items():
                    d = out.setdefault(dim, {}).setdefault(b, {"leak": 0, "n": 0})
                    d["leak"] += r["leak"] or 0
                    d["n"] += r["n"]
        return out

    def temp_median(self, machine: str, since: float) -> float | None:
        with self.lock:
            self.flush()
            v = [r[0] for r in self.db.execute(
                "SELECT temp_c FROM samples WHERE machine=? AND ts>=? AND temp_c IS NOT NULL ORDER BY temp_c", (machine, since))]
        return v[len(v) // 2] if v else None

    # ---- samples ---------------------------------------------------
    def add_sample(self, ts: float, machine: str, f: dict[str, Any], state: str) -> None:
        row = (ts, machine, *(f.get(k) for k in SAMPLE_COLS[2:-1]), state)
        with self.lock:
            self._buf.append(row)

    def flush(self) -> int:
        with self.lock:
            if not self._buf:
                return 0
            rows, self._buf = self._buf, []
            self.db.executemany(
                f"INSERT INTO samples({','.join(SAMPLE_COLS)}) VALUES({','.join('?' * len(SAMPLE_COLS))})", rows)
            self.db.commit()
            return len(rows)

    def history(self, machine: str, since: float, until: float | None = None, limit: int = 5000) -> list[dict]:
        with self.lock:
            self.flush()
            q = "SELECT * FROM samples WHERE machine=? AND ts>=?"
            args: list[Any] = [machine, since]
            if until:
                q += " AND ts<=?"
                args.append(until)
            q += " ORDER BY ts DESC LIMIT ?"
            args.append(limit)
            rows = [dict(r) for r in self.db.execute(q, args)]
        rows.reverse()
        return rows

    def export_samples(self, machine: str | None, since: float, until: float) -> Iterator[str]:
        """Yield CSV text in chunks (for ML training exports)."""
        with self.lock:
            self.flush()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(SAMPLE_COLS)
        yield buf.getvalue()
        q = "SELECT " + ",".join(SAMPLE_COLS) + " FROM samples WHERE ts>=? AND ts<=?"
        args: list[Any] = [since, until]
        if machine:
            q += " AND machine=?"
            args.append(machine)
        q += " ORDER BY ts"
        with self.lock:
            cur = self.db.execute(q, args)
            while True:
                rows = cur.fetchmany(2000)
                if not rows:
                    break
                buf = io.StringIO()
                w = csv.writer(buf)
                for r in rows:
                    w.writerow(list(r))
                yield buf.getvalue()

    # ---- state log -------------------------------------------------
    def add_state(self, ts: float, machine: str, state: str, level: str, reason: str) -> None:
        with self.lock:
            self.db.execute("INSERT INTO state_log(ts,machine,state,level,reason) VALUES(?,?,?,?,?)",
                            (ts, machine, state, level, reason))
            self.db.commit()

    def state_log(self, machine: str, since: float) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT ts,state,level,reason FROM state_log WHERE machine=? AND ts>=? ORDER BY ts",
                (machine, since))]

    def last_state_before(self, machine: str, ts: float) -> dict | None:
        with self.lock:
            r = self.db.execute(
                "SELECT ts,state,level,reason FROM state_log WHERE machine=? AND ts<? ORDER BY ts DESC LIMIT 1",
                (machine, ts)).fetchone()
        return dict(r) if r else None

    # ---- events ----------------------------------------------------
    def add_event(self, ts: float, machine: str, kind: str, level: str | None, state: str | None,
                  message: str, source: str = "engine") -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO events(ts,machine,kind,level,state,message,source) VALUES(?,?,?,?,?,?,?)",
                (ts, machine, kind, level, state, message, source))
            self.db.commit()
            return int(cur.lastrowid)

    def get_event(self, event_id: int) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return dict(r) if r else None

    def events(self, limit: int = 200, machine: str | None = None, level: str | None = None,
               unacked_only: bool = False, since: float | None = None) -> list[dict]:
        q = "SELECT * FROM events WHERE 1=1"
        args: list[Any] = []
        if machine:
            q += " AND machine=?"
            args.append(machine)
        if level:
            q += " AND level=?"
            args.append(level)
        if unacked_only:
            q += " AND ack_ts IS NULL AND kind IN ('level','fault')"
        if since:
            q += " AND ts>=?"
            args.append(since)
        q += " ORDER BY ts DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            return [dict(r) for r in self.db.execute(q, args)]

    def ack_event(self, event_id: int, reason: str, by: str, note: str, ts: float) -> bool:
        with self.lock:
            cur = self.db.execute(
                "UPDATE events SET ack_ts=?, ack_reason=?, ack_by=?, ack_note=? WHERE id=? AND ack_ts IS NULL",
                (ts, reason, by, note, event_id))
            self.db.commit()
            return cur.rowcount > 0

    def ack_open_for_machine(self, machine: str, reason: str, by: str, note: str, ts: float) -> list[int]:
        with self.lock:
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM events WHERE machine=? AND ack_ts IS NULL AND kind IN ('level','fault') "
                "AND level IN ('L2','L3','LF')", (machine,))]
            if ids:
                self.db.execute(
                    f"UPDATE events SET ack_ts=?, ack_reason=?, ack_by=?, ack_note=? WHERE id IN ({','.join('?' * len(ids))})",
                    (ts, reason, by, note, *ids))
                self.db.commit()
        return ids

    def export_labels(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["event_ts", "machine", "event_level", "event_state", "ack_ts", "ack_reason", "ack_by", "ack_note"])
        with self.lock:
            for r in self.db.execute(
                    "SELECT ts,machine,level,state,ack_ts,ack_reason,ack_by,ack_note FROM events "
                    "WHERE ack_ts IS NOT NULL ORDER BY ts"):
                w.writerow(list(r))
        return buf.getvalue()

    # ---- runtime ---------------------------------------------------
    def save_runtime(self, machine: str, run_seconds: float, screen_reset_ts: float | None, screen_run_base: float) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO runtime(machine,run_seconds,screen_reset_ts,screen_run_base) VALUES(?,?,?,?) "
                "ON CONFLICT(machine) DO UPDATE SET run_seconds=excluded.run_seconds, "
                "screen_reset_ts=excluded.screen_reset_ts, screen_run_base=excluded.screen_run_base",
                (machine, run_seconds, screen_reset_ts, screen_run_base))
            self.db.commit()

    def load_runtime(self) -> dict[str, dict]:
        with self.lock:
            return {r["machine"]: dict(r) for r in self.db.execute("SELECT * FROM runtime")}

    # ---- housekeeping ----------------------------------------------
    def purge(self, retention_days: float) -> int:
        cutoff = time.time() - retention_days * 86400
        with self.lock:
            n = self.db.execute("DELETE FROM samples WHERE ts<?", (cutoff,)).rowcount
            self.db.execute("DELETE FROM state_log WHERE ts<?", (cutoff,))
            self.db.execute("DELETE FROM weather_log WHERE ts<?", (cutoff,))
            self.db.commit()
        return n

    def close(self) -> None:
        with self.lock:
            self.flush()
            self.db.close()
