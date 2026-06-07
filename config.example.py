"""Configuracao central da Minha Netflix.

USO LOCAL (seu PC):
    Copie para config.py e preencha os valores:
        cp config.example.py config.py     # Linux/macOS
        copy config.example.py config.py   # Windows

USO NA NUVEM (recomendado):
    Copie para config.py SEM editar e defina as credenciais como variaveis de
    ambiente no servidor (assim nenhum segredo fica salvo em arquivo):
        TMDB_API_KEY, TMDB_READ_TOKEN, IPTV_USER, IPTV_PASS, IPTV_PANEL,
        ACCESS_USER, ACCESS_PASSWORD, PORT, HOST

O config.py esta no .gitignore e nunca vai pro repositorio.
"""
import os
from pathlib import Path


def _env(name, default=""):
    """Le da variavel de ambiente; cai no default se vazia/ausente."""
    v = os.environ.get(name)
    return v if v not in (None, "") else default


# -- TMDB --
# Crie uma conta gratis em https://www.themoviedb.org (Configuracoes > API).
TMDB_API_KEY    = _env("TMDB_API_KEY", "SUA_TMDB_API_KEY")
TMDB_READ_TOKEN = _env("TMDB_READ_TOKEN", "SEU_TMDB_READ_TOKEN")
TMDB_LANG       = _env("TMDB_LANG", "pt-BR")
TMDB_IMG_BASE   = "https://image.tmdb.org/t/p"

# -- IPTV / Xtream --
IPTV_USER  = _env("IPTV_USER", "SEU_USUARIO")
IPTV_PASS  = _env("IPTV_PASS", "SUA_SENHA")
IPTV_PANEL = _env("IPTV_PANEL", "play.seupainel.com")
IPTV_UA    = _env("IPTV_UA", "VLC/3.0.21 LibVLC/3.0.21")

# -- Paths --
BASE_DIR = Path(__file__).parent.resolve()
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "catalog.db"
M3U_PATH = DATA_DIR / "playlist.m3u"

# -- Server --
PORT = int(_env("PORT", "8000"))
# "0.0.0.0" aceita conexoes externas (necessario na nuvem e no celular).
HOST = _env("HOST", "0.0.0.0")

# -- Protecao por senha (HTTP Basic Auth) --
# Vazio = sem login (uso local). Defina uma senha pra exigir login ao expor
# o app online. Na nuvem, prefira definir via variavel ACCESS_PASSWORD.
ACCESS_USER     = _env("ACCESS_USER", "admin")
ACCESS_PASSWORD = _env("ACCESS_PASSWORD", "")

# -- OpenSubtitles (opcional, pra fetch_subtitles.py) --
OPENSUBTITLES_API_KEY = _env("OPENSUBTITLES_API_KEY", "")
OPENSUBTITLES_USER_AGENT = _env("OPENSUBTITLES_USER_AGENT", "MinhaNetflix v1.0")

# -- VPS remota de legendas (opcional) --
REMOTE_SUBTITLES_URL = _env("REMOTE_SUBTITLES_URL", "")
