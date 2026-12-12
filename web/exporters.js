// Export formats for the browser build. Heavy libraries (ExcelJS, sql.js) are
// loaded from a CDN only when their format is chosen.

const EXCELJS_URL = "https://cdn.jsdelivr.net/npm/exceljs@4.4.0/dist/exceljs.min.js";
const SQLJS_BASE = "https://cdnjs.cloudflare.com/ajax/libs/sql.js/1.10.3/";

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve();
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.appendChild(s);
  });
}

export const FORMATS = {
  xlsx: { ext: "xlsx", mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
  csv: { ext: "csv", mime: "text/csv;charset=utf-8" },
  json: { ext: "json", mime: "application/json" },
  geojson: { ext: "geojson", mime: "application/geo+json" },
  kml: { ext: "kml", mime: "application/vnd.google-earth.kml+xml" },
  vcf: { ext: "vcf", mime: "text/vcard;charset=utf-8" },
  sqlite: { ext: "sqlite", mime: "application/vnd.sqlite3" },
  html: { ext: "html", mime: "text/html;charset=utf-8" },
  md: { ext: "md", mime: "text/markdown;charset=utf-8" },
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const isUrl = (v) => /^https?:\/\//i.test(String(v));

// Cells starting with = + - @ can run as formulas in spreadsheet apps.
// Plain numbers/phones like "+90 246 ..." are harmless and left as is.
function csvSafe(v) {
  const s = String(v ?? "");
  if (/^[=+\-@\t\r]/.test(s) && !/^[+\-]?[\d\s().\/-]+$/.test(s)) return "'" + s;
  return s;
}

/** ctx: {items, columns: [{id, label, link}], lang, attribution, delimiter} */
export async function exportData(format, ctx) {
  const fn = { xlsx, csv, json, geojson, kml, vcf, sqlite, html, md }[format];
  return new Blob([await fn(ctx)], { type: FORMATS[format].mime });
}

function csv({ items, columns, delimiter = ",", attribution }) {
  const q = (v) => {
    const s = csvSafe(v);
    return /[",;\n\r]/.test(s) || s.includes(delimiter) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [columns.map((c) => q(c.label)).join(delimiter)];
  for (const b of items) lines.push(columns.map((c) => q(b[c.id])).join(delimiter));
  lines.push("", q(attribution));
  return "﻿" + lines.join("\r\n") + "\r\n"; // BOM so Excel reads UTF-8
}

async function xlsx({ items, columns, attribution, lang }) {
  await loadScript(EXCELJS_URL);
  const wb = new window.ExcelJS.Workbook();
  const ws = wb.addWorksheet(lang === "tr" ? "İşletmeler" : "Businesses", { views: [{ state: "frozen", ySplit: 1 }] });
  ws.columns = columns.map((c) => {
    const longest = Math.max(c.label.length, ...items.map((b) => String(b[c.id] ?? "").length));
    return { header: c.label, key: c.id, width: Math.min(Math.max(longest + 2, 10), 60) };
  });
  ws.getRow(1).font = { bold: true };
  ws.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: columns.length } };
  for (const b of items) {
    const row = ws.addRow(Object.fromEntries(columns.map((c) => [c.id, b[c.id] ?? ""])));
    columns.forEach((c, i) => {
      const v = b[c.id];
      if (c.link && isUrl(v)) {
        const cell = row.getCell(i + 1);
        cell.value = { text: v, hyperlink: v };
        cell.font = { color: { argb: "FF0563C1" }, underline: true };
      }
    });
  }
  const src = wb.addWorksheet(lang === "tr" ? "Kaynak" : "Source");
  src.addRow([attribution]);
  src.addRow(["https://www.openstreetmap.org/copyright"]);
  return wb.xlsx.writeBuffer();
}

function json({ items, columns, attribution }) {
  return JSON.stringify({
    attribution,
    generated: new Date().toISOString(),
    count: items.length,
    items: items.map((b) => Object.fromEntries(columns.map((c) => [c.id, b[c.id] ?? ""]))),
  }, null, 2);
}

function geojson({ items, columns, attribution }) {
  const props = columns.filter((c) => c.id !== "lat" && c.id !== "lon");
  return JSON.stringify({
    type: "FeatureCollection",
    attribution,
    features: items.map((b) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [b.lon, b.lat] },
      properties: Object.fromEntries(props.map((c) => [c.id, b[c.id] ?? ""])),
    })),
  }, null, 2);
}

