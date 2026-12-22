"""Command line interface. Run with no arguments (or -i) for step-by-step mode."""

from __future__ import annotations

import argparse
import os
import shutil
import sys

from . import __version__
from .clients import GeocoderError, NominatimClient, OverpassError, Place
from .config import load_config, msg
from .exporters import BINARY_FORMATS, FORMATS, export, format_for_path, resolve_columns, write
from .filters import MISSING_FIELDS, Filters
from .query import AdminArea, Around, QueryError, build_query, category_tags, parse_tag
from .search import search
from .stats import percent
from .textnorm import fold

T = {
    "tr": {
        "desc": "OpenStreetMap'ten işletme bul, filtrele, dışa aktar. Parametresiz çalıştırırsan adım adım sorar.",
        "searching": "Aranıyor…",
        "found": "{n} işletme bulundu.",
        "saved": "Kaydedildi: {path} ({fmt})",
        "using_place": "Konum: {name}",
        "many_places": "Birden fazla yer bulundu:",
        "pick": "Numara seç [1]: ",
        "use_pick": "Belirsiz yer. Seçmek için --pick N kullan.",
        "binary_stdout": "{fmt} ikili bir format; -o ile dosya adı ver.",
        "no_area": "Bir bölge ver: --place, --coords ya da --boundary.",
        "more": "… ve {n} tane daha. Hepsi için -o ile dosyaya kaydet.",
        "hint": "İpucu: -o sonuc.xlsx ile dosyaya kaydedebilirsin.",
        "q_mode": "Bölge nasıl seçilsin?\n  1) Şehir/ilçe/adres + km\n  2) Koordinat + km\n  3) İlçe/il sınırının tamamı\nSeçim [1]: ",
        "q_place": "Yer adı (ör. Isparta, Kadıköy): ",
        "q_boundary": "İlçe ya da il adı (ör. Eğirdir): ",
        "q_coords": "Enlem,boylam (ör. 37.7648,30.5566): ",
        "q_radius": "Yarıçap km [{d}] (en fazla {m}): ",
        "q_cats": "Kategoriler (virgülle; 'all' = tümü, '?' = liste) [cafe]: ",
        "q_tags": "Ham OSM tag'leri, isteğe bağlı (ör. shop=bakery) []: ",
        "q_name": "İşletme adında geçen, isteğe bağlı []: ",
        "q_phone": "Sadece telefonu olanlar? (e/h) [h]: ",
        "q_missing": "Olmayanlar (virgülle: website,email,phone,social) []: ",
        "q_out": "Çıktı dosyası (.xlsx .csv .json .geojson .kml .vcf .sqlite .html .md) [isletmeler.xlsx]: ",
        "yes": ("e", "evet", "y", "yes"),
        "bye": "İptal edildi.",
        "net_error": "Ağ hatası: {e}",
    },
    "en": {
        "desc": "Find, filter and export businesses from OpenStreetMap. Run with no arguments for step-by-step mode.",
        "searching": "Searching…",
        "found": "{n} businesses found.",
        "saved": "Saved: {path} ({fmt})",
        "using_place": "Location: {name}",
        "many_places": "Several places match:",
        "pick": "Pick a number [1]: ",
        "use_pick": "Ambiguous place. Use --pick N to choose.",
        "binary_stdout": "{fmt} is a binary format; give a file name with -o.",
        "no_area": "Give an area: --place, --coords or --boundary.",
        "more": "… and {n} more. Save to a file with -o to get all of them.",
        "hint": "Tip: save to a file with -o results.xlsx.",
        "q_mode": "How do you want to pick the area?\n  1) City/district/address + km\n  2) Coordinates + km\n  3) Whole district/province boundary\nChoice [1]: ",
        "q_place": "Place name (e.g. Isparta, Kadıköy): ",
        "q_boundary": "District or province name (e.g. Eğirdir): ",
        "q_coords": "Latitude,longitude (e.g. 37.7648,30.5566): ",
        "q_radius": "Radius km [{d}] (max {m}): ",
        "q_cats": "Categories (comma separated; 'all' = every, '?' = list) [cafe]: ",
        "q_tags": "Raw OSM tags, optional (e.g. shop=bakery) []: ",
        "q_name": "Name contains, optional []: ",
        "q_phone": "Only with phone? (y/n) [n]: ",
        "q_missing": "Missing (comma separated: website,email,phone,social) []: ",
        "q_out": "Output file (.xlsx .csv .json .geojson .kml .vcf .sqlite .html .md) [businesses.xlsx]: ",
        "yes": ("y", "yes", "e", "evet"),
        "bye": "Cancelled.",
        "net_error": "Network error: {e}",
    },
}


