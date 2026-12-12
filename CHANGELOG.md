# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-12

First release.

### Added
- Shared `config.json` with 67 categories in 10 groups, tag mappings, columns,
  limits, server list and TR/EN messages, read by both Python and JavaScript.
- Python core: Overpass query builder (radius or administrative boundary),
  Overpass client with fallback servers and a 24-hour disk cache, Nominatim
  client (1 request/second, cache), Turkish-aware name search, merging of
  duplicate node/way records.
- CLI `osm-business-finder`: arguments or step-by-step mode, category names in
  Turkish or English, `--show-query`, `--overpass-url`, `--no-cache`.
- Exporters: xlsx, csv (UTF-8 BOM, formula guard), json, geojson, kml, vcf,
  sqlite, html, md — every file carries the ODbL attribution.
- Browser build (`web/`): Leaflet map with draggable search circle, boundary
  search, clustered pins, results table, column picker, all 9 export formats,
  TR/EN, dark theme, mobile layout.
- Local server `osm-business-finder-web` (FastAPI): same page, Python core does
  search, geocoding and export.
- README in English and Turkish, GitHub Actions test workflow.

### Notes
- `overpass-api.de` is not used by default, following its usage policy.

[0.1.0]: https://github.com/knnkeys/osm-business-finder/releases/tag/v0.1.0
