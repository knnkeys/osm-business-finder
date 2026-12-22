import { geocode, msg, percent, search } from "./core.js";
import { exportData, FORMATS } from "./exporters.js";
import { UI } from "./i18n.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const state = {
  cfg: null,
  lang: localStorage.getItem("obf-lang") || (navigator.language?.startsWith("tr") ? "tr" : "en"),
  mode: "radius",
  point: null,         // {lat, lon}
  boundary: null,      // {relationId, name, geojson}
  results: [],
  coverage: null,      // field completeness of the searched area
  selectedCats: new Set(),
  columns: null,       // Set of column ids
};
// "server" when served by osm-business-finder-web (Python core does the work),
// "browser" on static hosting such as GitHub Pages.
let backend = "browser";
async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail;
    try { detail = (await res.json()).detail; } catch (_) { /* not JSON */ }
    throw new Error(typeof detail === "string" ? detail : `HTTP ${res.status}`);
  }
  return res;
}
const postJson = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const t = (k, ...a) => (typeof UI[state.lang][k] === "function" ? UI[state.lang][k](...a) : UI[state.lang][k]);

// ---------- map ----------
const map = L.map("map", { zoomControl: true }).setView([39.0, 35.0], 6);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
const cluster = L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 45 });
map.addLayer(cluster);
let centerHandle = null, edgeHandle = null, radiusCircle = null, boundaryLayer = null;
const markers = [];

const handleIcon = (cls) => L.divIcon({ className: `area-handle ${cls}`, iconSize: [16, 16], iconAnchor: [8, 8] });

// Point on the circle's east edge, radiusKm away from the centre.
function edgeLatLng(lat, lon, radiusKm) {
  const dLon = (radiusKm * 1000) / (111320 * Math.cos((lat * Math.PI) / 180));
  return L.latLng(lat, lon + dLon);
}

function clampRadius(km) {
  const max = state.cfg.limits.max_radius_km;
  return Math.min(Math.max(km, 0.1), max);
}

// Keep circle + edge handle in step with state.point and the radius input.
function syncCircle() {
  const r = parseFloat($("radius").value) || 0;
  const { lat, lon } = state.point;
  radiusCircle.setLatLng([lat, lon]).setRadius(r * 1000);
  edgeHandle.setLatLng(edgeLatLng(lat, lon, r));
  edgeHandle.setTooltipContent(`${r.toFixed(r < 10 ? 1 : 0)} km`);
}

function drawArea() {
  [centerHandle, edgeHandle, radiusCircle, boundaryLayer].forEach((l) => l && map.removeLayer(l));
  centerHandle = edgeHandle = radiusCircle = boundaryLayer = null;
  if (state.mode === "radius" && state.point) {
    const { lat, lon } = state.point;
    radiusCircle = L.circle([lat, lon], { radius: 1, color: "#1f6f5c", weight: 2, fillOpacity: 0.06, interactive: false }).addTo(map);

    // Drag the centre to move the circle.
    centerHandle = L.marker([lat, lon], { draggable: true, icon: handleIcon("center"), zIndexOffset: 1000, keyboard: false }).addTo(map);
    centerHandle.on("drag", (e) => {
      const p = e.target.getLatLng();
      state.point = { lat: p.lat, lon: p.lng };
      $("lat").value = p.lat.toFixed(6);
      $("lon").value = p.lng.toFixed(6);
      syncCircle();
    });

    // Drag the edge to grow / shrink the radius.
    edgeHandle = L.marker([lat, lon], { draggable: true, icon: handleIcon("edge"), zIndexOffset: 1000, keyboard: false })
      .bindTooltip("", { permanent: true, direction: "right", offset: [10, 0], className: "radius-tip" })
      .addTo(map);
    edgeHandle.on("drag", (e) => {
      const km = clampRadius(map.distance([state.point.lat, state.point.lon], e.target.getLatLng()) / 1000);
      $("radius").value = km < 10 ? km.toFixed(1) : km.toFixed(0);
      syncCircle();
    });
    edgeHandle.on("dragend", syncCircle); // snap back onto the circle (e.g. past the max)
    syncCircle();
  } else if (state.mode === "boundary" && state.boundary?.geojson) {
    boundaryLayer = L.geoJSON(state.boundary.geojson, { style: { color: "#1f6f5c", weight: 2, fillOpacity: 0.05 } }).addTo(map);
  }
}

