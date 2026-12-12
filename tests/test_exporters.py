import csv
import io
import json
import sqlite3
import xml.etree.ElementTree as ET

import pytest
from openpyxl import load_workbook

from osm_business_finder.exporters import FORMATS, export, format_for_path, resolve_columns
from osm_business_finder.filters import dedupe
from osm_business_finder.model import from_element


@pytest.fixture
def items(sample_elements):
    return dedupe([b for b in map(from_element, sample_elements) if b and b.name])


@pytest.fixture
def cols():
    return resolve_columns()


def test_columns_defaults_and_required():
    ids = [c.id for c in resolve_columns()]
    assert ids[:2] == ["name", "category"] and "osm_id" not in ids
    assert [c.id for c in resolve_columns(["phone"])] == ["name", "category", "phone"]
    assert resolve_columns(["phone"], lang="en")[2].label == "Phone"
    with pytest.raises(ValueError):
        resolve_columns(["nope"])


def test_format_for_path():
    assert format_for_path("a.XLSX") == "xlsx" and format_for_path("x.db") == "sqlite"
    assert format_for_path("x.txt") is None


def test_every_format_produces_output(items, cols):
    for fmt in FORMATS:
        assert len(export(fmt, items, cols)) > 50, fmt


def test_xlsx(items, cols):
    wb = load_workbook(io.BytesIO(export("xlsx", items, cols)))
    ws = wb.worksheets[0]
    assert ws["A1"].value == "Ad" and ws["A1"].font.bold
    assert ws["A2"].value == "Çınar Kafe"
    gm = [c.id for c in cols].index("gmaps_url") + 1
    assert ws.cell(row=2, column=gm).hyperlink.target.startswith("https://www.google.com/maps")
    assert ws.freeze_panes == "A2"
    assert "OpenStreetMap" in wb.worksheets[1]["A1"].value


def test_csv_bom_delimiter_and_formula_guard(items, cols):
    items[0].name = "=HYPERLINK(\"x\")"
    raw = export("csv", items, cols, delimiter=";")
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][0] == "Ad"
    assert rows[1][0].startswith("'=")                     # formula neutralised
    phone_i = rows[0].index("Telefon")
    assert rows[1][phone_i] == "+90 246 111 11 11"         # phone left alone
    assert "OpenStreetMap" in rows[-1][0]


def test_json_geojson(items, cols):
    j = json.loads(export("json", items, cols))
    assert j["count"] == 3 and j["items"][0]["name"] == "Çınar Kafe"
    g = json.loads(export("geojson", items, cols))
    f = g["features"][0]
    assert f["geometry"]["coordinates"] == [items[0].lon, items[0].lat]
    assert "lat" not in f["properties"]


def test_kml_is_valid_xml(items, cols):
    root = ET.fromstring(export("kml", items, cols))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    assert len(root.findall(".//k:Placemark", ns)) == 3


def test_vcf(items, cols):
    text = export("vcf", items, cols).decode()
    assert text.count("BEGIN:VCARD") == 3
    assert "TEL;TYPE=WORK,VOICE:0532 000 00 00" in text      # multi-value phones split
    assert text.count("OpenStreetMap contributors") == 3     # ODbL attribution on every card


def test_sqlite(items, cols, tmp_path):
    p = tmp_path / "x.sqlite"
    p.write_bytes(export("sqlite", items, cols))
    con = sqlite3.connect(p)
    assert con.execute("select count(*) from businesses").fetchone()[0] == 3
    assert con.execute("select typeof(lat) from businesses").fetchone()[0] == "real"
    assert "OpenStreetMap" in con.execute("select value from meta where key='attribution'").fetchone()[0]


def test_html_escapes(items, cols):
    items[0].name = "<script>x</script>"
    out = export("html", items, cols).decode()
    assert "<script>x" not in out and "&lt;script&gt;" in out


def test_md(items, cols):
    items[0].name = "A|B"
    out = export("md", items, cols).decode()
    assert out.splitlines()[0].startswith("| Ad | Kategori")
    assert "A\\|B" in out
