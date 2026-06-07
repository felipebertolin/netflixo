"""
Re-ingest da lista M3U preservando enriquecimento TMDB e watch_history.

Fluxo:
  1. Snapshot: dump do TMDB data e do historico, indexado por chaves estaveis
     (kind, title_norm, year[, season, episode]) em vez de ids autoincrement.
  2. Parse destrutivo do M3U novo (reutiliza ingest.parse_m3u).
  3. Restore: re-aplica TMDB nos matches por chave e reinserte o historico
     mapeando pros novos ids. Items que nao acharam match ficam sem TMDB
     e entram na fila do enrich normal.
  4. enrich_all() pra pegar so o que nao foi restaurado.

Uso: python reingest.py
"""
import sys
from db import db, init_schema, stats
from ingest import parse_m3u, enrich_all

sys.stdout.reconfigure(encoding="utf-8")


def snapshot():
    with db() as c:
        tmdb_rows = c.execute("""
            SELECT kind, title_norm, year, tmdb_id, tmdb_title, poster_url,
                   backdrop_url, overview, rating, genres
            FROM content
            WHERE tmdb_enriched = 1 AND tmdb_id IS NOT NULL
        """).fetchall()
        tmdb_cache = {}
        for r in tmdb_rows:
            key = (r["kind"], r["title_norm"], r["year"])
            tmdb_cache[key] = dict(r)

        hist_rows = c.execute("""
            SELECT w.position, w.duration, w.last_watched, w.completed,
                   c.kind, c.title_norm, c.year,
                   e.season, e.episode
            FROM watch_history w
            JOIN content c ON c.id = w.content_id
            LEFT JOIN episodes e ON e.id = w.episode_id
        """).fetchall()
        history = [dict(r) for r in hist_rows]
    return tmdb_cache, history


def restore(tmdb_cache, history):
    with db() as c:
        restored_tmdb = 0
        for (kind, tn, year), v in tmdb_cache.items():
            upd = c.execute("""
                UPDATE content SET
                  tmdb_id=?, tmdb_title=?, poster_url=?, backdrop_url=?,
                  overview=?, rating=?, genres=?, tmdb_enriched=1
                WHERE kind=? AND title_norm=? AND year IS ?
            """, (v["tmdb_id"], v["tmdb_title"], v["poster_url"], v["backdrop_url"],
                  v["overview"], v["rating"], v["genres"], kind, tn, year))
            restored_tmdb += upd.rowcount
        print(f"[restore] TMDB: {restored_tmdb}/{len(tmdb_cache)} restaurados")

        restored_hist = 0
        for h in history:
            row = c.execute("""
                SELECT id FROM content WHERE kind=? AND title_norm=? AND year IS ?
            """, (h["kind"], h["title_norm"], h["year"])).fetchone()
            if not row:
                continue
            new_cid = row["id"]
            new_eid = None
            if h["season"] is not None and h["episode"] is not None:
                er = c.execute("""
                    SELECT id FROM episodes
                    WHERE content_id=? AND season=? AND episode=?
                """, (new_cid, h["season"], h["episode"])).fetchone()
                if not er:
                    continue
                new_eid = er["id"]
            c.execute("""
                INSERT INTO watch_history(content_id, episode_id, position, duration,
                                          last_watched, completed)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (new_cid, new_eid, h["position"], h["duration"],
                  h["last_watched"], h["completed"]))
            restored_hist += 1
        print(f"[restore] history: {restored_hist}/{len(history)} restaurados")


if __name__ == "__main__":
    init_schema()
    print("[reingest] stats antes:", stats())
    print("[reingest] snapshot TMDB + history...")
    tmdb_cache, history = snapshot()
    print(f"  TMDB entries: {len(tmdb_cache)}  history entries: {len(history)}")

    print("[reingest] parse M3U (destrutivo)...")
    parse_m3u()

    print("[reingest] restore...")
    restore(tmdb_cache, history)

    print("[reingest] stats depois do restore:", stats())
    print("[reingest] enriquecendo items novos...")
    enrich_all()

    print("[reingest] stats final:", stats())
