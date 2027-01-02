"""HTTP clients for Overpass (with server fallback) and Nominatim (rate-limited, cached).

Uses only the standard library so the core has no third-party dependencies.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .config import load_config, msg

USER_AGENT = f"osm-business-finder/{__version__} (+https://github.com/knnkeys/osm-business-finder)"

Logger = Callable[[str], None]

# Temporary overload; the same server often answers a few seconds later.
BUSY_STATUS = {429, 502, 503, 504}


class OverpassError(RuntimeError):
    pass


class GeocoderError(RuntimeError):
    pass


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "osm-business-finder"


def overpass_servers(override: list[str] | None = None) -> list[str]:
    """Servers to try, in order: explicit list > OBF_OVERPASS_URL (comma-separated) > config."""
    if override:
        return override
    env = [u.strip() for u in os.environ.get("OBF_OVERPASS_URL", "").split(",") if u.strip()]
    return env or load_config()["servers"]["overpass"]


class OverpassClient:
    def __init__(self, servers: list[str] | None = None, timeout_s: int | None = None,
                 lang: str = "tr", log: Logger | None = None, cache: bool = True,
                 opener: Callable = urllib.request.urlopen):
        cfg = load_config()
        self.servers = overpass_servers(servers)
        # HTTP timeout a bit above the query's own [timeout:] so the server can answer.
        self.timeout_s = (timeout_s or cfg["limits"]["overpass_timeout_s"]) + 15
        self.retry_waits = cfg["limits"]["overpass_retry_waits_s"]
        self.retry_within = cfg["limits"]["overpass_retry_if_within_s"]
        self.lang = lang
        self.log = log or (lambda _m: None)
        # Identical queries within the TTL are answered from disk: kinder to the
        # free public servers and much faster when you tweak filters/exports.
        self.cache_ttl_s = cfg["limits"].get("cache_ttl_hours", 24) * 3600 if cache else 0
        self._open = opener

    def _cache_path(self, query: str) -> Path:
        return _cache_dir() / "overpass" / (hashlib.sha1(query.encode()).hexdigest() + ".json")

    def _from_cache(self, query: str) -> list[dict] | None:
        if not self.cache_ttl_s:
            return None
        try:
            entry = json.loads(self._cache_path(query).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        age = time.time() - entry.get("t", 0)
        if age > self.cache_ttl_s:
            return None
        self.log(msg("from_cache", self.lang, age=max(1, round(age / 60))))
        return entry["elements"]

    def _to_cache(self, query: str, elements: list[dict]) -> None:
        if not self.cache_ttl_s:
            return
        path = self._cache_path(query)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"t": time.time(), "elements": elements}), "utf-8")
        except OSError:
            pass  # caching is best-effort

    def _request(self, server: str, body: bytes) -> list[dict]:
        req = urllib.request.Request(server, data=body, headers={"User-Agent": USER_AGENT})
        with self._open(req, timeout=self.timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        # Overpass can answer 200 with an error: "remark" for query timeouts,
        # a top-level "error" for blocked clients, or an HTML error page
        # (caught as ValueError by json.loads). Treat all as failures.
        if not isinstance(data, dict) or "error" in data or "elements" not in data:
            raise OverpassError(str(data.get("error", "")) if isinstance(data, dict) else "")
        if "error" in data.get("remark", "").lower():
            raise OverpassError(data["remark"])
        return data["elements"]

    def run(self, query: str) -> list[dict]:
        cached = self._from_cache(query)
        if cached is not None:
            return cached
        body = urllib.parse.urlencode({"data": query}).encode()
        servers = list(self.servers)
        for wait in [0, *self.retry_waits]:
            if wait:
                self.log(msg("server_retry", self.lang, wait=wait))
                time.sleep(wait)
            busy = []
            for i, server in enumerate(servers):
                started = time.monotonic()
                try:
                    elements = self._request(server, body)
                    self._to_cache(query, elements)
                    return elements
                except (urllib.error.URLError, TimeoutError, OSError, ValueError, OverpassError) as e:
                    quick = time.monotonic() - started < self.retry_within
                    if quick and isinstance(e, urllib.error.HTTPError) and e.code in BUSY_STATUS:
                        busy.append(server)
                    if i < len(servers) - 1:
                        self.log(msg("server_busy", self.lang, server=urllib.parse.urlsplit(server).netloc))
            # Only quick "busy" answers are worth repeating; a slow query or a
            # broken server would just fail again and load a free service.
            servers = busy
            if not servers:
                break
        raise OverpassError(msg("all_servers_failed", self.lang))


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    osm_type: str
    osm_id: int
    kind: str  # Nominatim "addresstype", e.g. city, town, province
    geojson: dict | None = field(default=None, compare=False, repr=False)

    @property
    def is_boundary(self) -> bool:
        return self.osm_type == "relation"


class NominatimClient:
    """Follows the Nominatim usage policy: max 1 request/s, real User-Agent, caching."""

    _lock = threading.Lock()
    _last_request = 0.0

    def __init__(self, base_url: str | None = None, lang: str = "tr",
                 cache: bool = True, opener: Callable = urllib.request.urlopen):
        cfg = load_config()
        self.base_url = (base_url or cfg["servers"]["nominatim"]).rstrip("/")
        self.min_interval = cfg["limits"]["nominatim_min_interval_s"]
        self.lang = lang
        self.cache_file = _cache_dir() / "nominatim.json" if cache else None
        self._open = opener

    def search(self, text: str, limit: int = 5, polygon: bool = False) -> list[Place]:
        params = {"q": text, "format": "jsonv2", "limit": limit, "accept-language": self.lang}
        if polygon:  # boundary outline for drawing on the map, simplified
            params.update({"polygon_geojson": 1, "polygon_threshold": 0.0005})
        url = f"{self.base_url}/search?{urllib.parse.urlencode(params)}"
        raw = self._get_cached(url)
        if raw is None:
            raw = self._fetch(url)
            self._put_cached(url, raw)
        places = [
            Place(name=r.get("display_name", ""), lat=float(r["lat"]), lon=float(r["lon"]),
                  osm_type=r.get("osm_type", ""), osm_id=int(r.get("osm_id", 0)),
                  kind=r.get("addresstype") or r.get("type", ""), geojson=r.get("geojson"))
            for r in raw
        ]
        if not places:
            raise GeocoderError(msg("place_not_found", self.lang, value=text))
        return places

    def _fetch(self, url: str) -> list[dict]:
        with NominatimClient._lock:
            wait = NominatimClient._last_request + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with self._open(req, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                raise GeocoderError(msg("geocoder_failed", self.lang)) from e
            finally:
                NominatimClient._last_request = time.monotonic()

    def _load_cache(self) -> dict:
        try:
            return json.loads(self.cache_file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _get_cached(self, url: str):
        if not self.cache_file:
            return None
        return self._load_cache().get(hashlib.sha1(url.encode()).hexdigest())

    def _put_cached(self, url: str, value) -> None:
        if not self.cache_file or not value:
            return
        data = self._load_cache()
        data[hashlib.sha1(url.encode()).hexdigest()] = value
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        except OSError:
            pass  # caching is best-effort
