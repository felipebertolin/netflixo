"""
Server da Minha Netflix.

Rotas:
  GET  /                           -> index.html
  GET  /detail?id=X                -> detail.html
  GET  /player?id=X&episode=Y      -> player.html
  GET  /static/*                   -> arquivos estaticos
  GET  /api/list                   -> lista conteudo
  GET  /api/content/<id>           -> detalhes + episodios
  GET  /api/groups?kind=movie      -> lista grupos distintos
  GET  /api/resolve                -> resolve URL de stream (302 -> final_url)
  GET  /api/history                -> continue assistindo
  POST /api/history                -> salva posicao
  GET  /proxy?url=<encoded>        -> proxy de stream com CORS

Uso:
    python server.py
"""
import http.server, socketserver, json, urllib.parse, urllib.request
import urllib.error, time, sys, traceback, os, base64, hmac
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from config import PORT, HOST, STATIC_DIR, IPTV_UA, DATA_DIR, REMOTE_SUBTITLES_URL
import config as _config

# -- Protecao por senha (HTTP Basic Auth) --
# Ligada automaticamente se houver senha definida em config.py (ACCESS_PASSWORD)
# ou na variavel de ambiente ACCESS_PASSWORD (util ao hospedar online).
# Vazio = sem protecao (uso local).
ACCESS_USER = os.environ.get("ACCESS_USER") or getattr(_config, "ACCESS_USER", "") or "admin"
ACCESS_PASSWORD = os.environ.get("ACCESS_PASSWORD") or getattr(_config, "ACCESS_PASSWORD", "")
from db import db, init_schema
from ingest import normalize
from stream_resolver import resolve

SUBTITLES_DIR = DATA_DIR / "subtitles"


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def row_to_dict(row):
    if row is None: return None
    return {k: row[k] for k in row.keys()}


def send_json(handler, data, status=200):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_body_json(handler):
    length = int(handler.headers.get("Content-Length", 0))
    if length == 0: return {}
    raw = handler.rfile.read(length)
    try: return json.loads(raw)
    except: return {}


# -----------------------------------------------------------------------------
# API handlers
# -----------------------------------------------------------------------------