def default_lang() -> str:
    env = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return "tr" if env.lower().startswith("tr") else "en"


def err(text: str) -> None:
    print(text, file=sys.stderr)


def split_list(values: list[str] | None) -> list[str]:
    """Accept both repeated flags and comma-separated values."""
    out: list[str] = []
    for v in values or []:
        out += [p.strip() for p in v.split(",") if p.strip()]
    return out


def resolve_categories(tokens: list[str], lang: str) -> list[str]:
    """Map ids or TR/EN labels (any case, Turkish-aware) to category ids."""
    cats = load_config()["categories"]
    ids: list[str] = []
    for tok in tokens:
        if tok == "all" or any(c["id"] == tok for c in cats):
            ids.append(tok)
            continue
        f = fold(tok)
        # "Kuaför / Berber" also answers to "kuaför" and "berber".
        def names(c):
            for label in (c["label"]["tr"], c["label"]["en"]):
                yield fold(label)
                yield from (fold(part) for part in label.split("/"))
        match = [c["id"] for c in cats if f in set(names(c))]
        if not match:
            raise QueryError(msg("unknown_category", lang, value=tok) + "  (--list-categories)")
        ids += match
    return ids


def print_categories(lang: str) -> None:
    cfg = load_config()
    for g in cfg["category_groups"]:
        print(f"\n{g['label'][lang]}")
        for c in cfg["categories"]:
            if c["group"] == g["id"]:
                print(f"  {c['id']:<16} {c['label'][lang]:<28} {', '.join(c['tags'])}")
    print("\n  all              " + ("Hepsi" if lang == "tr" else "Everything"))


def pick_place(places: list[Place], number: int | str, lang: str) -> Place:
    """The place with the given 1-based number; anything else is an error, never a guess."""
    try:
        n = int(number)
    except ValueError:
        n = 0
    if not 1 <= n <= len(places):
        raise QueryError(msg("pick_invalid", lang, value=number, max=len(places)))
    return places[n - 1]


def choose(places: list[Place], pick: int | None, lang: str, interactive: bool) -> Place:
    t = T[lang]
    if pick is not None:
        return pick_place(places, pick, lang)
    if len(places) == 1:
        return places[0]
    if not (interactive or sys.stdin.isatty()):
        err(t["many_places"])
        for i, p in enumerate(places, 1):
            err(f"  {i}) {p.name} ({p.kind})")
        raise QueryError(t["use_pick"])
    print(t["many_places"])
    for i, p in enumerate(places, 1):
        print(f"  {i}) {p.name} ({p.kind})")
    ans = input(t["pick"]).strip() or "1"
    return pick_place(places, ans, lang)


def parse_coords(text: str, lang: str) -> tuple[float, float]:
    try:
        lat, lon = (float(x) for x in text.replace(" ", "").split(","))
        return lat, lon
    except ValueError:
        raise QueryError(msg("coords_invalid", lang, value=text)) from None


def print_table(items, lang: str, limit: int = 30) -> None:
    width = shutil.get_terminal_size((100, 20)).columns
    cols = [("name", 28), ("category", 18), ("phone", 18), ("website", 30)]
    labels = {c.id: c.label for c in resolve_columns([c for c, _ in cols], lang)}

    def cut(s: str, n: int) -> str:
        s = str(s)
        return s if len(s) <= n else s[: n - 1] + "…"

    line = "  ".join(f"{labels[c]:<{w}}" for c, w in cols)
    print(cut(line, width))
    print(cut("-" * len(line), width))
    for b in items[:limit]:
        print(cut("  ".join(f"{cut(getattr(b, c), w):<{w}}" for c, w in cols), width))
    if len(items) > limit:
        print(T[lang]["more"].format(n=len(items) - limit))