function setPoint(lat, lon, { fly = false } = {}) {
  state.point = { lat, lon };
  $("lat").value = lat.toFixed(6);
  $("lon").value = lon.toFixed(6);
  drawArea();
  if (fly) map.fitBounds(radiusCircle.getBounds(), { padding: [40, 40], maxZoom: 15 });
}

map.on("click", (e) => {
  if (state.mode !== "radius") return;
  setPoint(e.latlng.lat, e.latlng.lng);
});

// ---------- i18n ----------
function applyLang() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === state.lang)));
  updateThemeBtn();
  $("placeInput").placeholder = state.mode === "boundary" ? t("placeSearchBoundary") : t("placeSearch");
  $("catFilter").placeholder = t("categoryFilter");
  $("rawTags").placeholder = `${t("rawTags")}: shop=bakery, craft=*`;
  $("nameFilter").placeholder = t("nameFilter");
  $("radiusFields").title = t("mapHint");
  if (state.boundary) $("boundaryInfo").textContent = `${t("selectedBoundary")}: ${state.boundary.name}`;
  renderCategories();
  renderColumns();
  if (state.results.length) renderResults();
  renderCoverage();
  $("backendMode").textContent = backend === "server" ? t("modeServer") : t("modeBrowser");
}

// ---------- theme ----------
const root = document.documentElement;
function updateThemeBtn() {
  // The button names the theme you switch *to*.
  const dark = root.dataset.theme === "dark";
  $("themeBtn").textContent = dark ? t("themeLight") : t("themeDark");
  $("themeBtn").setAttribute("aria-pressed", String(dark));
}
$("themeBtn").addEventListener("click", () => {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("obf-theme", root.dataset.theme);
  updateThemeBtn();
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
  if (localStorage.getItem("obf-theme")) return; // user's explicit choice wins
  root.dataset.theme = e.matches ? "dark" : "light";
  updateThemeBtn();
});

document.querySelectorAll(".lang button").forEach((b) =>
  b.addEventListener("click", () => {
    state.lang = b.dataset.lang;
    localStorage.setItem("obf-lang", state.lang);
    applyLang();
  }));

// ---------- area mode & place search ----------
document.querySelectorAll('input[name="mode"]').forEach((r) =>
  r.addEventListener("change", () => {
    state.mode = r.value;
    $("radiusFields").hidden = state.mode !== "radius";
    $("boundaryFields").hidden = state.mode !== "boundary";
    $("placeResults").hidden = true;
    applyLang();
    drawArea();
  }));

["lat", "lon"].forEach((id) => $(id).addEventListener("change", () => {
  const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
  if (Number.isFinite(lat) && Number.isFinite(lon)) setPoint(lat, lon, { fly: true });
}));
$("radius").addEventListener("input", () => { if (radiusCircle) syncCircle(); });
$("radius").addEventListener("change", () => {
  const v = parseFloat($("radius").value);
  if (Number.isFinite(v)) $("radius").value = clampRadius(v);
  if (radiusCircle) syncCircle();
});

