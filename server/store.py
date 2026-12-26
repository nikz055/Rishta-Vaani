"""Keeps family chats across restarts: one row per family in a small database.

DATABASE_URL picks where: a Postgres address (postgres://... or postgresql://...) on the
live site, or sqlite:///path/to/file.db for local runs and tests. With no DATABASE_URL the
chats live in memory only, as before.

Each family is saved whole. Voices made by text-to-speech are left out, because they can
be made again; what people actually said (their recordings and photos) is kept. Only this
server writes the rows, and it only ever reads back what it wrote.
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import os
import pickle
import sqlite3
import threading
import time

log = logging.getLogger("rishta.store")

SAMPLE_DAYS = 3          # sample families nobody has used for this long are removed


def _fill_defaults(obj) -> None:
    """A family saved by an older version may lack fields added since; give them their defaults."""
    if not dataclasses.is_dataclass(obj) or isinstance(obj, type):
        return
    for f in dataclasses.fields(obj):
        if f.name in obj.__dict__:
            continue
        if f.default is not dataclasses.MISSING:
            obj.__dict__[f.name] = f.default
        elif f.default_factory is not dataclasses.MISSING:   # type: ignore[misc]
            obj.__dict__[f.name] = f.default_factory()        # type: ignore[misc]


def prepare_loaded(fam) -> None:
    """Make a family read back from the database ready to use."""
    _fill_defaults(fam)
    fam.sockets = {}
    for m in fam.members.values():
        _fill_defaults(m)
    for msg in fam.messages:
        _fill_defaults(msg)
        _fill_defaults(msg.result)
        for d in msg.result.deliveries.values():
            _fill_defaults(d)
        if msg.request is not None:
            _fill_defaults(msg.request)


def snapshot(fam) -> bytes:
    """The family as bytes, without live sockets or voices that can be made again."""
    keep = copy.copy(fam)
    keep.sockets = {}
    keep.preps = {}
    keep.bulletins = {k: {**v, "voice": None} for k, v in fam.bulletins.items()}
    keep.questions = {k: {**v, "voices": {}} for k, v in fam.questions.items()}
    msgs = []
    for m in fam.messages:
        c = copy.copy(m)
        c.voices = {}
        msgs.append(c)
    keep.messages = msgs
    return pickle.dumps(keep, protocol=pickle.HIGHEST_PROTOCOL)


class Store:
    """Saves and loads families. Each call opens its own short connection, so a database
    that sleeps between visits (as free Postgres plans do) is simply woken up again."""

    def __init__(self, url: str):
        self.url = url
        self.kind = "postgres" if url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.kind == "sqlite" and not url.startswith("sqlite:///"):
            raise ValueError("DATABASE_URL must start with postgres://, postgresql:// or sqlite:///")
        self._lock = threading.Lock()
        self._init()

    @classmethod
    def from_env(cls) -> "Store | None":
        url = os.getenv("DATABASE_URL", "").strip()
        return cls(url) if url else None

    # ---- connections -------------------------------------------------------------

    def _connect(self):
        if self.kind == "postgres":
            import psycopg   # only needed where Postgres is used
            return psycopg.connect(self.url, autocommit=True, connect_timeout=15)
        path = self.url[len("sqlite:///"):]
        conn = sqlite3.connect(path, timeout=15)
        conn.isolation_level = None   # autocommit
        return conn

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    def _init(self) -> None:
        blob = "BYTEA" if self.kind == "postgres" else "BLOB"
        real = "DOUBLE PRECISION" if self.kind == "postgres" else "REAL"
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(f"""CREATE TABLE IF NOT EXISTS rv_families (
                    id TEXT PRIMARY KEY, sample INTEGER NOT NULL DEFAULT 0,
                    updated {real} NOT NULL, data {blob} NOT NULL)""")
            finally:
                conn.close()

    # ---- the work ----------------------------------------------------------------

    def save_many(self, rows: list[tuple[str, bool, bytes]]) -> None:
        """Write (family id, is sample, snapshot) rows, replacing older copies."""
        if not rows:
            return
        now = time.time()
        sql = self._q("""INSERT INTO rv_families (id, sample, updated, data) VALUES (?, ?, ?, ?)
                         ON CONFLICT (id) DO UPDATE SET sample = excluded.sample,
                         updated = excluded.updated, data = excluded.data""")
        with self._lock:
            conn = self._connect()
            try:
                for fid, sample, data in rows:
                    conn.execute(sql, (fid, int(sample), now, data))
            finally:
                conn.close()

    def delete(self, family_id: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(self._q("DELETE FROM rv_families WHERE id = ?"), (family_id,))
            finally:
                conn.close()

    def load_all(self) -> list:
        """Every saved family, oldest first. Sample families left unused for days are removed."""
        cutoff = time.time() - SAMPLE_DAYS * 86400
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(self._q("DELETE FROM rv_families WHERE sample = 1 AND updated < ?"), (cutoff,))
                rows = conn.execute("SELECT id, data FROM rv_families ORDER BY updated").fetchall()
            finally:
                conn.close()
        out = []
        for fid, data in rows:
            try:
                fam = pickle.loads(bytes(data))
                prepare_loaded(fam)
                out.append(fam)
            except Exception as e:   # one unreadable family must not stop the others
                log.warning("Skipped saved family %s: %s", fid, type(e).__name__)
        return out
