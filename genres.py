"""Mapeamento de genero IDs -> nomes (TMDB). Hardcoded pra evitar round-trip."""

# /genre/movie/list (TMDB v3)
MOVIE_GENRES = {
    28:    "Ação",
    12:    "Aventura",
    16:    "Animação",
    35:    "Comédia",
    80:    "Crime",
    99:    "Documentário",
    18:    "Drama",
    10751: "Família",
    14:    "Fantasia",
    36:    "História",
    27:    "Terror",
    10402: "Música",
    9648:  "Mistério",
    10749: "Romance",
    878:   "Ficção Científica",
    10770: "Cinema TV",
    53:    "Suspense",
    10752: "Guerra",
    37:    "Faroeste",
}

# /genre/tv/list
TV_GENRES = {
    10759: "Ação & Aventura",
    16:    "Animação",
    35:    "Comédia",
    80:    "Crime",
    99:    "Documentário",
    18:    "Drama",
    10751: "Família",
    10762: "Infantil",
    9648:  "Mistério",
    10763: "Notícias",
    10764: "Reality",
    10765: "Ficção Científica & Fantasia",
    10766: "Novela",
    10767: "Talk Show",
    10768: "Guerra & Política",
    37:    "Faroeste",
}


def name_for(kind, gid):
    table = MOVIE_GENRES if kind == "movie" else TV_GENRES
    return table.get(int(gid)) if gid is not None else None
