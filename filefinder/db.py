import sqlite3
import time

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY,
  path TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  ext TEXT,
  folder TEXT,
  root TEXT,
  source TEXT,
  size INTEGER,
  mtime REAL,
  hash TEXT,
  version INTEGER DEFAULT 1,
  family TEXT,
  last_opened REAL DEFAULT 0,
  recent REAL DEFAULT 0,
  deleted INTEGER DEFAULT 0,
  kind TEXT DEFAULT 'file'       -- file | folder
);
CREATE INDEX IF NOT EXISTS files_mtime ON files(mtime);
CREATE INDEX IF NOT EXISTS files_recent ON files(recent);
CREATE INDEX IF NOT EXISTS files_scan ON files(mtime, name, folder, ext, deleted);  -- lets name/folder filters run without touching table rows
CREATE INDEX IF NOT EXISTS files_family ON files(family, ext);
CREATE INDEX IF NOT EXISTS files_root ON files(root);
CREATE TABLE IF NOT EXISTS versions(
  id INTEGER PRIMARY KEY,
  file_id INTEGER NOT NULL,
  version INTEGER NOT NULL,
  mtime REAL,
  size INTEGER,
  hash TEXT,
  seen REAL
);
CREATE INDEX IF NOT EXISTS versions_file ON versions(file_id);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""

NOTES_SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,            -- note | secret | clip
  title TEXT,
  body TEXT,                     -- NULL for secrets
  body_enc BLOB,                 -- encrypted body for secrets
  tags TEXT DEFAULT '',
  source_app TEXT DEFAULT '',
  created REAL,
  updated REAL,
  expires REAL                   -- NULL = keep forever
);
CREATE INDEX IF NOT EXISTS items_updated ON items(updated);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def init_index(conn: sqlite3.Connection) -> bool:
    """Create tables. Returns True if the fast trigram name index is available."""
    conn.executescript(INDEX_SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(files)")}
    if "kind" not in cols:  # index.db made by 0.1.3 or older: every row there is a file
        conn.execute("ALTER TABLE files ADD COLUMN kind TEXT DEFAULT 'file'")
    conn.execute("CREATE INDEX IF NOT EXISTS files_kind ON files(kind, deleted, mtime)")
    trigram = True
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS name_idx USING fts5(name, folder, tokenize='trigram')")
    except sqlite3.OperationalError:
        trigram = False
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS body_idx USING fts5(body, tokenize='unicode61 remove_diacritics 2', prefix='2 3')"
    )
    set_meta(conn, "trigram", "1" if trigram else "0")
    conn.commit()
    return trigram


def init_notes(conn: sqlite3.Connection) -> None:
    conn.executescript(NOTES_SCHEMA)
    conn.commit()


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def now() -> float:
    return time.time()
