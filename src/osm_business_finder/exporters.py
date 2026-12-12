"""Export Business records to xlsx, csv, json, geojson, kml, vcf, sqlite, html, md.

Mirrors web/exporters.js so the CLI, the server and the browser build write
the same files. Only xlsx needs a third-party library (openpyxl).
"""

from __future__ import annotations

import csv
import html as html_mod
import io
import json
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from .config import load_config
from .model import Business

FORMATS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
    "geojson": "application/geo+json",
    "kml": "application/vnd.google-earth.kml+xml",
    "vcf": "text/vcard; charset=utf-8",
    "sqlite": "application/vnd.sqlite3",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}
BINARY_FORMATS = {"xlsx", "sqlite"}
EXTENSIONS = {"xls": "xlsx", "xlsx": "xlsx", "csv": "csv", "json": "json", "geojson": "geojson",
              "kml": "kml", "vcf": "vcf", "vcard": "vcf", "sqlite": "sqlite", "db": "sqlite",
              "sqlite3": "sqlite", "html": "html", "htm": "html", "md": "md", "markdown": "md"}


@dataclass(frozen=True)
class Column:
    id: str
    label: str
    link: bool = False


def resolve_columns(ids: list[str] | None = None, lang: str = "tr") -> list[Column]:
    """Columns in config order. None means the config defaults; name/category are always kept."""
    cfg_cols = load_config()["columns"]
    known = {c["id"] for c in cfg_cols}
    if ids is not None:
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise ValueError(f"Unknown column(s): {', '.join(unknown)}. Known: {', '.join(sorted(known))}")
    wanted = set(ids) if ids is not None else {c["id"] for c in cfg_cols if c.get("default")}
    wanted |= {c["id"] for c in cfg_cols if c.get("required")}
    return [Column(c["id"], c["label"].get(lang, c["label"]["en"]), bool(c.get("link")))
            for c in cfg_cols if c["id"] in wanted]


def format_for_path(path: str | Path) -> str | None:
    return EXTENSIONS.get(Path(path).suffix.lower().lstrip("."))


def export(fmt: str, items: list[Business], columns: list[Column], *, lang: str = "tr",
           delimiter: str = ",") -> bytes:
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format: {fmt}. Use one of: {', '.join(FORMATS)}")
    attribution = load_config()["attribution"]
    fn = {"xlsx": _xlsx, "csv": _csv, "json": _json, "geojson": _geojson, "kml": _kml,
          "vcf": _vcf, "sqlite": _sqlite, "html": _html, "md": _md}[fmt]
    return fn(items, columns, lang=lang, attribution=attribution, delimiter=delimiter)


def write(path: str | Path, items: list[Business], columns: list[Column], *, fmt: str | None = None,
          lang: str = "tr", delimiter: str = ",") -> str:
    fmt = fmt or format_for_path(path)
    if not fmt:
        raise ValueError(f"Cannot tell the format from '{path}'. Use one of: {', '.join(FORMATS)}")
    Path(path).write_bytes(export(fmt, items, columns, lang=lang, delimiter=delimiter))
    return fmt


# ---------------------------------------------------------------- helpers
def _val(b: Business, col: str):
    v = getattr(b, col)
    return "" if v is None else v


def _is_url(v) -> bool:
    return isinstance(v, str) and re.match(r"^https?://", v, re.I) is not None


def _split(v: str) -> list[str]:
    return [p for p in str(v).split("; ") if p]


_SAFE_NUMBERISH = re.compile(r"^[+\-]?[\d\s().\/-]+$")


def _cell_safe(v) -> str:
    """Neutralise spreadsheet formulas (=, +, -, @). Phone-like values stay as they are."""
    s = str(v)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _SAFE_NUMBERISH.match(s):
        return "'" + s
    return s


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- formats
def _csv(items, columns, *, delimiter, attribution, **_):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    w.writerow([c.label for c in columns])
    for b in items:
        w.writerow([_cell_safe(_val(b, c.id)) for c in columns])
    w.writerow([])
    w.writerow([attribution])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel reads Turkish characters