function kml({ items, columns, attribution }) {
  const rest = columns.filter((c) => !["name", "lat", "lon"].includes(c.id));
  const pm = items.map((b) => `  <Placemark>
    <name>${esc(b.name)}</name>
    <description>${esc(rest.filter((c) => b[c.id]).map((c) => `${c.label}: ${b[c.id]}`).join("\n"))}</description>
    <ExtendedData>${rest.map((c) => `<Data name="${c.id}"><value>${esc(b[c.id])}</value></Data>`).join("")}</ExtendedData>
    <Point><coordinates>${b.lon},${b.lat},0</coordinates></Point>
  </Placemark>`).join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>osm-business-finder</name>
  <description>${esc(attribution)}</description>
${pm}
</Document>
</kml>
`;
}

function vcf({ items, columns, attribution }) {
  const want = new Set(columns.map((c) => c.id));
  const v = (s) => String(s ?? "").replace(/\\/g, "\\\\").replace(/[,;]/g, (m) => "\\" + m).replace(/\n/g, "\\n");
  const split = (s) => String(s ?? "").split("; ").filter(Boolean);
  return items.map((b) => {
    const L = ["BEGIN:VCARD", "VERSION:3.0", `FN:${v(b.name)}`, `ORG:${v(b.name)}`];
    L.push(`NOTE:${v(want.has("category") && b.category ? `${b.category} — ${attribution}` : attribution)}`);
    if (want.has("phone")) split(b.phone).forEach((p) => L.push(`TEL;TYPE=WORK,VOICE:${v(p)}`));
    if (want.has("email")) split(b.email).forEach((e) => L.push(`EMAIL;TYPE=INTERNET:${v(e)}`));
    if (want.has("website")) split(b.website).forEach((u) => L.push(`URL:${v(u)}`));
    if (want.has("address") && b.address) L.push(`ADR;TYPE=WORK:;;${v(b.address)};;;;`);
    L.push(`GEO:${b.lat};${b.lon}`, "END:VCARD");
    return L.join("\r\n");
  }).join("\r\n") + "\r\n";
}

async function sqlite({ items, columns, attribution }) {
  await loadScript(SQLJS_BASE + "sql-wasm.js");
  const SQL = await window.initSqlJs({ locateFile: (f) => SQLJS_BASE + f });
  const db = new SQL.Database();
  const type = (id) => (id === "lat" || id === "lon" ? "REAL" : "TEXT");
  db.run(`CREATE TABLE businesses (${columns.map((c) => `"${c.id}" ${type(c.id)}`).join(", ")})`);
  const stmt = db.prepare(`INSERT INTO businesses VALUES (${columns.map(() => "?").join(",")})`);
  for (const b of items) stmt.run(columns.map((c) => b[c.id] ?? ""));
  stmt.free();
  db.run("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)");
  db.run("INSERT INTO meta VALUES ('attribution', ?), ('generated', ?)", [attribution, new Date().toISOString()]);
  const out = db.export();
  db.close();
  return out;
}

function html({ items, columns, attribution, lang }) {
  const cell = (c, v) => (c.link && isUrl(v) ? `<a href="${esc(v)}" target="_blank" rel="noopener">${esc(v)}</a>` : esc(v));
  return `<!DOCTYPE html>
<html lang="${lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>osm-business-finder</title>
<style>body{font:14px system-ui,sans-serif;margin:24px;color:#1b1f24}table{border-collapse:collapse;width:100%}
th,td{border:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f3f4f6;position:sticky;top:0}
tr:nth-child(even) td{background:#fafbfc}a{color:#0969da}footer{margin-top:16px;color:#57606a}</style></head>
<body><h1>osm-business-finder</h1><p>${items.length}</p>
<table><thead><tr>${columns.map((c) => `<th>${esc(c.label)}</th>`).join("")}</tr></thead>
<tbody>${items.map((b) => `<tr>${columns.map((c) => `<td>${cell(c, b[c.id])}</td>`).join("")}</tr>`).join("\n")}</tbody></table>
<footer>${esc(attribution)} — <a href="https://www.openstreetmap.org/copyright">ODbL</a></footer></body></html>
`;
}

function md({ items, columns, attribution }) {
  const c = (v) => String(v ?? "").replace(/\|/g, "\\|").replace(/\n/g, " ");
  return [
    `| ${columns.map((x) => c(x.label)).join(" | ")} |`,
    `| ${columns.map(() => "---").join(" | ")} |`,
    ...items.map((b) => `| ${columns.map((x) => c(b[x.id])).join(" | ")} |`),
    "", `_${attribution}_`, "",
  ].join("\n");
}
