"""Local web server: the browser UI backed by the Python core.

    pip install "osm-business-finder[web]"
    osm-business-finder-web            # http://127.0.0.1:8000

The page in web/ works on its own too (GitHub Pages); when it finds /api/health
it sends searches, geocoding and exports here instead.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Literal

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse, RedirectResponse, Response
    from fastapi.staticfiles import StaticFiles
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover - only without the [web] extra
    sys.exit('The web server needs extra packages: pip install "osm-business-finder[web]"')

from . import __version__
from .clients import GeocoderError, NominatimClient, OverpassError
from .config import load_config
from .exporters import FORMATS, export, resolve_columns
from .filters import Filters
from .model import Business
from .query import AdminArea, Around, QueryError
from .search import search

_PKG_WEB = Path(__file__).resolve().parent / "web"           # installed wheel
_REPO_WEB = Path(__file__).resolve().parents[2] / "web"      # source checkout
WEB_DIR = _PKG_WEB if _PKG_WEB.is_dir() else _REPO_WEB


# ------------------------------------------------------------------ schemas
class AreaIn(BaseModel):
    type: Literal["around", "admin"]
    lat: float | None = None
    lon: float | None = None
    radiusKm: float | None = None
    relationId: int | None = None
    name: str = ""


class FiltersIn(BaseModel):
    name: str = ""
    onlyWithPhone: bool = False
    missing: list[str] = Field(default_factory=list)
    includeUnnamed: bool = False


class SearchIn(BaseModel):
    area: AreaIn
    categories: list[str] = Field(default_factory=list)
    rawTags: list[str] = Field(default_factory=list)
    filters: FiltersIn = Field(default_factory=FiltersIn)
    merge: bool = True
    lang: Literal["tr", "en"] = "tr"


class ExportIn(BaseModel):
    format: str
    items: list[dict]
    columns: list[str] | None = None
    lang: Literal["tr", "en"] = "tr"
    delimiter: Literal[",", ";"] = ","


# ------------------------------------------------------------------ app
app = FastAPI(title="osm-business-finder", version=__version__,
              description="Find, filter and export businesses from OpenStreetMap. "
                          "Data © OpenStreetMap contributors (ODbL).")


def _bad_request(e: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(e))


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": __version__}


@app.get("/shared/config.json")
def config() -> JSONResponse:
    return JSONResponse(load_config())


@app.get("/api/geocode")
def geocode(q: str, boundaries: bool = False, lang: Literal["tr", "en"] = "tr") -> list[dict]:
    try:
        places = NominatimClient(lang=lang).search(q, limit=8, polygon=boundaries)
    except GeocoderError as e:
        raise HTTPException(status_code=404 if "bulunamadı" in str(e) or "not found" in str(e) else 502,
                            detail=str(e)) from e
    if boundaries:
        places = [p for p in places if p.is_boundary]
    return [{"name": p.name, "lat": p.lat, "lon": p.lon, "osmType": p.osm_type, "osmId": p.osm_id,
             "kind": p.kind, "geojson": p.geojson} for p in places]


@app.post("/api/search")
def search_endpoint(body: SearchIn) -> dict:
    a = body.area
    try:
        if a.type == "around":
            if a.lat is None or a.lon is None or a.radiusKm is None:
                raise QueryError("lat, lon and radiusKm are required")
            area = Around(a.lat, a.lon, a.radiusKm)
        else:
            if a.relationId is None:
                raise QueryError("relationId is required")
            area = AdminArea(a.relationId, a.name)
        f = body.filters
        result = search(area, body.categories, body.rawTags,
                        Filters(name=f.name, only_with_phone=f.onlyWithPhone,
                                missing=set(f.missing), include_unnamed=f.includeUnnamed),
                        merge_duplicates=body.merge, lang=body.lang)
    except QueryError as e:
        raise _bad_request(e) from e
    except OverpassError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "businesses": [b.to_dict() for b in result.businesses],
        "total": result.total,
        "truncated": result.truncated,
        "query": result.query,
        "warnings": result.warnings,
        "coverage": result.coverage,
    }


@app.post("/api/export")
def export_endpoint(body: ExportIn) -> Response:
    if body.format not in FORMATS:
        raise _bad_request(ValueError(f"Unknown format: {body.format}"))
    try:
        columns = resolve_columns(body.columns, body.lang)
    except ValueError as e:
        raise _bad_request(e) from e
    items = [Business.from_dict(d) for d in body.items]
    data = export(body.format, items, columns, lang=body.lang, delimiter=body.delimiter)
    ext = "xlsx" if body.format == "xlsx" else body.format
    name = f"{'isletmeler' if body.lang == 'tr' else 'businesses'}-{date.today()}.{ext}"
    return Response(data, media_type=FORMATS[body.format],
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/web/")


app.mount("/web", StaticFiles(directory=WEB_DIR, html=True), name="web")


# ------------------------------------------------------------------ entry point
def main(argv: list[str] | None = None) -> int:
    import uvicorn

    p = argparse.ArgumentParser(prog="osm-business-finder-web", description="Run the local web UI.")
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to allow other devices on your network")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--open", action="store_true", help="open the page in your browser")
    args = p.parse_args(argv)
    url = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}/"
    print(f"osm-business-finder {__version__} → {url}  (Ctrl+C)")
    if args.open:
        import threading
        import webbrowser
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
