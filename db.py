"""SQLite schema + helpers."""
import sqlite3, time
from contextlib import contextmanager
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS content (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,              -- 'movie' | 'series' | 'live'
  title TEXT NOT NULL,
  title_norm TEXT NOT NULL,
  year INTEGER,
  group_title TEXT,
  -- TMDB
  tmdb_id INTEGER,
  tmdb_title TEXT,
  tmdb_title_norm TEXT,
  poster_url TEXT,
  backdrop_url TEXT,
  overview TEXT,
  rating REAL,
  genres TEXT,
  runtime INTEGER,
  tmdb_enriched INTEGER DEFAULT 0,
  -- stream (movie/live)
  stream_id INTEGER,
  stream_url TEXT
);

CREATE INDEX IF NOT EXISTS idx_content_kind ON content(kind);
CREATE INDEX IF NOT EXISTS idx_content_title_norm ON content(title_norm);
CREATE INDEX IF NOT EXISTS idx_content_group ON content(group_title);
CREATE INDEX IF NOT EXISTS idx_content_year ON content(year);

CREATE TABLE IF NOT EXISTS episodes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  content_id INTEGER NOT NULL,
  season INTEGER,
  episode INTEGER,
  title TEXT,
  stream_id INTEGER NOT NULL,
  stream_url TEXT NOT NULL,
  FOREIGN KEY(content_id) REFERENCES content(id) ON DELETE CASCADE,
  UNIQUE(content_id, season, episode)
);
CREATE INDEX IF NOT EXISTS idx_episodes_content ON episodes(content_id);

CREATE TABLE IF NOT EXISTS watch_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  content_id INTEGER NOT NULL,
  episode_id INTEGER,
  position REAL NOT NULL,
  duration REAL,
  last_watched INTEGER NOT NULL,
  completed INTEGER DEFAULT 0,
  FOREIGN KEY(content_id) REFERENCES content(id) ON DELETE CASCADE,
  FOREIGN KEY(episode_id) REFERENCES episodes(id) ON DELETE CASCADE,
  UNIQUE(content_id, episode_id)
);
CREATE INDEX IF NOT EXISTS idx_watch_last ON watch_history(last_watched DESC);

CREATE TABLE IF NOT EXISTS favorites (
  content_id INTEGER PRIMARY KEY,
  added_at INTEGER NOT NULL,
  FOREIGN KEY(content_id) REFERENCES content(id) ON DELETE CASCADE
);
"""


def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_schema():
    with db() as c:
        c.executescript(SCHEMA)
    migrate()


def migrate():
    """Migrations idempotentes pra DBs criados antes de mudancas de schema."""
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(content)").fetchall()}
        if "tmdb_title_norm" not in cols:
            c.execute("ALTER TABLE content ADD COLUMN tmdb_title_norm TEXT")
            c.execute("CREATE INDEX IF NOT EXISTS idx_content_tmdb_title_norm ON content(tmdb_title_norm)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_content_stream_id ON content(stream_id)")

        # Backfill: popula tmdb_title_norm onde ainda esta NULL mas ja tem tmdb_title.
        from ingest import normalize
        rows = c.execute(
            "SELECT id, tmdb_title FROM content "
            "WHERE tmdb_title IS NOT NULL AND tmdb_title != '' AND tmdb_title_norm IS NULL"
        ).fetchall()
        if rows:
            c.executemany(
                "UPDATE content SET tmdb_title_norm=? WHERE id=?",
                [(normalize(r["tmdb_title"]), r["id"]) for r in rows],
            )
            print(f"[migrate] backfill tmdb_title_norm em {len(rows)} rows")


def stats():
    with db() as c:
        movies = c.execute("SELECT COUNT(*) FROM content WHERE kind='movie'").fetchone()[0]
        series = c.execute("SELECT COUNT(*) FROM content WHERE kind='series'").fetchone()[0]
        live = c.execute("SELECT COUNT(*) FROM content WHERE kind='live'").fetchone()[0]
        episodes = c.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        enriched = c.execute("SELECT COUNT(*) FROM content WHERE tmdb_enriched=1").fetchone()[0]
        return {"movies": movies, "series": series, "live": live,
                "episodes": episodes, "tmdb_enriched": enriched}


if __name__ == "__main__":
    init_schema()
    print("Schema init OK. Stats:", stats())
