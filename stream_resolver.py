"""
Resolve URL de stream. SEMPRE pede ao painel pra pegar a URL final,
nunca reusa URL antiga (tokens expiram, edges mudam).

Uso:
    resolve("movie", 79247)   -> "http://152.233.23.79:34871/s3/oldd/79247.mp4"
    resolve("series", 189405) -> "http://195.181.169.131:80/series/.../189405.mp4?token=HUEL..."
    resolve("live",   37116)  -> "http://156.146.43.26:80/live/.../37116.ts?token=HUEL..."
"""
import http.client, time
from config import IPTV_PANEL, IPTV_USER, IPTV_PASS, IPTV_UA


def _ext_for(kind):
    return "ts" if kind == "live" else "mp4"


def build_panel_url(kind, stream_id):
    """URL no painel (antes do 302) — sempre com as credenciais atuais."""
    return f"http://{IPTV_PANEL}/{kind}/{IPTV_USER}/{IPTV_PASS}/{stream_id}.{_ext_for(kind)}"


def resolve(kind, stream_id, timeout=15):
    """
    Faz GET no painel, segue APENAS 1 redirect (o 302 que aponta pro edge).
    Retorna dict com:
      - final_url: URL pronta pra streamar
      - panel_status: status do painel (302 = ok, 500 = conteudo offline, 401 = creds ruim)
      - panel_body: primeiros 200 bytes do body (util pra ver erros)
      - elapsed: tempo total
      - error: string se deu ruim, None se deu bom
    """
    t0 = time.time()
    path = f"/{kind}/{IPTV_USER}/{IPTV_PASS}/{stream_id}.{_ext_for(kind)}"
    try:
        c = http.client.HTTPConnection(IPTV_PANEL, 80, timeout=timeout)
        c.request("GET", path, headers={
            "User-Agent": IPTV_UA,
            "Accept": "*/*",
        })
        r = c.getresponse()
        status = r.status
        loc = r.getheader("Location") or ""
        body = r.read(300)
        c.close()
    except Exception as e:
        return {
            "final_url": None, "panel_status": None, "panel_body": b"",
            "elapsed": time.time() - t0, "error": f"panel request failed: {e}",
        }

    if status == 302 and loc.startswith("http"):
        return {
            "final_url": loc, "panel_status": status, "panel_body": body[:200],
            "elapsed": time.time() - t0, "error": None,
        }

    return {
        "final_url": None, "panel_status": status, "panel_body": body[:200],
        "elapsed": time.time() - t0,
        "error": f"painel retornou {status} (esperado 302). body={body[:200]!r}",
    }


if __name__ == "__main__":
    # smoke test com o ID que o usuario passou
    import json, sys
    sys.stdout.reconfigure(encoding="utf-8")
    for (kind, sid) in [("series", 79247), ("movie", 129833), ("live", 37116)]:
        r = resolve(kind, sid)
        print(f"\n{kind:<6} id={sid}")
        print(f"  elapsed  : {r['elapsed']:.2f}s")
        print(f"  status   : {r['panel_status']}")
        print(f"  final_url: {r['final_url']}")
        if r["error"]:
            print(f"  ERROR    : {r['error']}")
