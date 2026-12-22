// Browser port of the Python core (src/osm_business_finder). Same rules, same
// shared/config.json; keep the two in step. Pure functions except the HTTP clients.

// ---------- text ----------
const TR_UPPER = { "İ": "i", "I": "ı" };

export function fold(text) {
  return String(text ?? "")
    .replace(/[İI]/g, (c) => TR_UPPER[c])
    .toLowerCase()
    .replace(/ı/g, "i")
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .trim();
}

export const contains = (hay, needle) => fold(hay).includes(fold(needle));

export function msg(cfg, key, lang, vars = {}) {
  const e = cfg.messages[key];
  const s = e[lang] ?? e.en;
  return s.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}

export class QueryError extends Error {}

// ---------- query ----------
const TAG_RE = /^([A-Za-z0-9_:]+)=([A-Za-z0-9_:\-]+|\*)$/;

export function parseTag(cfg, tag, lang) {
  const m = TAG_RE.exec(String(tag).trim());
  if (!m) throw new QueryError(msg(cfg, "bad_tag", lang, { value: tag }));
  return [m[1], m[2]];
}

export function categoryTags(cfg, ids, lang) {
  const byId = Object.fromEntries(cfg.categories.map((c) => [c.id, c]));
  if (ids.includes("all")) ids = Object.keys(byId); // special id: every category
  return ids.flatMap((id) => {
    if (!byId[id]) throw new QueryError(msg(cfg, "unknown_category", lang, { value: id }));
    return byId[id].tags.map((t) => parseTag(cfg, t, lang));
  });
}

// area: {type:"around", lat, lon, radiusKm} | {type:"admin", relationId, name}
export function buildQuery(cfg, area, tags, lang) {
  if (!tags.length) throw new QueryError(msg(cfg, "no_category", lang));
  let prelude = "", scope;
  if (area.type === "around") {
    const { lat, lon, radiusKm } = area;
    if (!(Math.abs(lat) <= 90 && Math.abs(lon) <= 180))
      throw new QueryError(msg(cfg, "coords_invalid", lang, { value: `${lat},${lon}` }));
    if (!(radiusKm > 0)) throw new QueryError(msg(cfg, "radius_invalid", lang));
    if (radiusKm > cfg.limits.max_radius_km)
      throw new QueryError(msg(cfg, "radius_too_large", lang, { max: cfg.limits.max_radius_km }));
    scope = `(around:${Math.round(radiusKm * 1000)},${lat.toFixed(6)},${lon.toFixed(6)})`;
  } else {
    prelude = `area(id:${3600000000 + Number(area.relationId)})->.a;\n`;
    scope = "(area.a)";
  }
  const seen = new Set();
  const lines = [];
  for (const [k, v] of tags) {
    const key = `${k}=${v}`;
    if (seen.has(key)) continue;
    seen.add(key);
    lines.push(`  nwr${v === "*" ? `["${k}"]` : `["${k}"="${v}"]`}${scope};`);
  }
  return `[out:json][timeout:${cfg.limits.overpass_timeout_s}];\n${prelude}(\n${lines.join("\n")}\n);\nout center tags;`;
}

// ---------- http ----------
// Same query within the TTL is answered from memory (kinder to public servers).
// Temporary overload; the same server often answers a few seconds later.
const BUSY_STATUS = new Set([429, 502, 503, 504]);
const overpassCache = new Map(); // query -> {t, elements}