async function placeSearch() {
  const q = $("placeInput").value.trim();
  if (!q) return;
  const list = $("placeResults");
  setStatus("…");
  try {
    const boundaries = state.mode === "boundary";
    const places = backend === "server"
      ? await (await api(`/api/geocode?${new URLSearchParams({ q, boundaries, lang: state.lang })}`)).json()
      : await geocode(state.cfg, q, state.lang, { boundaries });
    if (!places.length) throw new Error(t("chooseBoundary"));
    list.innerHTML = places.map((p, i) =>
      `<li><button type="button" data-i="${i}">${esc(p.name)} <small>(${esc(p.kind)})</small></button></li>`).join("");
    list.hidden = false;
    list.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      const p = places[+b.dataset.i];
      list.hidden = true;
      if (state.mode === "boundary") {
        state.boundary = { relationId: p.osmId, name: p.name, geojson: p.geojson };
        $("boundaryInfo").textContent = `${t("selectedBoundary")}: ${p.name}`;
        drawArea();
        if (boundaryLayer) map.fitBounds(boundaryLayer.getBounds());
        else map.setView([p.lat, p.lon], 11);
      } else {
        setPoint(p.lat, p.lon, { fly: true });
      }
    }));
    setStatus("");
  } catch (e) {
    list.hidden = true;
    setStatus(e.message, "error");
  }
}
$("placeBtn").addEventListener("click", placeSearch);
$("placeInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); placeSearch(); } });

// ---------- categories ----------
const openGroups = new Set();

function visibleCategories() {
  const { cfg, lang } = state;
  const filter = $("catFilter").value.trim().toLocaleLowerCase(lang);
  return cfg.categories.filter((c) => !filter ||
    (c.label[lang] + " " + c.label.en + " " + c.tags.join(" ")).toLocaleLowerCase(lang).includes(filter));
}

function renderCategories() {
  const { cfg, lang } = state;
  const filtering = !!$("catFilter").value.trim();
  const visible = visibleCategories();
  $("categories").innerHTML = cfg.category_groups.map((g) => {
    const cats = visible.filter((c) => c.group === g.id);
    if (!cats.length) return "";
    const n = cats.filter((c) => state.selectedCats.has(c.id)).length;
    const open = filtering || openGroups.has(g.id) ? " open" : "";
    return `<details data-group="${g.id}"${open}><summary>
        <input type="checkbox" class="group-check" data-group="${g.id}" aria-label="${esc(g.label[lang])}"${n === cats.length ? " checked" : ""} data-partial="${n > 0 && n < cats.length}">
        ${esc(g.label[lang])} ${n ? `<small class="muted">(${n}/${cats.length})</small>` : ""}</summary>
      <div class="items">${cats.map((c) =>
        `<label class="check" title="${esc(c.tags.join(", "))}"><input type="checkbox" value="${c.id}"${state.selectedCats.has(c.id) ? " checked" : ""}> <span>${esc(c.label[lang])}</span></label>`).join("")}</div></details>`;
  }).join("");

  const root = $("categories");
  root.querySelectorAll(".group-check").forEach((gc) => {
    gc.indeterminate = gc.dataset.partial === "true";
    gc.addEventListener("click", (e) => e.stopPropagation()); // don't toggle <details>
    gc.addEventListener("change", () => {
      const ids = visibleCategories().filter((c) => c.group === gc.dataset.group).map((c) => c.id);
      ids.forEach((id) => (gc.checked ? state.selectedCats.add(id) : state.selectedCats.delete(id)));
      renderCategories();
    });
  });
  root.querySelectorAll(".items input").forEach((i) => i.addEventListener("change", () => {
    i.checked ? state.selectedCats.add(i.value) : state.selectedCats.delete(i.value);
    renderCategories();
  }));
  root.querySelectorAll("details").forEach((d) => d.addEventListener("toggle", () => {
    if (!filtering) d.open ? openGroups.add(d.dataset.group) : openGroups.delete(d.dataset.group);
  }));
  updateCatCount();
}
const updateCatCount = () => {
  const n = state.selectedCats.size, total = state.cfg.categories.length;
  $("catCount").textContent = n ? (n === total ? t("allSelected") : t("selectedCount", n)) : "";
};
$("catFilter").addEventListener("input", renderCategories);
$("catAll").addEventListener("click", () => { visibleCategories().forEach((c) => state.selectedCats.add(c.id)); renderCategories(); });
$("catClear").addEventListener("click", () => { state.selectedCats.clear(); $("catFilter").value = ""; renderCategories(); });

// ---------- columns ----------
function renderColumns() {
  const { cfg, lang } = state;
  if (!state.columns) state.columns = new Set(cfg.columns.filter((c) => c.default).map((c) => c.id));
  $("columns").innerHTML = cfg.columns.map((c) =>
    `<label class="check"><input type="checkbox" value="${c.id}"${state.columns.has(c.id) ? " checked" : ""}${c.required ? " disabled" : ""}> <span>${esc(c.label[lang])}</span></label>`).join("") +
    `<p class="hint cols-note">${esc(t("coordsNote"))}</p>`;
  $("columns").querySelectorAll("input").forEach((i) => i.addEventListener("change", () => {
    i.checked ? state.columns.add(i.value) : state.columns.delete(i.value);
    renderTable();
  }));
}
const activeColumns = () => state.cfg.columns
  .filter((c) => state.columns.has(c.id))
  .map((c) => ({ id: c.id, label: c.label[state.lang], link: !!c.link }));

// ---------- search ----------
function setStatus(text, kind = "") {
  const s = $("status");
  s.textContent = text;
  s.className = "status" + (kind ? " " + kind : "");
}

$("searchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const { cfg, lang } = state;
  let area;
  if (state.mode === "radius") {
    if (!state.point) return setStatus(t("pickPoint"), "error");
    area = { type: "around", lat: state.point.lat, lon: state.point.lon, radiusKm: parseFloat($("radius").value) };
  } else {
    if (!state.boundary) return setStatus(t("chooseBoundary"), "error");
    area = { type: "admin", relationId: state.boundary.relationId, name: state.boundary.name };
  }
  const filters = {
    name: $("nameFilter").value.trim(),
    onlyWithPhone: $("onlyPhone").checked,
    missing: new Set([...document.querySelectorAll('input[name="missing"]:checked')].map((i) => i.value)),
    includeUnnamed: $("includeUnnamed").checked,
  };
  const rawTags = $("rawTags").value.split(",").map((s) => s.trim()).filter(Boolean);

  const btn = $("searchBtn");
  btn.disabled = true;
  btn.textContent = t("searching");
  setStatus(t("searching"));
  try {
    const req = { area, categories: [...state.selectedCats], rawTags, filters, merge: $("mergeDup").checked, lang };
    const r = backend === "server"
      ? await (await postJson("/api/search", { ...req, filters: { ...filters, missing: [...filters.missing] } })).json()
      : await search(cfg, { ...req, log: (m) => setStatus(m, "warn") });
    state.results = r.businesses;
    state.coverage = r.coverage;
    renderResults();
    renderCoverage();
    if (r.warnings.length) setStatus(r.warnings.join(" "), "warn");
    else setStatus(r.businesses.length ? t("found", r.businesses.length) : t("noResults"));
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = t("search");
  }
});

