"""Builds Overpass QL queries from an area and a set of tags."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

from .config import load_config, msg


class QueryError(ValueError):
    """Invalid user input for a query; the message is already localized."""


@dataclass(frozen=True)
class Around:
    lat: float
    lon: float
    radius_km: float


@dataclass(frozen=True)
class AdminArea:
    """An administrative boundary (OSM relation), e.g. a district."""

    relation_id: int
    name: str = ""


Area = Union[Around, AdminArea]

# Keys like "shop", "contact:phone"; values like "car_repair". "*" means any value.
# The strict pattern keeps user-supplied tags from injecting Overpass QL.
_TAG_RE = re.compile(r"^([A-Za-z0-9_:]+)=([A-Za-z0-9_:\-]+|\*)$")


def parse_tag(tag: str, lang: str = "tr") -> tuple[str, str]:
    m = _TAG_RE.match(tag.strip())
    if not m:
        raise QueryError(msg("bad_tag", lang, value=tag))
    return m.group(1), m.group(2)


def category_tags(category_ids: list[str], lang: str = "tr") -> list[tuple[str, str]]:
    """Tags for the given category ids; the special id "all" selects every category."""
    by_id = {c["id"]: c for c in load_config()["categories"]}
    if "all" in category_ids:
        category_ids = list(by_id)
    tags: list[tuple[str, str]] = []
    for cid in category_ids:
        if cid not in by_id:
            raise QueryError(msg("unknown_category", lang, value=cid))
        tags.extend(parse_tag(t, lang) for t in by_id[cid]["tags"])
    return tags


def validate_area(area: Area, lang: str = "tr") -> None:
    if isinstance(area, Around):
        if not (-90 <= area.lat <= 90 and -180 <= area.lon <= 180):
            raise QueryError(msg("coords_invalid", lang, value=f"{area.lat},{area.lon}"))
        max_km = load_config()["limits"]["max_radius_km"]
        if area.radius_km <= 0:
            raise QueryError(msg("radius_invalid", lang))
        if area.radius_km > max_km:
            raise QueryError(msg("radius_too_large", lang, max=max_km))


def build_query(area: Area, tags: list[tuple[str, str]], timeout_s: int | None = None,
                lang: str = "tr") -> str:
    if not tags:
        raise QueryError(msg("no_category", lang))
    validate_area(area, lang)
    timeout_s = timeout_s or load_config()["limits"]["overpass_timeout_s"]

    header = f"[out:json][timeout:{int(timeout_s)}];"
    if isinstance(area, Around):
        radius_m = round(area.radius_km * 1000)
        scope = f"(around:{radius_m},{area.lat:.6f},{area.lon:.6f})"
        prelude = ""
    else:
        # Overpass area ids for relations are offset by 3,600,000,000.
        prelude = f"area(id:{3600000000 + int(area.relation_id)})->.a;\n"
        scope = "(area.a)"

    seen: set[tuple[str, str]] = set()
    lines = []
    for key, value in tags:
        if (key, value) in seen:
            continue
        seen.add((key, value))
        selector = f'["{key}"]' if value == "*" else f'["{key}"="{value}"]'
        lines.append(f"  nwr{selector}{scope};")

    return f"{header}\n{prelude}(\n" + "\n".join(lines) + "\n);\nout center tags;"
