import urllib.error

import pytest

from osm_business_finder import AdminArea, Around, Filters, QueryError, search
from osm_business_finder.clients import OverpassClient, OverpassError
from osm_business_finder.filters import dedupe
from osm_business_finder.model import from_element
from osm_business_finder.query import build_query, parse_tag
from osm_business_finder.textnorm import contains, fold

from .conftest import fake_opener


# --- textnorm ---------------------------------------------------------------
@pytest.mark.parametrize("a,b", [("ISPARTA", "isparta"), ("İstanbul", "istanbul"),
                                 ("ÇINAR", "cinar"), ("Işık", "isik"), ("Gölcük", "golcuk")])
def test_fold_turkish(a, b):
    assert fold(a) == fold(b)


def test_contains():
    assert contains("İpek Kuaför", "KUAFOR")
    assert not contains("İpek Kuaför", "berber")


# --- query ------------------------------------------------------------------
def test_query_around():
    q = build_query(Around(37.76, 30.55, 2), [("amenity", "cafe"), ("shop", "*")])
    assert "[timeout:" in q and "out center tags;" in q
    assert 'nwr["amenity"="cafe"](around:2000,37.760000,30.550000);' in q
    assert 'nwr["shop"](around:2000' in q


def test_query_admin_area():
    q = build_query(AdminArea(123), [("amenity", "cafe")])
    assert "area(id:3600000123)->.a;" in q and "(area.a)" in q


@pytest.mark.parametrize("bad", ['shop=x"];out;', "shop", "=cafe", "shop=a b"])
def test_bad_tags_rejected(bad):
    with pytest.raises(QueryError):
        parse_tag(bad)


def test_radius_limit():
    with pytest.raises(QueryError, match="25"):
        build_query(Around(37, 30, 100), [("amenity", "cafe")])


def test_english_messages():
    with pytest.raises(QueryError, match="at most"):
        build_query(Around(37, 30, 100), [("amenity", "cafe")], lang="en")


# --- model ------------------------------------------------------------------
def test_from_element(sample_elements):
    b = from_element(sample_elements[0])
    assert b.category == "Kafe"
    assert b.address == "Mimar Sinan Caddesi 12, Isparta"
    assert b.osm_url == "https://www.openstreetmap.org/node/1"
    assert "37.765000,30.556000" in b.gmaps_url
    hair = from_element(sample_elements[2])
    assert hair.phone == "0246 222 22 22; 0532 000 00 00"
    way = from_element(sample_elements[1])
    assert (way.lat, way.lon) == (37.76502, 30.55603)
    assert from_element(sample_elements[1], lang="en").category == "Cafe"


# --- filters & dedupe -------------------------------------------------------
def _all(sample_elements):
    return [from_element(e) for e in sample_elements]


def test_unnamed_skipped(sample_elements):
    assert len([b for b in _all(sample_elements) if Filters().match(b)]) == 4


def test_missing_website(sample_elements):
    names = {b.name for b in _all(sample_elements) if Filters(missing={"website"}).match(b)}
    assert names == {"Çınar Kafe", "İpek Kuaför", "Işık Çay Ocağı"}


def test_only_phone_and_name(sample_elements):
    f = Filters(only_with_phone=True, name="kuafor")
    assert [b.name for b in _all(sample_elements) if f.match(b)] == ["İpek Kuaför"]


def test_conflicting_phone_filters():
    with pytest.raises(QueryError):
        Filters(only_with_phone=True, missing={"phone"}).validate()


def test_dedupe_merges_node_and_way(sample_elements):
    items = [b for b in _all(sample_elements) if b.name]
    merged = dedupe(items)
    assert len(merged) == 3
    cinar = merged[0]
    assert cinar.phone and cinar.website and cinar.social


# --- overpass client fallback ----------------------------------------------
def test_overpass_falls_back(sample_elements):
    logs = []
    opener = fake_opener([urllib.error.URLError("busy"),
                          {"remark": "runtime error: timeout", "elements": []},
                          {"error": "Your queries are banned"},
                          {"elements": sample_elements}])
    c = OverpassClient(servers=["https://a/", "https://b/", "https://c/", "https://d/"],
                       log=logs.append, opener=opener)
    assert len(c.run("q")) == 5
    assert len(opener.calls) == 4 and len(logs) == 3 and "yedek" in logs[0]


def test_overpass_all_fail():
    opener = fake_opener([TimeoutError(), TimeoutError()])
    c = OverpassClient(servers=["https://a/", "https://b/"], opener=opener)
    with pytest.raises(OverpassError):
        c.run("q")


# --- end to end ---------------------------------------------------------------
def test_search_end_to_end(sample_elements):
    client = OverpassClient(servers=["https://a/"], opener=fake_opener([{"elements": sample_elements}]))
    r = search(Around(37.76, 30.55, 2), ["cafe", "hairdresser"],
               filters=Filters(missing={"email"}), client=client)
    assert [b.name for b in r.businesses] == ["Çınar Kafe", "İpek Kuaför"]
    assert not r.truncated
    r2 = search(Around(37.76, 30.55, 2), ["cafe"], client=OverpassClient(
        servers=["https://a/"], opener=fake_opener([{"elements": sample_elements}])), max_results=1)
    assert r2.truncated and r2.total == 3 and r2.warnings


