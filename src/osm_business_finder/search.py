"""High-level API: one call from area + categories + filters to Business records."""

from __future__ import annotations

from dataclasses import dataclass, field

from .clients import Logger, OverpassClient
from .config import load_config, msg
from .filters import Filters, dedupe
from .model import Business, from_element
from .query import Area, build_query, category_tags, parse_tag
from .stats import coverage


@dataclass
class SearchResult:
    businesses: list[Business]
    total: int                  # matches before the max_results cut
    truncated: bool
    query: str
    warnings: list[str] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)  # field completeness before filters, see stats.py


def search(area: Area, categories: list[str] | None = None, raw_tags: list[str] | None = None,
           filters: Filters | None = None, *, merge_duplicates: bool = True,
           max_results: int | None = None, lang: str = "tr", log: Logger | None = None,
           client: OverpassClient | None = None, servers: list[str] | None = None,
           use_cache: bool = True) -> SearchResult:
    filters = filters or Filters()
    filters.validate(lang)
    tags = category_tags(categories or [], lang) + [parse_tag(t, lang) for t in raw_tags or []]
    query = build_query(area, tags, lang=lang)

    client = client or OverpassClient(servers=servers, lang=lang, log=log, cache=use_cache)
    elements = client.run(query)

    items = [b for b in (from_element(e, lang) for e in elements) if b]
    # Merge first, then filter: a shop mapped as node (no website) + building
    # (with website) must not show up under "without website".
    if merge_duplicates:
        items = dedupe(items)
    cover = coverage(items)  # before filtering, or "missing website" would always read 0%
    items = [b for b in items if filters.match(b)]

    limit = max_results or load_config()["limits"]["max_results"]
    total = len(items)
    warnings = []
    if total > limit:
        warnings.append(msg("too_many_results", lang, total=total, max=limit))
        items = items[:limit]
    return SearchResult(items, total, total > limit, query, warnings, cover)
