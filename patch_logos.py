"""
Aplica tvg-logo do M3U no poster_url de items que estao sem poster.
Nao mexe em quem ja tem poster (do TMDB).
"""
import sys, re
from config import M3U_PATH
from db import db
from ingest import RE_GROUP, RE_TVG_LOGO, RE_YEAR, RE_SE, normalize

sys.stdout.reconfigure(encoding="utf-8")


def parse_entries():
    """Retorna mapas:
       live_logos:  title_norm -> logo_url
       movie_logos: (title_norm, year_or_none) -> logo_url
       series_logos: title_norm -> logo_url  (chave = base_title normalizado)
    """
    live_logos = {}
    movie_logos = {}
    series_logos = {}

    with open(M3U_PATH, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    for i in range(len(lines) - 1):
        if not lines[i].startswith("#EXTINF"):
            continue
        extinf = lines[i].strip()
        url = lines[i + 1].strip()
        name = extinf.rsplit(",", 1)[-1] if "," in extinf else ""
        lg = RE_TVG_LOGO.search(extinf)
        logo = lg.group(1) if lg else ""
        if not logo:
            continue

        if "/movie/" in url:
            year = None
            ym = RE_YEAR.search(name)
            if ym: year = int(ym.group(1))
            title_clean = RE_YEAR.sub("", name).strip()
            tn = normalize(title_clean)
            # primeira ocorrencia ganha
            movie_logos.setdefault((tn, year), logo)
        elif "/series/" in url:
            m = RE_SE.match(name)
            if m:
                base = m.group(1).strip()
                tn = normalize(base)
                series_logos.setdefault(tn, logo)
        else:
            tn = normalize(name)
            live_logos.setdefault(tn, logo)

    return live_logos, movie_logos, series_logos


def patch():
    live_logos, movie_logos, series_logos = parse_entries()
    print(f"[patch] logos no M3U: live={len(live_logos)} "
          f"movies={len(movie_logos)} series={len(series_logos)}")

    patched = {"live": 0, "movie": 0, "series": 0}
    with db() as c:
        # live: match por title_norm
        rows = c.execute("""
            SELECT id, title_norm FROM content
            WHERE kind='live' AND (poster_url IS NULL OR poster_url='')
        """).fetchall()
        for r in rows:
            logo = live_logos.get(r["title_norm"])
            if logo:
                c.execute("UPDATE content SET poster_url=? WHERE id=?", (logo, r["id"]))
                patched["live"] += 1

        # movies: match por (title_norm, year) OR (title_norm, NULL)
        rows = c.execute("""
            SELECT id, title_norm, year FROM content
            WHERE kind='movie' AND (poster_url IS NULL OR poster_url='')
        """).fetchall()
        for r in rows:
            logo = movie_logos.get((r["title_norm"], r["year"]))
            if not logo:
                # tenta ignorando o year (movie_logos pode estar indexado por
                # year do M3U = None, enquanto DB teve year preenchido)
                for (tn, _y), lg in movie_logos.items():
                    if tn == r["title_norm"]:
                        logo = lg
                        break
            if logo:
                c.execute("UPDATE content SET poster_url=? WHERE id=?", (logo, r["id"]))
                patched["movie"] += 1

        # series: match por title_norm
        rows = c.execute("""
            SELECT id, title_norm FROM content
            WHERE kind='series' AND (poster_url IS NULL OR poster_url='')
        """).fetchall()
        for r in rows:
            logo = series_logos.get(r["title_norm"])
            if logo:
                c.execute("UPDATE content SET poster_url=? WHERE id=?", (logo, r["id"]))
                patched["series"] += 1

    print(f"[patch] patched: live={patched['live']} "
          f"movie={patched['movie']} series={patched['series']}")


if __name__ == "__main__":
    patch()
