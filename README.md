# Minha Netflix

Cliente pessoal de IPTV com interface estilo Netflix. Lê sua lista M3U da
Pollarplay, enriquece com metadados do TMDB (capas, sinopse, notas) e
reproduz filmes, séries e canais ao vivo direto no navegador.

- **Zero dependências externas** — só Python stdlib + `mpegts.js` via CDN
- SQLite local com ~15k filmes, ~5k séries e ~3k canais indexados
- Proxy interno resolve a URL real da Pollarplay a cada play (token fresco)

## Requisitos

- **Python 3.10+** (testado 3.11/3.12)
- Windows, Linux ou macOS
- Navegador com MSE: Chrome, Edge, Firefox, Brave etc.

## Rodando (PC que já tem o `data/` populado)

```bash
cd minha-netflix
python server.py
```

Abre `http://127.0.0.1:8000` no navegador.

**No celular:** com `HOST = "0.0.0.0"`, o servidor imprime ao iniciar o endereço
da rede local (ex: `http://192.168.0.10:8000`). Abra esse endereço no navegador
do celular conectado ao **mesmo Wi-Fi**. A interface é responsiva e o player
tem controles por toque (1 toque mostra/esconde, 2 toques nas laterais avança/volta).

Pronto. Catálogo já vem com capas do TMDB + logos do M3U, e o histórico
"Continue assistindo" está preservado.

## Rodando do zero (sem `data/catalog.db`)

Se você estiver instalando num PC limpo que não tem o banco pronto:

```bash
cd minha-netflix

# 1. Coloca sua lista M3U em data/playlist.m3u
#    (ou baixe com o comando abaixo)
curl -A "VLC/3.0.21 LibVLC/3.0.21" \
     -o data/playlist.m3u \
     "http://play.pollarplay.com/get.php?username=SEU_USER&password=SUA_SENHA&type=m3u_plus&output=ts"

# 2. Parseia M3U + enriquece via TMDB (~10 min)
python ingest.py

# 3. Sobe o servidor
python server.py
```

## Estrutura

```
minha-netflix/
├── config.py            # credenciais, paths, porta
├── db.py                # schema SQLite + helpers
├── ingest.py            # parser M3U + enrichment TMDB
├── reingest.py          # re-ingest preservando TMDB e histórico
├── patch_logos.py       # aplica tvg-logo em items sem poster
├── stream_resolver.py   # GET no painel → captura 302 Location
├── server.py            # HTTP server (rotas + proxy)
├── static/
│   ├── index.html       # home (filmes/séries/ao vivo)
│   ├── detail.html      # página de detalhe + episódios
│   ├── player.html      # player (mpegts.js pra .ts, <video> pra .mp4)
│   ├── app.js           # helpers compartilhados + API wrapper
│   └── app.css          # tema dark estilo Netflix
├── data/
│   ├── catalog.db       # SQLite com catalogo
│   └── playlist.m3u     # lista IPTV fonte
└── README.md
```

## Como funciona

1. **Browser** abre `localhost:8000`. Carrega catálogo via `/api/list`.
2. Usuário clica em "Assistir".
3. Browser chama `/api/resolve?content_id=X`.
4. **Servidor** faz `GET /movie/user/pass/X.mp4` no painel Pollarplay,
   captura o header `Location:` da resposta 302.
5. Browser recebe `final_url` e monta `/proxy?url=<final_url>`.
6. **mpegts.js** (canais `.ts`) ou `<video>` nativo (filmes `.mp4`) consome
   bytes do proxy.
7. Servidor puxa do edge da Pollarplay em chunks de 256 KB e repassa com
   header CORS.

A URL resolvida nunca é cacheada — cada play dispara um novo `/api/resolve`
pra pegar token fresco do painel.

## Configuração

Edite `config.py` pra trocar credenciais, porta ou caminhos.

Na primeira vez, copie o modelo e preencha com seus dados:

```bash
cp config.example.py config.py     # Linux/macOS
copy config.example.py config.py   # Windows
```

```python
IPTV_USER = "SEU_USUARIO"        # usuario do painel
IPTV_PASS = "SUA_SENHA"          # senha
IPTV_PANEL = "play.seupainel.com"
PORT = 8000
HOST = "0.0.0.0"                 # 0.0.0.0 = acessivel pelo celular na mesma rede

TMDB_API_KEY = "..."             # chave pra enriquecimento
```

> O `config.py` (com suas credenciais) e a pasta `data/` ficam no `.gitignore`
> e nunca vao pro repositorio.

## Utilitários

```bash
# Re-ingest completo preservando TMDB e histórico
python reingest.py

# Só aplicar logos do M3U em items sem poster
python patch_logos.py

# Ver estatísticas do catálogo
python -c "from db import stats; print(stats())"
```

## API

Todas as rotas em `http://127.0.0.1:8000`:

| Rota | Descrição |
|---|---|
| `GET /api/list?kind=movie&q=&group=&order=rating` | lista paginada |
| `GET /api/content/<id>` | detalhes + episódios |
| `GET /api/groups?kind=movie` | grupos disponíveis |
| `GET /api/resolve?content_id=X` | resolve URL real do stream |
| `GET /api/history?limit=20` | continue assistindo |
| `POST /api/history` | salva posição |
| `GET /api/stats` | contagens |
| `GET /proxy?url=<encoded>` | proxy de stream (CORS + UA) |

## Troubleshooting

**"erro resolvendo: painel retornou 403"**
Credenciais erradas ou conta expirada. Testa no VLC direto.

**Vídeo trava/buffer infinito em canal ao vivo**
Abre DevTools > Network, cheque o status de `/proxy?url=...`. Se for 404,
a URL expirou — recarregue a página.

**Sem capas em alguns filmes**
TMDB não achou match. Veja quais: `SELECT title FROM content WHERE kind='movie'
AND poster_url IS NULL`. Pode tentar renomear o título no M3U e re-ingerir.

**Porta 8000 ocupada**
Muda `PORT` em `config.py`.