export async function runOverpass(cfg, query, lang, log = () => {}) {
  const ttlMs = (cfg.limits.browser_cache_ttl_minutes ?? 60) * 60000;
  const hit = overpassCache.get(query);
  if (hit && Date.now() - hit.t < ttlMs) {
    log(msg(cfg, "from_cache", lang, { age: Math.max(1, Math.round((Date.now() - hit.t) / 60000)) }));
    return hit.elements;
  }
  let servers = cfg.servers.overpass;
  for (const wait of [0, ...cfg.limits.overpass_retry_waits_s]) {
    if (wait) {
      log(msg(cfg, "server_retry", lang, { wait }));
      await new Promise((r) => setTimeout(r, wait * 1000));
    }
    const busy = [];
    for (let i = 0; i < servers.length; i++) {
      const started = Date.now();
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), (cfg.limits.overpass_timeout_s + 15) * 1000);
      try {
        const res = await fetch(servers[i], {
          method: "POST",
          body: new URLSearchParams({ data: query }),
          signal: ctrl.signal,
        });
        const quick = Date.now() - started < cfg.limits.overpass_retry_if_within_s * 1000;
        if (quick && BUSY_STATUS.has(res.status)) busy.push(servers[i]);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        // 200 can still be an error: "remark" (query timeout), "error" (blocked client).
        if (!data || data.error || !Array.isArray(data.elements)) throw new Error(String(data?.error ?? ""));
        if (/error/i.test(data.remark || "")) throw new Error(data.remark);
        overpassCache.set(query, { t: Date.now(), elements: data.elements });
        return data.elements;
      } catch (_) {
        if (i < servers.length - 1) log(msg(cfg, "server_busy", lang, { server: new URL(servers[i]).host }));
      } finally {
        clearTimeout(timer);
      }
    }
    // Only quick "busy" answers are worth repeating (see clients.py).
    servers = busy;
    if (!servers.length) break;
  }
  throw new Error(msg(cfg, "all_servers_failed", lang));
}

// Nominatim usage policy: max 1 request/second, cache results.
let lastNominatim = 0;
const nominatimCache = new Map();