def api_list(h, qs):
    kind = qs.get("kind", ["movie"])[0]
    if kind not in ("movie", "series", "live", "all"):
        return send_json(h, {"error": "bad kind"}, 400)

    q_raw = qs.get("q", [""])[0].strip()
    q = normalize(q_raw) if q_raw else ""
    group = qs.get("group", [""])[0]
    limit = min(int(qs.get("limit", ["60"])[0]), 200)
    offset = int(qs.get("offset", ["0"])[0])
    order = qs.get("order", ["rating"])[0]  # rating|title|year

    genre = qs.get("genre", [""])[0]
    group_like = qs.get("group_like", [""])[0]

    where = []
    params = []
    if q:
        like = f"%{q}%"
        if q_raw.isdigit():
            where.append("(c.title_norm LIKE ? OR c.tmdb_title_norm LIKE ? OR c.stream_id = ?)")
            params.extend([like, like, int(q_raw)])
        else:
            where.append("(c.title_norm LIKE ? OR c.tmdb_title_norm LIKE ?)")
            params.extend([like, like])
    if group:
        where.append("c.group_title = ?")
        params.append(group)
    if group_like:
        where.append("c.group_title LIKE ?")
        params.append(f"%{group_like}%")
    if genre:
        # genres e JSON array string tipo "[28, 12, 878]". Normaliza pra ",28,12,878,"
        # e busca por ",N," (bordas evitam casar 28 com 128/280/etc).
        where.append(
            "(',' || REPLACE(REPLACE(REPLACE(c.genres, '[', ''), ']', ''), ' ', '') || ',') LIKE ?"
        )
        params.append(f"%,{int(genre)},%")
    if kind != "all":
        where.append("c.kind = ?")
        params.append(kind)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    order_sql = {
        "rating": "COALESCE(c.rating, 0) DESC, c.year DESC, c.title ASC",
        "title":  "c.title ASC",
        "year":   "COALESCE(c.year, 0) DESC, c.title ASC",
    }.get(order, "COALESCE(c.rating, 0) DESC")

    # Dedupe: filmes/series com mesmo tmdb_id (SD + 4K + etc) colapsam num card.
    # Sem tmdb_id, agrupa por (kind, title_norm, year). Live fica de fora da
    # dedupe (canais com mesmo nome sao legitimos).
    if kind == "live":
        join_sql, join_params = "", []
    else:
        # Particao inclui 'kind' pra nao colapsar movie+series com mesmo tmdb_id.
        cte_where = "" if kind == "all" else "WHERE kind = ?"
        cte_params = [] if kind == "all" else [kind]
        join_sql = f"""
          JOIN (
            SELECT id FROM (
              SELECT id, ROW_NUMBER() OVER (
                PARTITION BY kind || ':' || CASE
                  WHEN kind = 'live' THEN 'l:' || id
                  WHEN tmdb_id IS NOT NULL THEN 't:' || tmdb_id
                  ELSE 'n:' || title_norm || ':' || COALESCE(year, 0)
                END
                ORDER BY LENGTH(title) ASC, id ASC
              ) rn
              FROM content {cte_where}
            ) WHERE rn = 1
          ) dd ON dd.id = c.id
        """
        join_params = cte_params

    sql = f"""SELECT c.id, c.kind, c.title, c.tmdb_title, c.year, c.group_title,
                     c.poster_url, c.backdrop_url, c.rating, c.overview, c.stream_id,
                     EXISTS(SELECT 1 FROM watch_history wh
                            WHERE wh.content_id = c.id AND wh.completed = 1) AS completed,
                     EXISTS(SELECT 1 FROM favorites f
                            WHERE f.content_id = c.id) AS favorited
              FROM content c {join_sql}
              {where_sql}
              ORDER BY {order_sql} LIMIT ? OFFSET ?"""
    count_sql = f"""SELECT COUNT(*) FROM content c {join_sql} {where_sql}"""

    with db() as c:
        rows = [row_to_dict(r) for r in c.execute(sql, (*join_params, *params, limit, offset)).fetchall()]
        total = c.execute(count_sql, (*join_params, *params)).fetchone()[0]

    send_json(h, {"items": rows, "total": total, "limit": limit, "offset": offset})


def api_content_detail(h, content_id):
    with db() as c:
        row = c.execute("SELECT * FROM content WHERE id=?", (content_id,)).fetchone()
        if not row:
            return send_json(h, {"error": "not found"}, 404)
        item = row_to_dict(row)
        episodes = []
        if item["kind"] == "series":
            rows = c.execute("""
                SELECT id, season, episode, title, stream_id
                FROM episodes WHERE content_id=?
                ORDER BY season, episode
            """, (content_id,)).fetchall()
            episodes = [row_to_dict(r) for r in rows]

        # versions: outras rows do mesmo filme (SD, 4K, etc) que foram dedupadas
        # na listagem. Matches por tmdb_id quando existe, senao por (title_norm, year).
        versions = []
        if item["kind"] == "movie":
            if item["tmdb_id"]:
                vrows = c.execute("""
                    SELECT id, title, stream_id, group_title
                    FROM content WHERE kind='movie' AND tmdb_id = ?
                    ORDER BY LENGTH(title) ASC, id ASC
                """, (item["tmdb_id"],)).fetchall()
            else:
                vrows = c.execute("""
                    SELECT id, title, stream_id, group_title
                    FROM content WHERE kind='movie' AND tmdb_id IS NULL
                      AND title_norm = ? AND COALESCE(year, -1) = COALESCE(?, -1)
                    ORDER BY LENGTH(title) ASC, id ASC
                """, (item["title_norm"], item["year"])).fetchall()
            versions = [row_to_dict(r) for r in vrows]

        history = c.execute("""
            SELECT episode_id, position, duration, last_watched, completed
            FROM watch_history WHERE content_id=?
        """, (content_id,)).fetchall()
        item["episodes"] = episodes
        item["versions"] = versions
        item["history"] = [row_to_dict(r) for r in history]
    send_json(h, item)


