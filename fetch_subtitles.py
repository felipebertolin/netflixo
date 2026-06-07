"""
Baixa legendas em lote via OpenSubtitles API v1.

Pre-requisitos:
  1. Crie conta gratis em https://www.opensubtitles.com/
  2. Pegue a API key em https://www.opensubtitles.com/en/consumers
  3. Coloque em config.OPENSUBTITLES_API_KEY

Uso:
  python fetch_subtitles.py                # baixa PT pra todos filmes enriquecidos
  python fetch_subtitles.py --lang en      # baixa em ingles
  python fetch_subtitles.py --limit 50     # so primeiros 50
  python fetch_subtitles.py --kind series  # series (cada episodio)
  python fetch_subtitles.py --only-missing # pula items que ja tem arquivo

Limites: free tier = 5 downloads/dia sem login. Logado da 20/dia.
Pra muitos downloads, considere plan VIP (0.99 eur/mes = 1000/dia).

Arquivos salvos em data/subtitles/<stream_id>.<lang>.srt
"""
import sys, json, time, argparse, urllib.parse, urllib.request, urllib.error
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from config import (OPENSUBTITLES_API_KEY, OPENSUBTITLES_USER_AGENT, DATA_DIR)
from db import db

SUBS_DIR = DATA_DIR / "subtitles"
SUBS_DIR.mkdir(parents=True, exist_ok=True)

API = "https://api.opensubtitles.com/api/v1"


def _req(method, path, headers=None, data=None):
    h = {
        "Api-Key": OPENSUBTITLES_API_KEY,
        "User-Agent": OPENSUBTITLES_USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if headers: h.update(headers)
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(API + path, data=body, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def login():
    """Opcional: login da 20 downloads/dia em vez de 5. Silenciosamente pula se nao
    houver username/senha no config."""
    # nao implementado — requer username/senha. Funciona anonimo com API key.
    return None


def search_subtitle(tmdb_id, kind, lang, season=None, episode=None):
    """Procura legenda pelo tmdb_id. Retorna o melhor hit ou None."""
    params = {"languages": lang, "order_by": "download_count", "order_direction": "desc"}
    if kind == "movie":
        params["tmdb_id"] = tmdb_id
    else:  # series episode
        params["parent_tmdb_id"] = tmdb_id
        if season   is not None: params["season_number"]  = season
        if episode  is not None: params["episode_number"] = episode
    qs = urllib.parse.urlencode(params)
    try:
        r = _req("GET", f"/subtitles?{qs}")
    except urllib.error.HTTPError as e:
        print(f"  search erro: {e.code} {e.reason}")
        return None
    data = r.get("data", [])
    return data[0] if data else None


def download(file_id, out_path):
    """Gera o link de download e baixa o SRT."""
    try:
        r = _req("POST", "/download", data={"file_id": file_id})
    except urllib.error.HTTPError as e:
        return False, f"download req: {e.code} {e.reason}"
    link = r.get("link")
    if not link:
        return False, f"sem link: {r}"
    try:
        with urllib.request.urlopen(link, timeout=30) as resp:
            out_path.write_bytes(resp.read())
        return True, None
    except Exception as e:
        return False, f"fetch: {e}"


def iter_targets(kind, limit, only_missing, lang):
    with db() as c:
        if kind == "movie":
            rows = c.execute("""
                SELECT id, tmdb_id, stream_id, title FROM content
                WHERE kind='movie' AND tmdb_id IS NOT NULL AND stream_id IS NOT NULL
                ORDER BY COALESCE(rating,0) DESC, year DESC
            """).fetchall()
            for r in rows:
                yield {
                    "kind": "movie", "tmdb_id": r["tmdb_id"],
                    "stream_id": r["stream_id"], "label": r["title"],
                    "season": None, "episode": None,
                }
        else:
            rows = c.execute("""
                SELECT c.tmdb_id, c.title, e.stream_id, e.season, e.episode
                FROM episodes e JOIN content c ON c.id = e.content_id
                WHERE c.kind='series' AND c.tmdb_id IS NOT NULL AND e.stream_id IS NOT NULL
                ORDER BY c.title, e.season, e.episode
            """).fetchall()
            for r in rows:
                yield {
                    "kind": "series", "tmdb_id": r["tmdb_id"],
                    "stream_id": r["stream_id"],
                    "label": f"{r['title']} S{r['season']:02d}E{r['episode']:02d}",
                    "season": r["season"], "episode": r["episode"],
                }


def main():
    if not OPENSUBTITLES_API_KEY:
        print("ERRO: configure OPENSUBTITLES_API_KEY em config.py")
        print("      crie conta gratis em https://www.opensubtitles.com/")
        sys.exit(1)

    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="pt-br", help="codigo do idioma (pt-br, en, es, ...)")
    ap.add_argument("--kind", default="movie", choices=["movie","series"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--only-missing", action="store_true", default=True,
                    help="pula items que ja tem arquivo (padrao: ativado)")
    ap.add_argument("--force", action="store_true",
                    help="redownload mesmo se ja existir")
    args = ap.parse_args()

    # normaliza codigo: server.py procura .pt.srt / .en.srt
    lang_file = "pt" if args.lang.lower().startswith("pt") else args.lang[:2]

    print(f"[fetch] idioma={args.lang} kind={args.kind}")

    ok = 0; skip = 0; miss = 0; fail = 0
    for i, t in enumerate(iter_targets(args.kind, args.limit, args.only_missing, args.lang)):
        if args.limit and ok + fail + miss >= args.limit:
            break
        out = SUBS_DIR / f"{t['stream_id']}.{lang_file}.srt"
        if out.exists() and not args.force:
            skip += 1
            continue

        hit = search_subtitle(t["tmdb_id"], t["kind"], args.lang,
                              season=t["season"], episode=t["episode"])
        if not hit:
            miss += 1
            print(f"  [x] {t['label']}: sem match")
            continue

        attrs = hit.get("attributes", {})
        files = attrs.get("files", [])
        if not files:
            miss += 1; continue
        file_id = files[0].get("file_id")

        success, err = download(file_id, out)
        if success:
            ok += 1
            print(f"  [+] {t['label']} -> {out.name}")
        else:
            fail += 1
            print(f"  [!] {t['label']}: {err}")
            # erro de quota = aborta
            if err and "quota" in err.lower():
                print("QUOTA ESGOTADA. Parando.")
                break

        # rate limit: OS diz 5/s soft limit
        time.sleep(0.3)

    print(f"\n[fetch] ok={ok} skip={skip} miss={miss} fail={fail}")


if __name__ == "__main__":
    main()