def _xlsx(items, columns, *, lang, attribution, **_):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "İşletmeler" if lang == "tr" else "Businesses"
    ws.append([c.label for c in columns])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    link_font = Font(color="0563C1", underline="single")
    for b in items:
        ws.append([_cell_safe(_val(b, c.id)) if isinstance(_val(b, c.id), str) else _val(b, c.id)
                   for c in columns])
        row = ws.max_row
        for i, c in enumerate(columns, start=1):
            v = _val(b, c.id)
            if c.link and _is_url(v):
                cell = ws.cell(row=row, column=i)
                cell.hyperlink = v
                cell.font = link_font
    for i, c in enumerate(columns, start=1):
        longest = max([len(c.label)] + [len(str(_val(b, c.id))) for b in items])
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest + 2, 10), 60)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(ws.max_row, 1)}"
    src = wb.create_sheet("Kaynak" if lang == "tr" else "Source")
    src.append([attribution])
    src.append(["https://www.openstreetmap.org/copyright"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _json(items, columns, *, attribution, **_):
    data = {
        "attribution": attribution,
        "generated": _now(),
        "count": len(items),
        "items": [{c.id: _val(b, c.id) for c in columns} for b in items],
    }
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def _geojson(items, columns, *, attribution, **_):
    props = [c for c in columns if c.id not in ("lat", "lon")]
    data = {
        "type": "FeatureCollection",
        "attribution": attribution,
        "features": [{
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [b.lon, b.lat]},
            "properties": {c.id: _val(b, c.id) for c in props},
        } for b in items],
    }
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def _kml(items, columns, *, attribution, **_):
    rest = [c for c in columns if c.id not in ("name", "lat", "lon")]
    marks = []
    for b in items:
        desc = "\n".join(f"{c.label}: {_val(b, c.id)}" for c in rest if _val(b, c.id))
        data = "".join(f'<Data name="{c.id}"><value>{xml_escape(str(_val(b, c.id)))}</value></Data>' for c in rest)
        marks.append(f"""  <Placemark>
    <name>{xml_escape(b.name)}</name>
    <description>{xml_escape(desc)}</description>
    <ExtendedData>{data}</ExtendedData>
    <Point><coordinates>{b.lon},{b.lat},0</coordinates></Point>
  </Placemark>""")
    body = "\n".join(marks)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>osm-business-finder</name>
  <description>{xml_escape(attribution)}</description>
{body}
</Document>
</kml>
""".encode("utf-8")


def _vcf(items, columns, *, attribution, **_):
    want = {c.id for c in columns}

    def v(s) -> str:
        return (str(s).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n"))

    cards = []
    for b in items:
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{v(b.name)}", f"ORG:{v(b.name)}"]
        note = f"{b.category} — {attribution}" if "category" in want and b.category else attribution
        lines.append(f"NOTE:{v(note)}")
        if "phone" in want:
            lines += [f"TEL;TYPE=WORK,VOICE:{v(p)}" for p in _split(b.phone)]
        if "email" in want:
            lines += [f"EMAIL;TYPE=INTERNET:{v(e)}" for e in _split(b.email)]
        if "website" in want:
            lines += [f"URL:{v(u)}" for u in _split(b.website)]
        if "address" in want and b.address:
            lines.append(f"ADR;TYPE=WORK:;;{v(b.address)};;;;")
        lines += [f"GEO:{b.lat};{b.lon}", "END:VCARD"]
        cards.append("\r\n".join(lines))
    return ("\r\n".join(cards) + "\r\n").encode("utf-8")


def _sqlite(items, columns, *, attribution, **_):
    # sqlite3 can only serialize to a file (Connection.serialize needs 3.11+).
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.sqlite"
        con = sqlite3.connect(path)
        try:
            types = {"lat": "REAL", "lon": "REAL"}
            cols = ", ".join(f'"{c.id}" {types.get(c.id, "TEXT")}' for c in columns)
            con.execute(f"CREATE TABLE businesses ({cols})")
            con.executemany(f"INSERT INTO businesses VALUES ({', '.join('?' * len(columns))})",
                            [[_val(b, c.id) for c in columns] for b in items])
            con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
            con.executemany("INSERT INTO meta VALUES (?, ?)",
                            [("attribution", attribution), ("generated", _now())])
            con.commit()
        finally:
            con.close()
        return path.read_bytes()


def _html(items, columns, *, lang, attribution, **_):
    e = html_mod.escape

    def cell(c, v):
        if c.link and _is_url(v):
            return f'<a href="{e(v)}" target="_blank" rel="noopener">{e(v)}</a>'
        return e(str(v))

    head = "".join(f"<th>{e(c.label)}</th>" for c in columns)
    rows = "\n".join("<tr>" + "".join(f"<td>{cell(c, _val(b, c.id))}</td>" for c in columns) + "</tr>"
                     for b in items)
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>osm-business-finder</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;color:#1b1f24}}table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top}}th{{background:#f3f4f6;position:sticky;top:0}}
tr:nth-child(even) td{{background:#fafbfc}}a{{color:#0969da}}footer{{margin-top:16px;color:#57606a}}</style></head>
<body><h1>osm-business-finder</h1><p>{len(items)}</p>
<table><thead><tr>{head}</tr></thead>
<tbody>{rows}</tbody></table>
<footer>{e(attribution)} — <a href="https://www.openstreetmap.org/copyright">ODbL</a></footer></body></html>
""".encode("utf-8")


def _md(items, columns, *, attribution, **_):
    def c(v) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(c(x.label) for x in columns) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    lines += ["| " + " | ".join(c(_val(b, x.id)) for x in columns) + " |" for b in items]
    lines += ["", f"_{attribution}_", ""]
    return "\n".join(lines).encode("utf-8")