def print_coverage(cover: dict, lang: str) -> None:
    """Goes to stderr so piped output (-f json …) stays clean."""
    total = cover["total"]
    err("\n" + msg("coverage_title", lang, total=total))
    labels = {c["id"]: c["label"][lang] for c in load_config()["columns"]}
    for f, n in cover["fields"].items():
        pct = percent(n, total)
        bar = "█" * round(pct / 5)
        err(f"  {labels[f]:<18} {bar:<20} {pct:>3}%  ({n})")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="osm-business-finder", description=T[default_lang()]["desc"],
                                epilog="Data © OpenStreetMap contributors (ODbL)")
    a = p.add_argument_group("area")
    a.add_argument("--place", metavar="TEXT", help="city/district/address, searched around with --radius")
    a.add_argument("--coords", metavar="LAT,LON", help="centre point, e.g. 37.7648,30.5566")
    a.add_argument("--boundary", metavar="TEXT", help="whole administrative area, e.g. 'Eğirdir'")
    a.add_argument("-r", "--radius", type=float, metavar="KM", help="radius in km (default from config)")
    a.add_argument("--pick", type=int, metavar="N", help="choose the Nth match when a name is ambiguous")

    c = p.add_argument_group("categories")
    c.add_argument("-c", "--category", action="append", metavar="ID", help="category id or name; repeat or comma-separate; 'all' for every")
    c.add_argument("-t", "--tag", action="append", metavar="KEY=VALUE", help="raw OSM tag, e.g. shop=bakery or craft=*")
    c.add_argument("--list-categories", action="store_true", help="show all categories and exit")

    f = p.add_argument_group("filters")
    f.add_argument("--name", metavar="TEXT", help="business name contains (Turkish-aware, case-insensitive)")
    f.add_argument("--only-phone", action="store_true", help="only businesses with a phone number")
    f.add_argument("--missing", action="append", metavar="FIELD", help=f"without this field: {', '.join(MISSING_FIELDS)}")
    f.add_argument("--include-unnamed", action="store_true", help="keep places without a name")
    f.add_argument("--no-dedupe", action="store_true", help="do not merge duplicate node/way records")

    o = p.add_argument_group("output")
    o.add_argument("-o", "--output", metavar="FILE", help="output file; format from extension")
    o.add_argument("-f", "--format", choices=list(FORMATS), help="output format (without -o: write to stdout)")
    o.add_argument("--columns", action="append", metavar="ID", help="columns to include (comma-separated)")
    o.add_argument("--delimiter", default=",", choices=[",", ";"], help="CSV delimiter")
    o.add_argument("--max-results", type=int, metavar="N")
    o.add_argument("--stats", action="store_true", help="also show how complete the OSM data is in this area")
    o.add_argument("--show-query", action="store_true", help="print the Overpass query and exit (no network)")

    n = p.add_argument_group("network")
    n.add_argument("--overpass-url", action="append", metavar="URL",
                   help="Overpass interpreter URL to use instead of the defaults (repeatable; env: OBF_OVERPASS_URL)")
    n.add_argument("--no-cache", action="store_true", help="always query Overpass, ignore cached results")

    p.add_argument("-i", "--interactive", action="store_true", help="step-by-step mode")
    p.add_argument("--lang", choices=["tr", "en"], default=default_lang())
    p.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    return p


def wizard(args: argparse.Namespace) -> None:
    """Fill args by asking questions."""
    t, lang, lim = T[args.lang], args.lang, load_config()["limits"]
    mode = input(t["q_mode"]).strip() or "1"
    if mode == "3":
        args.boundary = input(t["q_boundary"]).strip()
    else:
        if mode == "2":
            args.coords = input(t["q_coords"]).strip()
        else:
            args.place = input(t["q_place"]).strip()
        r = input(t["q_radius"].format(d=lim["default_radius_km"], m=lim["max_radius_km"])).strip()
        args.radius = float(r.replace(",", ".")) if r else None
    while True:
        cats = input(t["q_cats"]).strip() or "cafe"
        if cats == "?":
            print_categories(lang)
            continue
        args.category = [cats]
        break
    tags = input(t["q_tags"]).strip()
    args.tag = [tags] if tags else None
    args.name = input(t["q_name"]).strip() or None
    args.only_phone = input(t["q_phone"]).strip().lower() in t["yes"]
    miss = input(t["q_missing"]).strip()
    args.missing = [miss] if miss else None
    args.output = input(t["q_out"]).strip() or ("isletmeler.xlsx" if lang == "tr" else "businesses.xlsx")