def api_groups(h, qs):
    kind = qs.get("kind", ["movie"])[0]
    with db() as c:
        rows = c.execute("""
            SELECT group_title, COUNT(*) as n FROM content
            WHERE kind=? AND group_title IS NOT NULL AND group_title != ''
            GROUP BY group_title ORDER BY n DESC
        """, (kind,)).fetchall()
    send_json(h, [{"group": r["group_title"], "count": r["n"]} for r in rows])


def api_resolve(h, qs):
    """
    /api/resolve?content_id=X               -> resolve filme/live
    /api/resolve?episode_id=Y                -> resolve episodio de serie
    """
    content_id = qs.get("content_id", [""])[0]
    episode_id = qs.get("episode_id", [""])[0]

    kind = None; sid = None
    with db() as c:
        if episode_id:
            row = c.execute("""
                SELECT e.stream_id, c.kind
                FROM episodes e JOIN content c ON c.id = e.content_id
                WHERE e.id=?
            """, (episode_id,)).fetchone()
            if row: kind, sid = row["kind"], row["stream_id"]
        elif content_id:
            row = c.execute("SELECT kind, stream_id FROM content WHERE id=?",
                            (content_id,)).fetchone()
            if row: kind, sid = row["kind"], row["stream_id"]

    if not kind or not sid:
        return send_json(h, {"error": "content/episode not found"}, 404)

    r = resolve(kind, sid)
    send_json(h, {
        "final_url": r["final_url"],
        "panel_status": r["panel_status"],
        "error": r["error"],
        "elapsed_ms": int(r["elapsed"] * 1000),
        "kind": kind,
        "stream_id": sid,
    })


def api_history_get(h, qs):
    """Continue assistindo — mais recentes primeiro, nao-completados, sem duplicatas."""
    limit = min(int(qs.get("limit", ["20"])[0]), 50)
    with db() as c:
        rows = c.execute("""
            SELECT w.content_id, w.episode_id, w.position, w.duration, w.last_watched,
                   w.completed,
                   c.title, c.kind, c.poster_url, c.backdrop_url, c.rating, c.year,
                   e.season, e.episode, e.title as ep_title
            FROM watch_history w
            JOIN content c ON c.id = w.content_id
            LEFT JOIN episodes e ON e.id = w.episode_id
            WHERE w.completed = 0
              AND w.id IN (
                SELECT MAX(id) FROM watch_history
                 WHERE completed = 0
                 GROUP BY content_id, COALESCE(episode_id, -1)
              )
            ORDER BY w.last_watched DESC
            LIMIT ?
        """, (limit,)).fetchall()
    send_json(h, [row_to_dict(r) for r in rows])


