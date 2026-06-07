"""
Parsing do M3U + enriquecimento via TMDB.

Uso:
  python ingest.py            # faz tudo: parse + enrich
  python ingest.py parse      # so parse M3U -> DB
  python ingest.py enrich     # so TMDB enrichment
  python ingest.py enrich 500 # enrich so os primeiros 500 nao-enriquecidos
"""
import re, sys, time, json, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from config import M3U_PATH, TMDB_API_KEY, TMDB_LANG, TMDB_IMG_BASE
from db import db, init_schema, stats

# --- regex auxiliares ---
# padrao "Nome (2020)" ou "Nome SxxEyy"
RE_YEAR = re.compile(r"\((\d{4})\)")
RE_SE = re.compile(r"(.+?)\s+S(\d{1,2})E(\d{1,3})", re.IGNORECASE)
RE_GROUP = re.compile(r'group-title="([^"]*)"')
RE_TVG_NAME = re.compile(r'tvg-name="([^"]*)"')
RE_TVG_LOGO = re.compile(r'tvg-logo="([^"]*)"')


def normalize(s):
    """Normaliza pra busca: minusculo, sem acento, sem pontuacao."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9 ]+", " ", s).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_m3u():
    """Le M3U, popula content (movie + series) e episodes."""
    print(f"[parse] lendo {M3U_PATH}")
    with open(M3U_PATH, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    entries = []
    for i in range(len(lines) - 1):
        if lines[i].startswith("#EXTINF"):
            extinf = lines[i].strip()
            url = lines[i + 1].strip()
            name = extinf.rsplit(",", 1)[-1] if "," in extinf else ""
            g = RE_GROUP.search(extinf)
            group = g.group(1) if g else ""
            lg = RE_TVG_LOGO.search(extinf)
            logo = lg.group(1) if lg else ""
            entries.append((name, url, group, logo))

    print(f"[parse] {len(entries)} entradas totais no M3U")

    movies = []
    series_episodes = {}  # key: base_title_norm -> list de episodes
    live = []

    for name, url, group, logo in entries:
        if "/movie/" in url:
            sid = _extract_id(url)
            year = None
            ym = RE_YEAR.search(name)
            if ym: year = int(ym.group(1))
            title_clean = RE_YEAR.sub("", name).strip()
            movies.append({
                "kind": "movie", "title": title_clean, "title_norm": normalize(title_clean),
                "year": year, "group_title": group,
                "stream_id": sid, "stream_url": url,
                "poster_url": logo or None,
            })
        elif "/series/" in url:
            m = RE_SE.match(name)
            if m:
                base = m.group(1).strip()
                season = int(m.group(2))
                episode = int(m.group(3))
                sid = _extract_id(url)
                # titulo opcional apos SxxEyy (ex: "Serie S01E01 - Titulo Ep")
                tail = name[m.end():].strip()
                if tail.startswith("-"): tail = tail[1:].strip()
                ep_title = tail or None
                key = normalize(base)
                if key not in series_episodes:
                    series_episodes[key] = {
                        "base_title": base, "group": group,
                        "logo": logo or None,
                        "episodes": [],
                    }
                # se a serie nao tinha logo e esse episodio tem, adota
                elif not series_episodes[key]["logo"] and logo:
                    series_episodes[key]["logo"] = logo
                series_episodes[key]["episodes"].append({
                    "season": season, "episode": episode, "title": ep_title,
                    "stream_id": sid, "stream_url": url,
                })
            # se nao matchou SxxEyy, ignora (improvavel no M3U da pollarplay)
        else:
            # live channel
            sid = _extract_id_live(url)
            if sid:
                live.append({
                    "kind": "live", "title": name, "title_norm": normalize(name),
                    "year": None, "group_title": group,
                    "stream_id": sid, "stream_url": url,
                    "poster_url": logo or None,
                })

    print(f"[parse] movies={len(movies)}  series_unicas={len(series_episodes)}  "
          f"episodes_total={sum(len(v['episodes']) for v in series_episodes.values())}  "
          f"live={len(live)}")

    # --- insere no DB ---
    print("[parse] limpando DB antigo...")
    with db() as c:
        c.execute("DELETE FROM episodes")
        c.execute("DELETE FROM content")
        c.execute("DELETE FROM sqlite_sequence WHERE name IN ('content', 'episodes')")

    print("[parse] inserindo movies...")
    with db() as c:
        c.executemany("""
            INSERT INTO content(kind, title, title_norm, year, group_title, stream_id, stream_url, poster_url)
            VALUES (:kind, :title, :title_norm, :year, :group_title, :stream_id, :stream_url, :poster_url)
        """, movies)

    print("[parse] inserindo series...")
    with db() as c:
        for key, info in series_episodes.items():
            cur = c.execute("""
                INSERT INTO content(kind, title, title_norm, group_title, poster_url)
                VALUES ('series', ?, ?, ?, ?)
            """, (info["base_title"], key, info["group"], info["logo"]))
            content_id = cur.lastrowid
            for ep in info["episodes"]:
                c.execute("""
                    INSERT OR IGNORE INTO episodes(content_id, season, episode, title, stream_id, stream_url)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (content_id, ep["season"], ep["episode"], ep["title"],
                      ep["stream_id"], ep["stream_url"]))

    print("[parse] inserindo live...")
    with db() as c:
        c.executemany("""
            INSERT INTO content(kind, title, title_norm, group_title, stream_id, stream_url, poster_url)
            VALUES (:kind, :title, :title_norm, :group_title, :stream_id, :stream_url, :poster_url)
        """, live)

    print("[parse] pronto. Stats:", stats())