def run(args: argparse.Namespace) -> int:
    lang, t = args.lang, T[args.lang]
    if args.list_categories:
        print_categories(lang)
        return 0

    interactive = args.interactive
    if interactive:
        wizard(args)

    categories = resolve_categories(split_list(args.category), lang)
    tags = split_list(args.tag)
    missing = set(split_list(args.missing))
    filters = Filters(name=args.name or "", only_with_phone=args.only_phone, missing=missing,
                      include_unnamed=args.include_unnamed)
    filters.validate(lang)
    columns = resolve_columns(split_list(args.columns) or None, lang)
    radius = args.radius or load_config()["limits"]["default_radius_km"]

    fmt = args.format or (format_for_path(args.output) if args.output else None)
    if args.output and not fmt:
        raise QueryError(f"{args.output}: {', '.join(FORMATS)}")
    if fmt in BINARY_FORMATS and not args.output:
        raise QueryError(t["binary_stdout"].format(fmt=fmt))

    # --- area (geocoding only when needed) ---
    if args.coords:
        lat, lon = parse_coords(args.coords, lang)
        area = Around(lat, lon, radius)
    elif args.place or args.boundary:
        if args.show_query and args.place:
            raise QueryError("--show-query: --coords" if lang == "en" else "--show-query için --coords kullan")
        geo = NominatimClient(lang=lang)
        if args.boundary:
            places = [p for p in geo.search(args.boundary, limit=8) if p.is_boundary]
            if not places:
                raise GeocoderError(f"{args.boundary}: boundary not found / sınır bulunamadı")
            place = choose(places, args.pick, lang, interactive)
            area = AdminArea(place.osm_id, place.name)
        else:
            place = choose(geo.search(args.place, limit=5), args.pick, lang, interactive)
            area = Around(place.lat, place.lon, radius)
        err(t["using_place"].format(name=place.name))
    else:
        raise QueryError(t["no_area"])

    if args.show_query:
        all_tags = category_tags(categories, lang) + [parse_tag(x, lang) for x in tags]
        print(build_query(area, all_tags, lang=lang))
        return 0

    err(t["searching"])
    result = search(area, categories, tags, filters, merge_duplicates=not args.no_dedupe,
                    max_results=args.max_results, lang=lang, log=err,
                    servers=split_list(args.overpass_url) or None, use_cache=not args.no_cache)
    for w in result.warnings:
        err(w)
    err(t["found"].format(n=len(result.businesses)))

    if args.output:
        fmt = write(args.output, result.businesses, columns, fmt=fmt, lang=lang, delimiter=args.delimiter)
        err(t["saved"].format(path=args.output, fmt=fmt))
    elif fmt:
        sys.stdout.buffer.write(export(fmt, result.businesses, columns, lang=lang, delimiter=args.delimiter))
        sys.stdout.flush()
    else:
        print_table(result.businesses, lang)
        sys.stdout.flush()  # keep the hint (stderr) after the table when piped
        err(t["hint"])
    if args.stats:
        print_coverage(result.coverage, lang)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    args = parser.parse_args(argv)
    if not argv or argv in (["--lang", "tr"], ["--lang", "en"]):
        args.interactive = True
    try:
        return run(args)
    except (QueryError, ValueError) as e:
        err(f"✗ {e}")
        return 1
    except (OverpassError, GeocoderError) as e:
        err(f"✗ {e}")
        return 3
    except (KeyboardInterrupt, EOFError):
        err("\n" + T[args.lang]["bye"])
        return 130


if __name__ == "__main__":
    sys.exit(main())