// ---------- results ----------
function popupHtml(b) {
  const L_ = state.cfg.columns.reduce((a, c) => ({ ...a, [c.id]: c.label[state.lang] }), {});
  const rows = ["address", "phone", "email", "website", "social", "opening_hours"]
    .filter((k) => b[k])
    .map((k) => {
      const v = /^https?:\/\//.test(b[k]) ? `<a href="${esc(b[k])}" target="_blank" rel="noopener">${esc(b[k])}</a>` : esc(b[k]);
      return `<dt>${esc(L_[k])}</dt><dd>${v}</dd>`;
    }).join("");
  return `<div class="popup"><h3>${esc(b.name || "—")}</h3><div class="cat">${esc(b.category)}</div>
    ${rows ? `<dl>${rows}</dl>` : ""}
    <div class="links"><a href="${esc(b.gmaps_url)}" target="_blank" rel="noopener">${t("openGmaps")}</a>
    <a href="${esc(b.osm_url)}" target="_blank" rel="noopener">${t("openOsm")}</a></div></div>`;
}

function renderResults() {
  cluster.clearLayers();
  markers.length = 0;
  for (const b of state.results) {
    const m = L.marker([b.lat, b.lon], { title: b.name }).bindPopup(() => popupHtml(b), { maxWidth: 320 });
    markers.push(m);
  }
  cluster.addLayers(markers);
  if (markers.length) map.fitBounds(cluster.getBounds(), { padding: [30, 30], maxZoom: 16 });
  $("resultCount").textContent = state.results.length ? `(${state.results.length})` : "";
  $("exportSection").hidden = !state.results.length;
  renderTable();
}

