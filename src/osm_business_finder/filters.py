"""Local filtering and duplicate merging of Business records."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields

from .config import load_config, msg
from .model import Business
from .query import QueryError
from .textnorm import contains, fold

MISSING_FIELDS = ("website", "email", "phone", "social")


@dataclass
class Filters:
    name: str = ""                       # substring, Turkish-aware, case-insensitive
    only_with_phone: bool = False
    missing: set[str] = field(default_factory=set)  # subset of MISSING_FIELDS
    include_unnamed: bool = False

    def validate(self, lang: str = "tr") -> None:
        unknown = self.missing - set(MISSING_FIELDS)
        if unknown:
            raise QueryError(msg("unknown_category", lang, value=", ".join(sorted(unknown))))
        if self.only_with_phone and "phone" in self.missing:
            raise QueryError(msg("conflicting_phone", lang))

    def match(self, b: Business) -> bool:
        if not b.name and not self.include_unnamed:
            return False
        if self.name and not contains(b.name, self.name):
            return False
        if self.only_with_phone and not b.phone:
            return False
        return not any(b.has(f) for f in self.missing)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


_MERGEABLE = [f.name for f in fields(Business)
              if f.name in ("address", "phone", "email", "website", "social", "opening_hours")]


def _richness(b: Business) -> int:
    return sum(bool(getattr(b, f)) for f in _MERGEABLE)


def dedupe(items: list[Business], distance_m: float | None = None) -> list[Business]:
    """Merge records with the same (folded) name and category within distance_m.

    The same shop is often mapped both as a node and as a building way. The
    record with the most filled fields is kept and its gaps are filled from
    the others.
    """
    if distance_m is None:
        distance_m = load_config()["limits"]["dedupe_distance_m"]
    groups: dict[tuple[str, str], list[list[Business]]] = {}
    for b in items:
        if not b.name:
            groups.setdefault(("", str(id(b))), []).append([b])
            continue
        clusters = groups.setdefault((fold(b.name), b.category), [])
        for cl in clusters:
            if any(haversine_m(b.lat, b.lon, o.lat, o.lon) <= distance_m for o in cl):
                cl.append(b)
                break
        else:
            clusters.append([b])

    out: list[Business] = []
    for clusters in groups.values():
        for cl in clusters:
            primary = max(cl, key=_richness)
            for other in cl:
                for f in _MERGEABLE:
                    if not getattr(primary, f) and getattr(other, f):
                        setattr(primary, f, getattr(other, f))
            out.append(primary)
    # Keep input order stable for predictable output.
    order = {id(b): i for i, b in enumerate(items)}
    return sorted(out, key=lambda b: order[id(b)])