def test_all_categories():
    from osm_business_finder.config import load_config
    from osm_business_finder.query import category_tags
    every = {t for c in load_config()["categories"] for t in c["tags"]}
    assert {f"{k}={v}" for k, v in category_tags(["all"])} == every


def test_merge_before_filter(sample_elements):
    # Çınar Kafe: node without website + way with website -> must not count as "no website"
    client = OverpassClient(servers=["https://a/"], opener=fake_opener([{"elements": sample_elements}]))
    r = search(Around(37.76, 30.55, 2), ["cafe"], filters=Filters(missing={"website"}), client=client)
    names = [b.name for b in r.businesses]   # fake server ignores the query's categories
    assert "Çınar Kafe" not in names and "Işık Çay Ocağı" in names


# --- server selection & cache ----------------------------------------------
def test_server_override_order(monkeypatch):
    from osm_business_finder.clients import overpass_servers
    from osm_business_finder.config import load_config
    assert overpass_servers() == load_config()["servers"]["overpass"]
    assert "overpass-api.de" not in " ".join(overpass_servers())   # policy: no app use
    monkeypatch.setenv("OBF_OVERPASS_URL", "https://x/api/interpreter, https://y/api/interpreter")
    assert overpass_servers() == ["https://x/api/interpreter", "https://y/api/interpreter"]
    assert overpass_servers(["https://z/"]) == ["https://z/"]


def test_cache_hit_skips_network(sample_elements):
    logs = []
    first = fake_opener([{"elements": sample_elements}])
    assert len(OverpassClient(servers=["https://a/"], opener=first).run("Q")) == 5
    second = fake_opener([])                       # any network call would fail
    c = OverpassClient(servers=["https://a/"], opener=second, log=logs.append)
    assert len(c.run("Q")) == 5 and second.calls == [] and "Önbellek" in logs[0]
    assert OverpassClient(servers=["https://a/"], opener=fake_opener([{"elements": []}])).run("other") == []


def test_cache_disabled_and_expired(sample_elements, monkeypatch):
    OverpassClient(servers=["https://a/"], opener=fake_opener([{"elements": sample_elements}])).run("Q")
    fresh = fake_opener([{"elements": []}])
    assert OverpassClient(servers=["https://a/"], opener=fresh, cache=False).run("Q") == []
    assert len(fresh.calls) == 1
    import time as _t
    real = _t.time
    monkeypatch.setattr("osm_business_finder.clients.time.time", lambda: real() + 25 * 3600)
    later = fake_opener([{"elements": []}])
    assert OverpassClient(servers=["https://a/"], opener=later).run("Q") == []   # 24 h TTL passed


# --- coverage ----------------------------------------------------------------
def test_coverage_ignores_filters(sample_elements):
    def run(filters):
        client = OverpassClient(servers=["https://a/"], cache=False,
                                opener=fake_opener([{"elements": sample_elements}]))
        return search(Around(37.76, 30.55, 2), ["cafe"], filters=filters, client=client)
    everything, no_site = run(Filters()), run(Filters(missing={"website"}))
    assert everything.coverage == no_site.coverage
    assert everything.coverage["total"] == 3                 # merged, unnamed left out
    assert everything.coverage["fields"]["website"] == sum(bool(b.website) for b in everything.businesses) == 1


def test_percent():
    from osm_business_finder.stats import percent
    assert [percent(0, 0), percent(1, 3), percent(1, 8), percent(3, 3)] == [0, 33, 13, 100]


# --- retry when busy ----------------------------------------------------------
def _http(code):
    return urllib.error.HTTPError("https://b/", code, "busy", None, None)


def test_busy_server_is_retried(sample_elements, monkeypatch):
    waits, logs = [], []
    monkeypatch.setattr("osm_business_finder.clients.time.sleep", waits.append)
    opener = fake_opener([{"error": "broken"}, _http(504), _http(504), {"elements": sample_elements}])
    c = OverpassClient(servers=["https://a/", "https://b/"], opener=opener, log=logs.append)
    assert len(c.run("q")) == 5
    assert opener.calls == ["https://a/", "https://b/", "https://b/", "https://b/"]   # broken one dropped
    assert waits == [2, 5] and any("yeniden" in m for m in logs)


def test_retry_gives_up_and_skips_permanent_errors(monkeypatch):
    waits = []
    monkeypatch.setattr("osm_business_finder.clients.time.sleep", waits.append)
    busy = fake_opener([_http(504)] * 4)
    with pytest.raises(OverpassError):
        OverpassClient(servers=["https://b/"], opener=busy).run("q")
    assert len(busy.calls) == 4 and waits == [2, 5, 10]
    bad = fake_opener([_http(400)])
    with pytest.raises(OverpassError):
        OverpassClient(servers=["https://b/"], opener=bad).run("q")
    assert len(bad.calls) == 1


def test_slow_busy_answer_is_not_retried(monkeypatch):
    clock = iter([0, 40])                        # gateway gave up after 40 s: the query is too heavy
    monkeypatch.setattr("osm_business_finder.clients.time.monotonic", lambda: next(clock))
    slow = fake_opener([_http(504)])
    with pytest.raises(OverpassError):
        OverpassClient(servers=["https://b/"], opener=slow).run("q")
    assert len(slow.calls) == 1
