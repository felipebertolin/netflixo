"""
Mini-servidor de legendas standalone. Deploy em VPS pra servir legendas
pra qualquer cliente Minha Netflix pelo mundo.

Nao depende do DB — so precisa do diretorio `data/subtitles/`
com arquivos `<stream_id>.<lang>.srt`.

Rotas:
  GET  /subtitle?stream_id=X&lang=pt   -> WebVTT (convertido on-the-fly)
  HEAD /subtitle?stream_id=X&lang=pt   -> 200 se existe, 404 se nao
  GET  /list                           -> JSON com stream_ids disponiveis
  GET  /health                         -> "ok"

Uso local (teste):
    python subs_server.py
    # escuta 0.0.0.0:8001

Deploy em VPS (Ubuntu/Debian):
    1. scp subs_server.py user@vps:/opt/minha-netflix-subs/
    2. rsync -av data/subtitles/ user@vps:/opt/minha-netflix-subs/data/subtitles/
    3. Na VPS, cria systemd service (veja bloco no final do arquivo).
    4. Nginx/Caddy faz proxy reverso com HTTPS:

    Caddy (Caddyfile):
        subs.seudominio.com {
            reverse_proxy 127.0.0.1:8001
        }

    Custo tipico: Oracle Cloud free tier, Hetzner CX11 ~4 eur/mes.
"""
import http.server, socketserver, os, sys, json, re
import urllib.parse
from pathlib import Path

PORT = int(os.environ.get("PORT", "8001"))
HOST = os.environ.get("HOST", "0.0.0.0")
SUBS_DIR = Path(os.environ.get("SUBS_DIR", "data/subtitles")).resolve()
SUBS_DIR.mkdir(parents=True, exist_ok=True)


def srt_to_vtt(txt):
    """Converte SRT pra WebVTT. So troca ',' por '.' nos timestamps."""
    body = re.sub(r"(\d\d:\d\d:\d\d),(\d{3})", r"\1.\2", txt)
    return "WEBVTT\n\n" + body


def read_sub(stream_id, lang):
    p = SUBS_DIR / f"{stream_id}.{lang}.srt"
    if not p.exists():
        return None
    raw = p.read_bytes()
    # legendas BR as vezes vem em latin-1
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # compacto
        sys.stderr.write(f"[{self.log_date_time_string()}] {self.command} {self.path}\n")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")

    def _serve(self, method):
        url = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(url.query)

        if url.path == "/health":
            return self._send(200, b"ok", "text/plain")

        if url.path == "/list":
            items = {}
            for p in SUBS_DIR.glob("*.srt"):
                parts = p.stem.rsplit(".", 1)
                if len(parts) != 2: continue
                sid, lang = parts
                items.setdefault(sid, []).append(lang)
            body = json.dumps({"count": len(items), "streams": items}).encode()
            return self._send(200, body, "application/json")

        if url.path == "/subtitle":
            try:
                stream_id = int(qs.get("stream_id", [""])[0])
            except ValueError:
                return self._send(400, b"bad stream_id", "text/plain")
            lang = qs.get("lang", ["pt"])[0]
            if lang not in ("pt", "en", "es"):
                return self._send(400, b"unsupported lang", "text/plain")

            p = SUBS_DIR / f"{stream_id}.{lang}.srt"
            if not p.exists():
                return self._send(404, b"no subtitle", "text/plain")
            if method == "HEAD":
                return self._send(200, b"", "text/vtt; charset=utf-8")

            txt = read_sub(stream_id, lang)
            if txt is None:
                return self._send(404, b"no subtitle", "text/plain")
            return self._send(200, srt_to_vtt(txt).encode("utf-8"),
                              "text/vtt; charset=utf-8")

        return self._send(404, b"not found", "text/plain")

    def _send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self._cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):     self._serve("GET")
    def do_HEAD(self):    self._serve("HEAD")
    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()


class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    print(f"[subs] servindo {SUBS_DIR} em http://{HOST}:{PORT}")
    ThreadedServer((HOST, PORT), Handler).serve_forever()

# --- systemd unit example ---
# /etc/systemd/system/minha-netflix-subs.service
#   [Unit]
#   Description=Minha Netflix - Subtitles
#   After=network.target
#
#   [Service]
#   Type=simple
#   User=www-data
#   WorkingDirectory=/opt/minha-netflix-subs
#   ExecStart=/usr/bin/python3 /opt/minha-netflix-subs/subs_server.py
#   Restart=on-failure
#   Environment=PORT=8001
#
#   [Install]
#   WantedBy=multi-user.target
#
# Ative: sudo systemctl enable --now minha-netflix-subs
