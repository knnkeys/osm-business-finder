import io

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from osm_business_finder import server  # noqa: E402
from osm_business_finder.clients import NominatimClient, OverpassClient, Place  # noqa: E402

client = TestClient(server.app)
AREA = {"type": "around", "lat": 37.76, "lon": 30.55, "radiusKm": 2}


@pytest.fixture
def fake_overpass(monkeypatch, sample_elements):
    monkeypatch.setattr(OverpassClient, "run", lambda self, q: sample_elements)


def test_health_config_static():
    assert client.get("/api/health").json()["ok"] is True
    assert len(client.get("/shared/config.json").json()["categories"]) > 50
    r = client.get("/web/")
    assert r.status_code == 200 and "osm-business-finder" in r.text
    assert client.get("/", follow_redirects=False).headers["location"] == "/web/"


def test_search(fake_overpass):
    r = client.post("/api/search", json={"area": AREA, "categories": ["cafe"],
                                          "filters": {"missing": ["email"]}, "lang": "en"})
    assert r.status_code == 200
    body = r.json()
    names = [b["name"] for b in body["businesses"]]
    assert "Çınar Kafe" in names and "Işık Çay Ocağı" not in names   # has email
    first = body["businesses"][0]
    assert body["coverage"]["total"] == 3 and body["coverage"]["fields"]["website"] == 1
    assert first["category"] == "Cafe" and first["osm_id"] == "node/1" and first["gmaps_url"]


def test_search_errors(fake_overpass):
    too_big = {**AREA, "radiusKm": 500}
    r = client.post("/api/search", json={"area": too_big, "categories": ["cafe"]})
    assert r.status_code == 400 and "25" in r.json()["detail"]
    r = client.post("/api/search", json={"area": AREA, "rawTags": ['shop=x"];out;']})
    assert r.status_code == 400


def test_search_upstream_down(monkeypatch):
    from osm_business_finder.clients import OverpassError

    def boom(self, q):
        raise OverpassError("down")
    monkeypatch.setattr(OverpassClient, "run", boom)
    assert client.post("/api/search", json={"area": AREA, "categories": ["cafe"]}).status_code == 502


def test_export_roundtrip(fake_overpass):
    items = client.post("/api/search", json={"area": AREA, "categories": ["cafe"]}).json()["businesses"]
    r = client.post("/api/export", json={"format": "xlsx", "items": items, "columns": ["phone", "osm_url"]})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(r.content)).worksheets[0]
    assert [c.value for c in ws[1]] == ["Ad", "Kategori", "Telefon", "OSM linki"]
    assert ws["D2"].value == "https://www.openstreetmap.org/node/1"
    csv = client.post("/api/export", json={"format": "csv", "items": items, "delimiter": ";"}).content
    assert csv.startswith(b"\xef\xbb\xbf")
    assert client.post("/api/export", json={"format": "pdf", "items": items}).status_code == 400


def test_geocode(monkeypatch):
    places = [Place("Eğirdir, Isparta", 37.87, 30.85, "relation", 123, "town", {"type": "Polygon"}),
              Place("Eğirdir Gölü", 37.9, 30.8, "way", 5, "water")]
    monkeypatch.setattr(NominatimClient, "search", lambda self, q, limit=5, polygon=False: places)
    r = client.get("/api/geocode", params={"q": "Eğirdir", "boundaries": "true"})
    assert [p["osmId"] for p in r.json()] == [123] and r.json()[0]["geojson"]
    assert len(client.get("/api/geocode", params={"q": "Eğirdir"}).json()) == 2
