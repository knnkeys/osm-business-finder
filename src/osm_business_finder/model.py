"""Turns raw Overpass elements into flat Business records."""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import load_config


@dataclass
class Business:
    name: str
    category: str
    lat: float
    lon: float
    address: str = ""
    phone: str = ""
    email: str = ""
    website: str = ""
    social: str = ""
    opening_hours: str = ""
    osm_type: str = ""
    osm_numeric_id: int = 0
    tags: dict = field(default_factory=dict, repr=False)

    @property
    def osm_id(self) -> str:
        return f"{self.osm_type}/{self.osm_numeric_id}"

    @property
    def osm_url(self) -> str:
        return f"https://www.openstreetmap.org/{self.osm_type}/{self.osm_numeric_id}"

    @property
    def gmaps_url(self) -> str:
        return f"https://www.google.com/maps/search/?api=1&query={self.lat:.6f},{self.lon:.6f}"

    def has(self, field_name: str) -> bool:
        return bool(getattr(self, field_name))

    def as_row(self, columns: list[str]) -> dict:
        return {c: getattr(self, c) for c in columns}


def _collect(tags: dict, keys: list[str]) -> str:
    """Join all distinct values of the given tags; OSM multi-values use ';'."""
    out: list[str] = []
    for k in keys:
        for part in tags.get(k, "").split(";"):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return "; ".join(out)


def _address(tags: dict) -> str:
    street = " ".join(x for x in (tags.get("addr:street", ""), tags.get("addr:housenumber", "")) if x)
    parts = [
        street,
        tags.get("addr:neighbourhood") or tags.get("addr:suburb", ""),
        tags.get("addr:district", ""),
        " ".join(x for x in (tags.get("addr:postcode", ""),
                             tags.get("addr:city") or tags.get("addr:province", "")) if x),
    ]
    if not any(parts) and tags.get("addr:full"):
        return tags["addr:full"]
    return ", ".join(p for p in parts if p)


def category_label(tags: dict, lang: str = "tr") -> str:
    """Label of the first configured category whose tags match; else the raw key=value."""
    for cat in load_config()["categories"]:
        for t in cat["tags"]:
            k, v = t.split("=", 1)
            if tags.get(k) == v:
                return cat["label"].get(lang, cat["label"]["en"])
    for k in ("amenity", "shop", "craft", "office", "tourism", "healthcare", "leisure"):
        if k in tags:
            return f"{k}={tags[k]}"
    return ""


def from_element(el: dict, lang: str = "tr") -> Business | None:
    tags = el.get("tags") or {}
    if "lat" in el:
        lat, lon = el["lat"], el["lon"]
    elif "center" in el:
        lat, lon = el["center"]["lat"], el["center"]["lon"]
    else:
        return None
    f = load_config()["fields"]
    return Business(
        name=tags.get("name", ""),
        category=category_label(tags, lang),
        lat=float(lat), lon=float(lon),
        address=_address(tags),
        phone=_collect(tags, f["phone"]),
        email=_collect(tags, f["email"]),
        website=_collect(tags, f["website"]),
        social=_collect(tags, f["social"]),
        opening_hours=_collect(tags, f["opening_hours"]),
        osm_type=el.get("type", ""),
        osm_numeric_id=int(el.get("id", 0)),
        tags=tags,
    )
