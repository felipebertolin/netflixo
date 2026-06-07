// Helpers compartilhados
const API = {
  async list(params) {
    const qs = new URLSearchParams(params);
    const r = await fetch("/api/list?" + qs);
    return r.json();
  },
  async content(id) {
    const r = await fetch("/api/content/" + id);
    return r.json();
  },
  async groups(kind) {
    const r = await fetch("/api/groups?kind=" + encodeURIComponent(kind));
    return r.json();
  },
  async resolve(params) {
    const qs = new URLSearchParams(params);
    const r = await fetch("/api/resolve?" + qs);
    return r.json();
  },
  async history(limit = 20) {
    const r = await fetch("/api/history?limit=" + limit);
    return r.json();
  },
  async saveHistory(body) {
    const r = await fetch("/api/history", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return r.json();
  },
  async deleteHistory(params) {
    const qs = new URLSearchParams(params);
    const r = await fetch("/api/history?" + qs, { method: "DELETE" });
    return r.json();
  },
  async favorites() {
    const r = await fetch("/api/favorites");
    return r.json();
  },
  async addFavorite(contentId) {
    const r = await fetch("/api/favorites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content_id: contentId }),
    });
    return r.json();
  },
  async removeFavorite(contentId) {
    const r = await fetch("/api/favorites?content_id=" + contentId, { method: "DELETE" });
    return r.json();
  },
  async rows(kind) {
    const r = await fetch("/api/rows?kind=" + encodeURIComponent(kind));
    return r.json();
  },
};

const KIND_LABEL = { movie: "Filme", series: "Série", live: "Ao Vivo" };

function cardEl(item, { showProgress, onRemove, showKind, compact, subtitle } = {}) {
  const a = document.createElement("a");
  a.className = "card" + (compact ? " card-compact" : "");
  a.href = `/detail?id=${item.id}`;

  const posterUrl = item.poster_url;
  if (posterUrl) {
    const img = document.createElement("img");
    img.className = "poster";
    img.loading = "lazy";
    img.src = posterUrl;
    img.alt = item.title;
    img.onerror = () => {
      img.replaceWith(noPoster(item.title));
    };
    a.appendChild(img);
  } else {
    a.appendChild(noPoster(item.title));
  }

  if (item.completed) {
    const badge = document.createElement("div");
    badge.className = "badge-watched";
    badge.textContent = "✓ Visto";
    a.appendChild(badge);
  }

  if (onRemove) {
    const rm = document.createElement("button");
    rm.className = "card-remove";
    rm.textContent = "×";
    rm.title = "Remover";
    rm.onclick = (e) => {
      e.preventDefault(); e.stopPropagation();
      onRemove(item, a);
    };
    a.appendChild(rm);
  }

  const info = document.createElement("div");
  info.className = "info";
  const kindTag = showKind && KIND_LABEL[item.kind]
    ? ` <span class="kind-tag">(${KIND_LABEL[item.kind]})</span>` : "";
  const subLine = subtitle
    ? `<div class="ep-badge">${escapeHtml(subtitle)}</div>` : "";
  info.innerHTML = `
    <div class="title">${escapeHtml(item.tmdb_title || item.title)}${kindTag}</div>
    ${subLine}
    <div class="meta">
      <span>${item.year ?? ""}</span>
      <span class="rating">${item.rating ? "★ " + Number(item.rating).toFixed(1) : ""}</span>
    </div>
  `;
  a.appendChild(info);

  if (showProgress && item.duration > 0) {
    const pct = Math.min(100, (item.position / item.duration) * 100);
    const prog = document.createElement("div");
    prog.className = "progress";
    prog.innerHTML = `<div class="bar" style="width:${pct}%"></div>`;
    a.appendChild(prog);
  }

  return a;
}

function noPoster(title) {
  const d = document.createElement("div");
  d.className = "poster no-img";
  d.textContent = title;
  return d;
}

function escapeHtml(s) {
  if (s == null) return "";
  return String(s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function qs(name) {
  return new URLSearchParams(location.search).get(name);
}

function fmtTime(sec) {
  if (!sec || sec < 0) return "0:00";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
    : `${m}:${String(s).padStart(2, "0")}`;
}
