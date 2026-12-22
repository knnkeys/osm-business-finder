# osm-business-finder

**English** · [Türkçe](README.tr.md)

Find businesses in any area from **OpenStreetMap**, filter them (e.g. *no website*, *has a phone*), and export the list to Excel, CSV, JSON, GeoJSON, KML, vCard, SQLite, HTML or Markdown.

Free and open source. No API keys, no paid services.

It comes in three forms that share the same rules and the same [`shared/config.json`](shared/config.json):

| | What it is | Needs |
|---|---|---|
| **Browser** | Single page with a map, runs entirely in your browser | Any static host (GitHub Pages) |
| **CLI / Python package** | `osm-business-finder` command and an importable API | Python 3.10+ |
| **Local web server** | The same page, with the Python core doing the work | Python 3.10+, `[web]` extra |

## Features

- **Area**: click the map and drag the circle, search a city/district/address, type coordinates, or use a whole district/province boundary.
- **67 ready categories** in 10 groups (cafés, hairdressers, pharmacies, car repair, lawyers…), select one group or everything at once, or type raw OSM tags such as `shop=bakery` or `craft=*`.
- **Filters**: name contains (Turkish-aware: `I/ı`, `İ/i`, accents), only with phone, and *without* website / email / phone / social media.
- **Duplicate merging**: a shop mapped both as a point and as a building becomes one record with the fields of both.
- **Pick your columns**: name, category, address, coordinates, Google Maps link, phone, email, website, social media, opening hours, OSM id and link.
- **9 export formats**, see below.
- Turkish and English interface, dark theme, works on phones.

## Quick start

```bash
git clone https://github.com/knnkeys/osm-business-finder.git
cd osm-business-finder
python -m venv .venv && . .venv/bin/activate
pip install -e ".[web]"
```

### Command line

Run it with no arguments and it asks you step by step:

```bash
osm-business-finder
```

Or pass everything at once:

```bash
# Cafés and restaurants within 2 km of Isparta centre, without a website, to Excel
osm-business-finder --place "Isparta" -r 2 -c cafe,restaurant --missing website -o isparta.xlsx

# Category names work too, in Turkish or English
osm-business-finder --coords 37.7648,30.5566 -r 1 -c "kuaför,eczane" --only-phone -o list.csv --delimiter ";"

# A whole district; --pick chooses when the name matches several places
osm-business-finder --boundary "Eğirdir" -c all --pick 1 -o egirdir.geojson

# Print JSON to stdout for other tools
osm-business-finder --coords 41.0082,28.9784 -r 0.5 -c pharmacy -f json | jq '.items[].name'

# See the Overpass query without sending it
osm-business-finder --coords 37.7648,30.5566 -r 1 -c cafe --show-query

# How complete is OSM here? (share with phone, website, address…)
osm-business-finder --coords 37.7648,30.5566 -r 1 -c all --stats

osm-business-finder --list-categories
osm-business-finder --help
```

Without `-o` or `-f`, results are printed as a table in the terminal.

### Python

```python
from osm_business_finder import Around, Filters, search
from osm_business_finder.exporters import resolve_columns, write

result = search(Around(37.7648, 30.5566, radius_km=2),
                categories=["cafe", "hairdresser"],
                filters=Filters(missing={"website"}, only_with_phone=True))

for b in result.businesses:
    print(b.name, b.phone, b.gmaps_url)

write("out.xlsx", result.businesses, resolve_columns(["phone", "address"]))
```

### Local web server

```bash
osm-business-finder-web --open        # http://127.0.0.1:8000
```

API docs are at `/docs`. Endpoints: `GET /api/geocode`, `POST /api/search`, `POST /api/export`.
Use `--host 0.0.0.0` only if other devices on your network should reach it.

### Browser only

The `web/` folder is a static site. Serve the **repository root** with any static server and open `/web/`:

```bash
python -m http.server 8765    # then open http://127.0.0.1:8765/web/
```

In this mode the page talks to Overpass and Nominatim directly from your browser.

## Export formats

| Format | Notes |
|---|---|
| Excel (`.xlsx`) | Bold header, sized columns, clickable links, frozen header row, filter buttons |
| CSV | UTF-8 **with BOM** so Excel shows Turkish characters; `,` or `;` delimiter; formula-like cells are neutralised |
| JSON | `{attribution, generated, count, items: [...]}` |
| GeoJSON | Points, for QGIS, uMap, geojson.io… |
| KML | Google Earth / Google My Maps |
| vCard (`.vcf`) | Import businesses as phone contacts |
| SQLite | `businesses` table plus a `meta` table with the attribution |
| HTML | A readable table report |
| Markdown | For READMEs and notes |

## Know the limits of the data

- **OpenStreetMap is incomplete**, especially for small businesses in Turkey. Many places are missing and many entries have no contact details.
- **"Without website" may only mean "no website in OSM".** Check before you rely on it. The coverage summary (`--stats`, or above the table on the web page) shows how often that detail is mapped in the area.
- Results depend on free public Overpass servers (see below). The tool caps the radius (25 km by default) and the result count (2000). Please keep searches reasonable.
- You can improve the data yourself at [openstreetmap.org](https://www.openstreetmap.org).

## Overpass servers

By default the tool uses public instances whose policy allows use from apps, listed on the [OSM wiki](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances): `overpass.private.coffee` (IPv6 only) and `maps.vk.com`. If one fails, the next is tried; a server that is only busy (HTTP 429/502/503/504) is retried a few times with short pauses.

The main instance, `overpass-api.de`, is **not** used: its usage policy discourages use from websites and apps.

To use your own or a commercial instance:

```bash
osm-business-finder --overpass-url https://example.org/api/interpreter ...
export OBF_OVERPASS_URL=https://example.org/api/interpreter   # CLI, Python API and local server
```

For the browser build, edit `servers.overpass` in `shared/config.json`.

Results are cached so that repeating a search (for example to try another filter or format) does not hit the servers again: 24 hours on disk for the CLI and server (`~/.cache/osm-business-finder/`, skip with `--no-cache`), 60 minutes in memory in the browser.

## Responsible use

Contact details found here belong to real businesses. Sending bulk or unsolicited messages may break privacy and e-commerce laws (for example KVKK and Law 6563 in Turkey, GDPR in the EU). You are responsible for how you use the data.

## Configuration

Categories, tag mappings, columns, limits, server lists and user-facing messages live in [`shared/config.json`](shared/config.json). Both the Python and the JavaScript code read it, so a change there applies everywhere.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests run offline against recorded Overpass responses. Project layout:

```
shared/config.json         categories, tags, columns, limits, messages
src/osm_business_finder/   Python core, CLI, exporters, FastAPI server
web/                       browser build (Leaflet, ExcelJS, sql.js from CDNs)
tests/                     pytest suite
```

## Support

The tool is free. If it saves you time, you can support its development on [Patreon](https://www.patreon.com/knnkeys).

## License

Code: [MIT](LICENSE).
Data: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). Every export includes this attribution.
