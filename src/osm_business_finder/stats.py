"""How complete the OpenStreetMap data is: share of businesses that carry each field.

"No website" in OSM often just means nobody mapped it. Showing the coverage of
the searched area tells the user how far a "missing X" filter can be trusted.
The browser build implements the same rules (coverage() in web/core.js).
"""

from __future__ import annotations

from .config import load_config
from .model import Business


def coverage(items: list[Business]) -> dict:
    """{"total": n, "fields": {field: count}} over the named businesses."""
    named = [b for b in items if b.name]
    return {
        "total": len(named),
        "fields": {f: sum(b.has(f) for b in named) for f in load_config()["coverage_fields"]},
    }


def percent(count: int, total: int) -> int:
    """Whole percent, halves rounded up (same as Math.round in the browser)."""
    return (200 * count + total) // (2 * total) if total else 0