def api_history_post(h):
    data = read_body_json(h)
    cid = data.get("content_id")
    eid = data.get("episode_id")
    pos = float(data.get("position", 0))
    dur = float(data.get("duration", 0))
    if not cid:
        return send_json(h, {"error": "content_id required"}, 400)
    completed = 1 if (dur > 0 and pos / dur > 0.92) else 0
    now = int(time.time())
    # Upsert manual: SQLite UNIQUE nao enxerga NULL como igual a NULL, entao
    # o ON CONFLICT(content_id, episode_id) nao dispara pra filmes (episode_id=NULL)
    # e criava linha nova a cada save. "IS ?" com parametro None vira "IS NULL".
    with db() as c:
        upd = c.execute("""
            UPDATE watch_history
               SET position=?, duration=?, last_watched=?, completed=?
             WHERE content_id=? AND episode_id IS ?
        """, (pos, dur, now, completed, cid, eid))
        if upd.rowcount == 0:
            c.execute("""
                INSERT INTO watch_history(content_id, episode_id, position, duration, last_watched, completed)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (cid, eid, pos, dur, now, completed))
    send_json(h, {"ok": True, "completed": completed})


def api_stats(h):
    from db import stats
    send_json(h, stats())


def api_config(h):
    """Config que o front precisa conhecer (URLs externas, etc)."""
    send_json(h, {"remote_subtitles_url": REMOTE_SUBTITLES_URL or ""})


# -----------------------------------------------------------------------------
# Rows da home (carrosseis estilo Netflix)
# -----------------------------------------------------------------------------

ROW_LIMIT = 14  # itens por carrossel
RECO_SEED_GENRES = 3  # quantos generos do seed contam pro match
RECO_POOL = 300       # candidatos buscados antes de ranquear em Python


def _jaccard(a, b):
    """Overlap entre dois sets de genre IDs. 0..1."""
    A, B = set(a), set(b)
    u = len(A | B)
    return len(A & B) / u if u else 0.0


def _recommend_by_genres(conn, kind, seed_id, seed_genres):
    """Busca candidatos do mesmo kind que tem pelo menos 1 genero em comum com
    o seed, e ranqueia por Jaccard do overlap (desempate: rating). Aplica
    dedupe igual ao /api/list (SD+4K colapsam)."""
    if not seed_genres:
        return []

    import json as _json
    like_parts, params_like = [], []
    for g in seed_genres:
        like_parts.append(
            "(',' || REPLACE(REPLACE(REPLACE(c.genres, '[', ''), ']', ''), ' ', '') || ',') LIKE ?"
        )
        params_like.append(f"%,{int(g)},%")
    genre_where = " AND (" + " OR ".join(like_parts) + ")"

    cte = """
      JOIN (
        SELECT id FROM (
          SELECT id, ROW_NUMBER() OVER (
            PARTITION BY kind || ':' || CASE
              WHEN tmdb_id IS NOT NULL THEN 't:' || tmdb_id
              ELSE 'n:' || title_norm || ':' || COALESCE(year, 0)
            END
            ORDER BY LENGTH(title) ASC, id ASC
          ) rn FROM content WHERE kind = ?
        ) WHERE rn = 1
      ) dd ON dd.id = c.id
    """
    sql = f"""
      SELECT c.id, c.kind, c.title, c.tmdb_title, c.year, c.group_title,
             c.poster_url, c.backdrop_url, c.rating, c.stream_id, c.genres
      FROM content c {cte}
      WHERE c.kind = ? AND c.id != ? AND c.genres IS NOT NULL AND c.genres != '[]'
            {genre_where}
      LIMIT ?
    """
    rows = conn.execute(sql, (kind, kind, seed_id, *params_like, RECO_POOL)).fetchall()

    scored = []
    for r in rows:
        try:
            cg = _json.loads(r["genres"] or "[]")
        except Exception:
            cg = []
        s = _jaccard(seed_genres, cg)
        if s > 0:
            scored.append((s, r["rating"] or 0, r))
    # score DESC, rating DESC
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [row_to_dict(r) for _, _, r in scored[:ROW_LIMIT]]

# rows por genero TMDB (id + nome visivel)
MOVIE_GENRE_ROWS = [
    (28,    "Ação"),
    (12,    "Aventura"),
    (35,    "Comédia"),
    (27,    "Terror"),
    (878,   "Ficção Científica"),
    (18,    "Drama"),
    (10749, "Romance"),
    (53,    "Suspense"),
    (16,    "Animação"),
    (10751, "Família"),
    (99,    "Documentário"),
]
SERIES_GENRE_ROWS = [
    (10759, "Ação & Aventura"),
    (35,    "Comédia"),
    (18,    "Drama"),
    (80,    "Crime"),
    (10765, "Ficção Científica & Fantasia"),
    (9648,  "Mistério"),
    (16,    "Animação"),
    (10751, "Família"),
]
# canais ao vivo: pseudo-categorias por substring no group_title
LIVE_GROUP_ROWS = [
    ("Esportes",   ["esport", "futebol"]),
    ("Notícias",   ["notici", "jornal", "news"]),
    ("Filmes",     ["filme"]),
    ("Infantil",   ["infantil", "kids", "crianc"]),
    ("Novelas",    ["novela"]),
    ("Música",     ["music"]),
    ("Documentários", ["documenta"]),
]


def _fetch_row(conn, kind, where_extra, params_extra, order="rating"):
    """SQL unico com dedupe igual ao /api/list, N itens."""
    order_sql = {
        "rating": "COALESCE(c.rating, 0) DESC, c.year DESC, c.title ASC",
        "year":   "COALESCE(c.year, 0) DESC, c.title ASC",
    }.get(order, "COALESCE(c.rating, 0) DESC")

    if kind == "live":
        join_sql = ""
        join_params = []
    else:
        join_sql = """
          JOIN (
            SELECT id FROM (
              SELECT id, ROW_NUMBER() OVER (
                PARTITION BY kind || ':' || CASE
                  WHEN tmdb_id IS NOT NULL THEN 't:' || tmdb_id
                  ELSE 'n:' || title_norm || ':' || COALESCE(year, 0)
                END
                ORDER BY LENGTH(title) ASC, id ASC
              ) rn FROM content WHERE kind = ?
            ) WHERE rn = 1
          ) dd ON dd.id = c.id
        """
        join_params = [kind]

    sql = f"""
      SELECT c.id, c.kind, c.title, c.tmdb_title, c.year, c.group_title,
             c.poster_url, c.backdrop_url, c.rating, c.stream_id
      FROM content c {join_sql}
      WHERE c.kind = ? {where_extra}
      ORDER BY {order_sql}
      LIMIT ?
    """
    rows = conn.execute(sql, (*join_params, kind, *params_extra, ROW_LIMIT)).fetchall()
    return [row_to_dict(r) for r in rows]


def api_rows(h, qs):
    kind = qs.get("kind", ["movie"])[0]
    if kind not in ("movie", "series", "live"):
        return send_json(h, {"error": "bad kind"}, 400)

    rows = []
    with db() as c:
        # 1) "Porque voce assistiu X": seed = ULTIMO item do kind que o user
        # viu o suficiente pra contar — completed=1 OU assistiu >= 50% da duracao.
        # Matching por overlap dos 3 primeiros generos do seed, score Jaccard.
        if kind != "live":
            last = c.execute("""
                SELECT ct.id, ct.title, ct.tmdb_title, ct.genres
                FROM watch_history w
                JOIN content ct ON ct.id = w.content_id
                WHERE ct.kind = ? AND ct.genres IS NOT NULL AND ct.genres != '[]'
                  AND (
                    w.completed = 1
                    OR (w.duration > 0 AND w.position / w.duration >= 0.5)
                  )
                ORDER BY w.last_watched DESC LIMIT 1
            """, (kind,)).fetchone()
            if last:
                import json as _json
                try:
                    gs = _json.loads(last["genres"])[:RECO_SEED_GENRES]
                except Exception:
                    gs = []
                if gs:
                    title = last["tmdb_title"] or last["title"]
                    items = _recommend_by_genres(c, kind, last["id"], gs)
                    if len(items) >= 4:
                        rows.append({
                            "title": f"Porque você assistiu {title}",
                            "more": None, "items": items,
                        })

        # 2) Top avaliados (so se tiver pelo menos 6 itens com rating bom)
        top = _fetch_row(c, kind, "AND COALESCE(c.rating, 0) > 7", [], "rating")
        if len(top) >= 6:
            rows.append({
                "title": "Mais bem avaliados",
                "more":  {"kind": kind, "order": "rating"},
                "items": top,
            })

        # 3) Novidades (por ano)
        if kind != "live":
            rows.append({
                "title": "Lançamentos recentes",
                "more":  {"kind": kind, "order": "year"},
                "items": _fetch_row(c, kind, "AND c.year IS NOT NULL", [], "year"),
            })

        # 4) Rows de genero (movie/series)
        if kind == "movie":
            genre_rows = MOVIE_GENRE_ROWS
        elif kind == "series":
            genre_rows = SERIES_GENRE_ROWS
        else:
            genre_rows = []
        for gid, gname in genre_rows:
            items = _fetch_row(c, kind,
                "AND (',' || REPLACE(REPLACE(REPLACE(c.genres, '[', ''), ']', ''), ' ', '') || ',') LIKE ?",
                [f"%,{gid},%"])
            if len(items) >= 6:
                rows.append({
                    "title": gname, "more": {"kind": kind, "genre": gid}, "items": items,
                })

        # 5) Categorias de canais ao vivo (group_like)
        if kind == "live":
            for row_name, needles in LIVE_GROUP_ROWS:
                placeholders = " OR ".join(["LOWER(c.group_title) LIKE ?"] * len(needles))
                params = [f"%{n}%" for n in needles]
                items = _fetch_row(c, "live",
                    f"AND ({placeholders})", params)
                if len(items) >= 4:
                    # "more" vai filtrar usando o primeiro needle como group_like
                    rows.append({
                        "title": row_name,
                        "more":  {"kind": "live", "group_like": needles[0]},
                        "items": items,
                    })

    send_json(h, rows)


def api_history_delete(h, qs):
    cid = qs.get("content_id", [""])[0]
    eid = qs.get("episode_id", [""])[0]
    if not cid:
        return send_json(h, {"error": "content_id required"}, 400)
    with db() as c:
        if eid:
            c.execute("DELETE FROM watch_history WHERE content_id=? AND episode_id=?",
                      (cid, eid))
        else:
            c.execute("DELETE FROM watch_history WHERE content_id=? AND episode_id IS NULL",
                      (cid,))
    send_json(h, {"ok": True})


# -----------------------------------------------------------------------------
# Favoritos
# -----------------------------------------------------------------------------

def api_favorites_get(h):
    with db() as c:
        rows = c.execute("""
            SELECT c.id, c.kind, c.title, c.tmdb_title, c.year, c.poster_url,
                   c.backdrop_url, c.rating, f.added_at
            FROM favorites f JOIN content c ON c.id = f.content_id
            ORDER BY f.added_at DESC
        """).fetchall()
    send_json(h, [row_to_dict(r) for r in rows])


def api_favorites_post(h):
    data = read_body_json(h)
    cid = data.get("content_id")
    if not cid:
        return send_json(h, {"error": "content_id required"}, 400)
    with db() as c:
        c.execute("INSERT OR IGNORE INTO favorites(content_id, added_at) VALUES (?, ?)",
                  (cid, int(time.time())))
    send_json(h, {"ok": True})


def api_favorites_delete(h, qs):
    cid = qs.get("content_id", [""])[0]
    if not cid:
        return send_json(h, {"error": "content_id required"}, 400)
    with db() as c:
        c.execute("DELETE FROM favorites WHERE content_id=?", (cid,))
    send_json(h, {"ok": True})


# -----------------------------------------------------------------------------
# Legendas
# -----------------------------------------------------------------------------

def _srt_to_vtt(srt_text):
    """Conversao simples SRT -> WebVTT. SRT usa ',' em timestamps, VTT usa '.'."""
    import re as _re
    body = _re.sub(r"(\d\d:\d\d:\d\d),(\d{3})", r"\1.\2", srt_text)
    return "WEBVTT\n\n" + body


def _subtitle_path(stream_id, lang):
    """data/subtitles/<stream_id>.<lang>.srt  (lang: pt|en)"""
    if not stream_id:
        return None
    return SUBTITLES_DIR / f"{stream_id}.{lang}.srt"


def api_subtitle(h, qs, method="GET"):
    content_id = qs.get("content_id", [""])[0]
    episode_id = qs.get("episode_id", [""])[0]
    lang = qs.get("lang", ["pt"])[0]
    if lang not in ("pt", "en"):
        return h.send_error(400, "lang must be pt or en")

    # resolve stream_id correto (filme = content.stream_id, episodio = episodes.stream_id)
    with db() as c:
        if episode_id:
            row = c.execute("SELECT stream_id FROM episodes WHERE id=?",
                            (episode_id,)).fetchone()
        else:
            row = c.execute("SELECT stream_id FROM content WHERE id=?",
                            (content_id,)).fetchone()
    if not row or not row["stream_id"]:
        return h.send_error(404, "no stream_id")

    srt = _subtitle_path(row["stream_id"], lang)
    if not srt or not srt.exists():
        return h.send_error(404, "no subtitle")

    # HEAD so precisa sinalizar existencia
    if method == "HEAD":
        h.send_response(200)
        h.send_header("Content-Type", "text/vtt; charset=utf-8")
        h.end_headers()
        return

    try:
        raw = srt.read_bytes()
        # tenta utf-8, depois latin-1 (encoding comum de legenda BR)
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("latin-1")
    except Exception as e:
        return h.send_error(500, f"read fail: {e}")

    vtt = _srt_to_vtt(txt).encode("utf-8")
    h.send_response(200)
    h.send_header("Content-Type", "text/vtt; charset=utf-8")
    h.send_header("Content-Length", str(len(vtt)))
    h.send_header("Access-Control-Allow-Origin", "*")
    h.end_headers()
    h.wfile.write(vtt)


# -----------------------------------------------------------------------------
# Proxy de stream
# -----------------------------------------------------------------------------

def proxy_stream(h, qs):
    upstream = qs.get("url", [""])[0]
    if not upstream or not upstream.startswith("http"):
        h.send_error(400, "bad url")
        return

    headers = {
        "User-Agent": IPTV_UA,
        "Accept": "*/*",
    }
    if h.headers.get("Range"):
        headers["Range"] = h.headers["Range"]

    try:
        req = urllib.request.Request(upstream, headers=headers)
        up = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        h.send_error(e.code, f"upstream: {e.reason}")
        return
    except Exception as e:
        h.send_error(502, f"upstream err: {e}")
        return

    h.send_response(up.status or 200)
    for k, v in up.headers.items():
        kl = k.lower()
        if kl in ("transfer-encoding", "connection", "keep-alive",
                  "access-control-allow-origin"):
            continue
        h.send_header(k, v)
    h.send_header("Access-Control-Allow-Origin", "*")
    h.send_header("Cache-Control", "no-store")
    h.end_headers()

    try:
        while True:
            chunk = up.read(256 * 1024)
            if not chunk:
                break
            h.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass
    except Exception as e:
        sys.stderr.write(f"proxy stream err: {e}\n")
    finally:
        try: up.close()
        except: pass


# -----------------------------------------------------------------------------
# Router
# -----------------------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Menos ruidoso — so log de coisa que nao e /proxy ou /static
        path = self.path.split("?", 1)[0]
        if path.startswith("/proxy") or path.startswith("/static/"):
            return
        sys.stderr.write(f"[{self.log_date_time_string()}] {self.command} {self.path[:100]}\n")

    def _check_auth(self):
        """Retorna True se liberado. Se houver senha configurada, exige
        Basic Auth; senao envia 401 e retorna False."""
        if not ACCESS_PASSWORD:
            return True  # protecao desativada (uso local)
        hdr = self.headers.get("Authorization", "")
        if hdr.startswith("Basic "):
            try:
                user, _, pw = base64.b64decode(hdr[6:]).decode("utf-8", "replace").partition(":")
                if hmac.compare_digest(pw, ACCESS_PASSWORD) and \
                   hmac.compare_digest(user, ACCESS_USER):
                    return True
            except Exception:
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Minha Netflix"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _route(self, method):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        qs = urllib.parse.parse_qs(url.query)

        if not self._check_auth():
            return

        try:
            # -- paginas --
            if method == "GET" and path in ("/", "/index.html"):
                return self._serve_static("index.html")
            if method == "GET" and path == "/detail":
                return self._serve_static("detail.html")
            if method == "GET" and path == "/player":
                return self._serve_static("player.html")
            if method == "GET" and path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])

            # -- API --
            if method == "GET" and path == "/api/list":
                return api_list(self, qs)
            if method == "GET" and path.startswith("/api/content/"):
                try: cid = int(path.rsplit("/", 1)[1])
                except: return send_json(self, {"error": "bad id"}, 400)
                return api_content_detail(self, cid)
            if method == "GET" and path == "/api/groups":
                return api_groups(self, qs)
            if method == "GET" and path == "/api/resolve":
                return api_resolve(self, qs)
            if method == "GET" and path == "/api/history":
                return api_history_get(self, qs)
            if method == "POST" and path == "/api/history":
                return api_history_post(self)
            if method == "DELETE" and path == "/api/history":
                return api_history_delete(self, qs)
            if method == "GET" and path == "/api/stats":
                return api_stats(self)
            if method == "GET" and path == "/api/config":
                return api_config(self)
            if method == "GET" and path == "/api/rows":
                return api_rows(self, qs)

            # -- favoritos --
            if method == "GET" and path == "/api/favorites":
                return api_favorites_get(self)
            if method == "POST" and path == "/api/favorites":
                return api_favorites_post(self)
            if method == "DELETE" and path == "/api/favorites":
                return api_favorites_delete(self, qs)

            # -- legendas --
            if method in ("GET", "HEAD") and path == "/api/subtitle":
                return api_subtitle(self, qs, method=method)

            # -- proxy --
            if method == "GET" and path == "/proxy":
                return proxy_stream(self, qs)

            self.send_error(404, "not found")
        except Exception as e:
            sys.stderr.write(f"[handler error] {self.path}: {e}\n")
            traceback.print_exc()
            try: self.send_error(500, str(e))
            except: pass

    def _serve_static(self, rel):
        p = (STATIC_DIR / rel).resolve()
        # guard contra path traversal
        try: p.relative_to(STATIC_DIR.resolve())
        except ValueError:
            return self.send_error(403)
        if not p.exists() or not p.is_file():
            return self.send_error(404, f"not found: {rel}")
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js":   "application/javascript; charset=utf-8",
            ".css":  "text/css; charset=utf-8",
            ".json": "application/json",
            ".png":  "image/png",
            ".jpg":  "image/jpeg",
            ".svg":  "image/svg+xml",
        }.get(p.suffix.lower(), "application/octet-stream")
        data = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):     self._route("GET")
    def do_POST(self):    self._route("POST")
    def do_DELETE(self):  self._route("DELETE")
    def do_HEAD(self):    self._route("HEAD")


class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _lan_ip():
    """IP da maquina na rede local (pra acessar do celular)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))   # nao envia trafego, so resolve a rota
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    print(f"[*] Minha Netflix rodando (ctrl+c pra sair)")
    print(f"[*] Neste PC:    http://127.0.0.1:{PORT}")
    if HOST in ("0.0.0.0", ""):
        print(f"[*] No celular:  http://{_lan_ip()}:{PORT}  (mesma rede Wi-Fi)")
    try:
        ThreadedServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\n[*] saindo")