def _extract_id(url):
    """Extrai stream_id de /movie/USER/PASS/ID.mp4 ou /series/USER/PASS/ID.mp4."""
    try:
        tail = url.rsplit("/", 1)[1]
        return int(tail.split(".")[0])
    except:
        return None


def _extract_id_live(url):
    """Extrai ID de /live/USER/PASS/ID.ts."""
    try:
        tail = url.rsplit("/", 1)[1]
        return int(tail.split(".")[0])
    except:
        return None


# -----------------------------------------------------------------------------
# TMDB
# -----------------------------------------------------------------------------

TMDB_BASE = "https://api.themoviedb.org/3"


def tmdb_get(path, **params):
    params["api_key"] = TMDB_API_KEY
    params["language"] = TMDB_LANG
    qs = urllib.parse.urlencode(params)
    url = f"{TMDB_BASE}{path}?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "MinhaNetflix/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def tmdb_search(title, kind, year=None):
    """Procura filme ou tv no TMDB. kind: 'movie' | 'series'."""
    endpoint = "/search/movie" if kind == "movie" else "/search/tv"
    params = {"query": title}
    if year:
        params["year" if kind == "movie" else "first_air_date_year"] = year
    try:
        data = tmdb_get(endpoint, **params)
        results = data.get("results", [])
        return results[0] if results else None
    except Exception as e:
        return None


def _title_score(query, candidate):
    """Fracao de tokens significativos da query que aparecem no candidato.
    Usado pra rejeitar matches obviamente errados do TMDB (pega 1o resultado)."""
    ta = set(w for w in normalize(query).split() if len(w) >= 2)
    tb = set(w for w in normalize(candidate).split() if len(w) >= 2)
    if not ta:
        return 0.0
    return len(ta & tb) / len(ta)