export async function geocode(cfg, text, lang, { boundaries = false } = {}) {
  const params = new URLSearchParams({ q: text, format: "jsonv2", limit: "8", "accept-language": lang });
  if (boundaries) { params.set("polygon_geojson", "1"); params.set("polygon_threshold", "0.0005"); }
  const url = `${cfg.servers.nominatim}/search?${params}`;
  if (!nominatimCache.has(url)) {
    const wait = lastNominatim + cfg.limits.nominatim_min_interval_s * 1000 - Date.now();
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    lastNominatim = Date.now();
    let data;
    try {
      const res = await fetch(url, { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error();
      data = await res.json();
    } catch (_) {
      throw new Error(msg(cfg, "geocoder_failed", lang));
    }
    nominatimCache.set(url, data);
  }
  const places = nominatimCache.get(url)
    .filter((r) => !boundaries || r.osm_type === "relation")
    .map((r) => ({
      name: r.display_name, lat: +r.lat, lon: +r.lon, osmType: r.osm_type, osmId: +r.osm_id,
      kind: r.addresstype || r.type || "", geojson: r.geojson || null,
    }));
  if (!places.length) throw new Error(msg(cfg, "place_not_found", lang, { value: text }));
  return places;
}

// ---------- model ----------
function collect(tags, keys) {
  const out = [];
  for (const k of keys)
    for (let p of String(tags[k] ?? "").split(";")) {
      p = p.trim();
      if (p && !out.includes(p)) out.push(p);
    }
  return out.join("; ");
}

function address(tags) {
  const j = (arr, sep) => arr.filter(Boolean).join(sep);
  const parts = [
    j([tags["addr:street"], tags["addr:housenumber"]], " "),
    tags["addr:neighbourhood"] || tags["addr:suburb"],
    tags["addr:district"],
    j([tags["addr:postcode"], tags["addr:city"] || tags["addr:province"]], " "),
  ];
  if (!parts.some(Boolean) && tags["addr:full"]) return tags["addr:full"];
  return j(parts, ", ");
}

export function categoryLabel(cfg, tags, lang) {
  for (const c of cfg.categories)
    for (const t of c.tags) {
      const [k, v] = t.split("=");
      if (tags[k] === v) return c.label[lang] ?? c.label.en;
    }
  for (const k of ["amenity", "shop", "craft", "office", "tourism", "healthcare", "leisure"])
    if (k in tags) return `${k}=${tags[k]}`;
  return "";
}

export function fromElement(cfg, el, lang) {
  const tags = el.tags || {};
  const pos = "lat" in el ? el : el.center;
  if (!pos) return null;
  const f = cfg.fields;
  const lat = +pos.lat, lon = +pos.lon;
  return {
    name: tags.name || "",
    category: categoryLabel(cfg, tags, lang),
    address: address(tags),
    lat, lon,
    gmaps_url: `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)},${lon.toFixed(6)}`,
    phone: collect(tags, f.phone),
    email: collect(tags, f.email),
    website: collect(tags, f.website),
    social: collect(tags, f.social),
    opening_hours: collect(tags, f.opening_hours),
    osm_id: `${el.type}/${el.id}`,
    osm_url: `https://www.openstreetmap.org/${el.type}/${el.id}`,
  };
}

// ---------- filters ----------
// filters: {name, onlyWithPhone, missing: Set, includeUnnamed}
export function validateFilters(cfg, f, lang) {
  if (f.onlyWithPhone && f.missing.has("phone")) throw new QueryError(msg(cfg, "conflicting_phone", lang));
}

export function matches(b, f) {
  if (!b.name && !f.includeUnnamed) return false;
  if (f.name && !contains(b.name, f.name)) return false;
  if (f.onlyWithPhone && !b.phone) return false;
  for (const m of f.missing) if (b[m]) return false;
  return true;
}

export function haversineM(lat1, lon1, lat2, lon2) {
  const R = 6371000, rad = Math.PI / 180;
  const dp = (lat2 - lat1) * rad, dl = (lon2 - lon1) * rad;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dl / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

const MERGEABLE = ["address", "phone", "email", "website", "social", "opening_hours"];
const richness = (b) => MERGEABLE.filter((k) => b[k]).length;

export function dedupe(items, distanceM) {
  const groups = new Map();
  const clustersInOrder = [];
  for (const b of items) {
    if (!b.name) { clustersInOrder.push([b]); continue; }
    const key = fold(b.name) + "\u0000" + b.category;
    if (!groups.has(key)) groups.set(key, []);
    const clusters = groups.get(key);
    const cl = clusters.find((c) => c.some((o) => haversineM(b.lat, b.lon, o.lat, o.lon) <= distanceM));
    if (cl) cl.push(b);
    else { const n = [b]; clusters.push(n); clustersInOrder.push(n); }
  }
  return clustersInOrder.map((cl) => {
    const primary = cl.reduce((a, b) => (richness(b) > richness(a) ? b : a));
    for (const o of cl) for (const k of MERGEABLE) if (!primary[k] && o[k]) primary[k] = o[k];
    return primary;
  });
}

// ---------- coverage ----------
// Share of named businesses that carry each field (see stats.py).
export function coverage(cfg, items) {
  const named = items.filter((b) => b.name);
  return {
    total: named.length,
    fields: Object.fromEntries(cfg.coverage_fields.map((f) => [f, named.filter((b) => b[f]).length])),
  };
}

export const percent = (count, total) => (total ? Math.round((100 * count) / total) : 0);

// ---------- search ----------
export async function search(cfg, { area, categories = [], rawTags = [], filters, merge = true, lang = "tr", log }) {
  validateFilters(cfg, filters, lang);
  const tags = [...categoryTags(cfg, categories, lang), ...rawTags.map((t) => parseTag(cfg, t, lang))];
  const query = buildQuery(cfg, area, tags, lang);
  const elements = await runOverpass(cfg, query, lang, log);
  let items = elements.map((e) => fromElement(cfg, e, lang)).filter(Boolean);
  // Merge first, then filter (see search.py): merged records carry all fields.
  if (merge) items = dedupe(items, cfg.limits.dedupe_distance_m);
  const cover = coverage(cfg, items); // before filtering, or "missing website" would always read 0%
  items = items.filter((b) => matches(b, filters));
  const total = items.length, max = cfg.limits.max_results;
  const warnings = total > max ? [msg(cfg, "too_many_results", lang, { total, max })] : [];
  return { businesses: items.slice(0, max), total, truncated: total > max, query, warnings, coverage: cover };
}