// How complete OSM is here: tells how far a "without website" result can be trusted.
function renderCoverage() {
  const { cfg, lang, coverage: c } = state;
  $("coverage").hidden = !c?.total;
  if (!c?.total) return;
  const label = Object.fromEntries(cfg.columns.map((x) => [x.id, x.label[lang]]));
  $("coverage").innerHTML = `<span class="cov-title">${esc(msg(cfg, "coverage_title", lang, { total: c.total }))}</span>` +
    Object.entries(c.fields).map(([f, n]) =>
      `<span class="cov" title="${n} / ${c.total}">${esc(label[f])} <b>${lang === "tr" ? "%" : ""}${percent(n, c.total)}${lang === "tr" ? "" : "%"}</b></span>`).join("");
}

const shortUrl = (v) => String(v).replace(/^https?:\/\/(www\.)?/i, "").replace(/\/$/, "");

// Display form of a cell; exports always use the raw value.
function cellHtml(c, v) {
  if (v === "" || v == null) return "";
  if (c.id === "lat" || c.id === "lon") return Number(v).toFixed(5);
  if (c.id === "gmaps_url") return `<a href="${esc(v)}" target="_blank" rel="noopener">${t("openGmaps")}</a>`;
  if (c.id === "osm_url") return `<a href="${esc(v)}" target="_blank" rel="noopener">${t("openOsm")}</a>`;
  if (c.id === "website" || c.id === "social")
    return String(v).split("; ").map((u) => /^https?:\/\//i.test(u)
      ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(shortUrl(u))}</a>` : esc(u)).join("<br>");
  if (c.id === "email") return String(v).split("; ").map((m) => `<a href="mailto:${esc(m)}">${esc(m)}</a>`).join("<br>");
  if (c.id === "phone") return String(v).split("; ").map(esc).join("<br>");
  return esc(v);
}

// Position is on the map and behind the Google Maps link, so the on-screen
// table skips raw coordinates; exports still include them when selected.
const TABLE_HIDDEN = new Set(["lat", "lon"]);

function renderTable() {
  const cols = activeColumns().filter((c) => !TABLE_HIDDEN.has(c.id));
  const table = $("table");
  table.tHead.innerHTML = `<tr>${cols.map((c) => `<th class="c-${c.id}">${esc(c.label)}</th>`).join("")}</tr>`;
  table.tBodies[0].innerHTML = state.results.map((b, i) => `<tr data-i="${i}">${cols.map((c) =>
    `<td class="c-${c.id}" title="${esc(b[c.id] ?? "")}">${cellHtml(c, b[c.id])}</td>`).join("")}</tr>`).join("");
}

$("table").tBodies[0].addEventListener("click", (e) => {
  if (e.target.closest("a")) return;
  const tr = e.target.closest("tr");
  if (!tr) return;
  const m = markers[+tr.dataset.i];
  cluster.zoomToShowLayer(m, () => m.openPopup());
});

// ---------- export ----------
// Close the columns dropdown on an outside click or Escape.
document.addEventListener("click", (e) => {
  const dd = document.querySelector(".dropdown[open]");
  if (dd && !dd.contains(e.target)) dd.open = false;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelector(".dropdown[open]")?.removeAttribute("open");
});
$("format").addEventListener("change", () => { $("delimiter").hidden = $("format").value !== "csv"; });

$("downloadBtn").addEventListener("click", async () => {
  const fmt = $("format").value;
  const btn = $("downloadBtn");
  btn.disabled = true;
  btn.textContent = t("preparing");
  try {
    const columns = activeColumns();
    const blob = backend === "server"
      ? await (await postJson("/api/export", {
          format: fmt, items: state.results, columns: columns.map((c) => c.id),
          lang: state.lang, delimiter: $("delimiter").value,
        })).blob()
      : await exportData(fmt, {
          items: state.results, columns, lang: state.lang,
          attribution: state.cfg.attribution, delimiter: $("delimiter").value,
        });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `isletmeler-${new Date().toISOString().slice(0, 10)}.${FORMATS[fmt].ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) {
    setStatus(e.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = t("download");
  }
});

// ---------- boot ----------
(async () => {
  try {
    const h = await fetch("/api/health");
    if (h.ok && (await h.json()).ok) backend = "server";
  } catch (_) { /* static hosting */ }
  state.cfg = await (await fetch("../shared/config.json")).json();
  $("radius").value = state.cfg.limits.default_radius_km;
  $("radius").max = state.cfg.limits.max_radius_km;
  applyLang();
})().catch((e) => setStatus(String(e), "error"));