def enrich_content(row):
    """Recebe row dict-like com id, kind, title, year; retorna dict pra update."""
    cid = row["id"]
    kind = row["kind"]
    title = row["title"]
    year = row["year"]

    # remove sufixos comuns que confundem TMDB: "HDR", "4K", "DUB", "LEG", etc.
    clean = re.sub(r"\s*\[(HDR|4K|DUAL|DUB|LEG|B|H265|SDH)\]", "", title, flags=re.I)
    # extrai ano tanto "- 2020" quanto "2020" solto no fim (4 digitos, faixa
    # valida pra nao comer "Ben 10" ou "Agente 86"). Parenteses ja foi tratado
    # em parse_m3u.
    m = re.search(r"[-–—\s]+(19\d{2}|20\d{2})\s*$", clean)
    if m:
        year = year or int(m.group(1))
        clean = re.sub(r"[-–—\s]+(19\d{2}|20\d{2})\s*$", "", clean).strip()
    clean = clean.strip()

    match = tmdb_search(clean, kind, year=year)
    if not match:
        # tenta sem o ano
        match = tmdb_search(clean, kind)
    if not match:
        return (cid, None)

    # rejeita match onde o titulo do TMDB mal se parece com a query — evita
    # casos tipo "Agente 86" -> "Agentes da S.H.I.E.L.D."
    tmdb_title_cand = match.get("title") or match.get("name") or ""
    if _title_score(clean, tmdb_title_cand) < 0.5:
        return (cid, None)

    poster = match.get("poster_path")
    backdrop = match.get("backdrop_path")
    tmdb_title = match.get("title") or match.get("name")
    overview = match.get("overview") or ""
    rating = match.get("vote_average") or 0
    genres_ids = match.get("genre_ids") or []
    tmdb_id = match.get("id")
    # release year
    rd = match.get("release_date") or match.get("first_air_date") or ""
    y = None
    if rd and len(rd) >= 4:
        try: y = int(rd[:4])
        except: pass

    return (cid, {
        "tmdb_id": tmdb_id,
        "tmdb_title": tmdb_title,
        "tmdb_title_norm": normalize(tmdb_title) if tmdb_title else None,
        "poster_url": f"{TMDB_IMG_BASE}/w500{poster}" if poster else None,
        "backdrop_url": f"{TMDB_IMG_BASE}/w1280{backdrop}" if backdrop else None,
        "overview": overview,
        "rating": rating,
        "genres": json.dumps(genres_ids),
        "year": y or year,
    })


def enrich_all(limit=None):
    """Percorre content(kind in movie/series) ainda nao enriquecido e chama TMDB."""
    with db() as c:
        q = """SELECT id, kind, title, year FROM content
               WHERE kind IN ('movie', 'series') AND tmdb_enriched = 0"""
        if limit:
            q += f" LIMIT {int(limit)}"
        rows = [dict(r) for r in c.execute(q).fetchall()]
    print(f"[enrich] {len(rows)} items pra enriquecer")

    ok = 0; fail = 0
    t0 = time.time()
    # TMDB aguenta ~40 req/s. Vamos com 20 threads pra ficar tranquilo.
    with ThreadPoolExecutor(max_workers=20) as ex:
        futures = {ex.submit(enrich_content, r): r for r in rows}
        batch = []
        for i, f in enumerate(as_completed(futures)):
            try:
                cid, upd = f.result()
            except Exception as e:
                continue
            if upd:
                batch.append((cid, upd))
                ok += 1
            else:
                batch.append((cid, None))  # marcar como tentado
                fail += 1

            if len(batch) >= 100:
                _flush_enrich(batch)
                batch = []
                elapsed = time.time() - t0
                rate = (ok + fail) / elapsed if elapsed > 0 else 0
                print(f"[enrich] {ok+fail}/{len(rows)}  ok={ok} fail={fail}  "
                      f"{rate:.1f} req/s  eta={((len(rows)-ok-fail)/rate):.0f}s" if rate else "")
        if batch:
            _flush_enrich(batch)

    print(f"[enrich] pronto. ok={ok} fail={fail} em {time.time()-t0:.1f}s")


def _flush_enrich(batch):
    with db() as c:
        for cid, upd in batch:
            if upd is None:
                c.execute("UPDATE content SET tmdb_enriched=1 WHERE id=?", (cid,))
            else:
                c.execute("""
                    UPDATE content
                    SET tmdb_id=:tmdb_id, tmdb_title=:tmdb_title,
                        tmdb_title_norm=:tmdb_title_norm,
                        poster_url=COALESCE(:poster_url, poster_url),
                        backdrop_url=COALESCE(:backdrop_url, backdrop_url),
                        overview=:overview, rating=:rating, genres=:genres,
                        year=COALESCE(:year, year),
                        tmdb_enriched=1
                    WHERE id=:cid
                """, {**upd, "cid": cid})


# -----------------------------------------------------------------------------
if __name__ == "__main__":
    init_schema()
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("parse", "all"):
        parse_m3u()
    if mode in ("enrich", "all"):
        lim = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else None
        enrich_all(limit=lim)
