"""Configuracao central da Minha Netflix.

Copie este arquivo para `config.py` e preencha com seus dados:

    cp config.example.py config.py     # Linux/macOS
    copy config.example.py config.py   # Windows

O `config.py` esta no .gitignore e nunca vai pro repositorio.
"""
from pathlib import Path

# -- TMDB --
# Crie uma conta gratis em https://www.themoviedb.org e gere a chave/token em
# Configuracoes > API.
TMDB_API_KEY = "SUA_TMDB_API_KEY"
TMDB_READ_TOKEN = "SEU_TMDB_READ_TOKEN"
TMDB_LANG = "pt-BR"
TMDB_IMG_BASE = "https://image.tmdb.org/t/p"

# -- IPTV / Xtream --
IPTV_USER = "SEU_USUARIO"
IPTV_PASS = "SUA_SENHA"
IPTV_PANEL = "play.seupainel.com"
IPTV_UA = "VLC/3.0.21 LibVLC/3.0.21"

# -- Paths --
BASE_DIR = Path(__file__).parent.resolve()
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "catalog.db"
M3U_PATH = DATA_DIR / "playlist.m3u"

# -- Server --
PORT = 8000
# "0.0.0.0" aceita conexoes da rede local (use no celular pelo Wi-Fi).
# Troque pra "127.0.0.1" se quiser restringir so a este computador.
HOST = "0.0.0.0"

# -- Protecao por senha --
# Se ACCESS_PASSWORD ficar vazio, o app abre sem login (uso local).
# Defina uma senha pra exigir login ao expor o app online.
# (Tambem pode ser definido pela variavel de ambiente ACCESS_PASSWORD.)
ACCESS_USER = "admin"
ACCESS_PASSWORD = ""

# -- OpenSubtitles (opcional, pra fetch_subtitles.py) --
# Pegue uma key gratis em https://www.opensubtitles.com/en/consumers
# Deixe string vazia se nao for usar.
OPENSUBTITLES_API_KEY = ""
OPENSUBTITLES_USER_AGENT = "MinhaNetflix v1.0"

# -- VPS remota de legendas (opcional) --
# Se configurado, o player tenta baixar legenda desta URL caso nao exista
# localmente. Ex: "https://subs.seudominio.com" (sem barra no final).
# Deixe string vazia pra desativar.
REMOTE_SUBTITLES_URL = ""
