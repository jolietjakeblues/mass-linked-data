#!/usr/bin/env python3
"""Zet de opgehaalde MaSS-JSON (map data/) om naar RDF volgens model/MODEL.md.

Uitvoer is één TriG-bestand met twee graphs: de vindplaatsen met alles wat
erbij hoort, en de typenlijst met de koppeling naar de Cultuurhistorische
Thesaurus (uit model/typen_mapping.csv).

Nodig: rdflib (pip install rdflib).
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

from rdflib import Dataset, Literal, Namespace, URIRef
from rdflib.namespace import RDF, SKOS, XSD

SITE = "https://mass.cultureelerfgoed.nl/"
MASS = Namespace(SITE + "id/")
SDO = Namespace("https://schema.org/")
GEO = Namespace("http://www.opengis.net/ont/geosparql#")
# Graphnamen volgen de conventie van de Linked Data Voorziening
GRAPHS = "https://linkeddata.cultureelerfgoed.nl/rce/mass/graphs/"
G_SITES = URIRef(GRAPHS + "sites")
G_TYPES = URIRef(GRAPHS + "typen")
SCHEME = MASS["type"]

LANGS = ("nl", "en")
VEHICLE = {"wreck": "ship", "plane": "aircraft"}  # typen met een eigen voertuigknoop
MAIN_TYPES = {
    "wreck": ("Scheepswrak", "Shipwreck"),
    "plane": ("Vliegtuigwrak", "Aircraft wreck"),
    "site": ("Vindplaats", "Site"),
    "structure": ("Structuur", "Structure"),
    "other": ("Overig", "Other"),
}
TEXT_SECTIONS = ("h-history", "h-description", "h-status")
EVENT_NAMES = {
    "loss": {"nl": "Ondergang van {}", "en": "Loss of {}"},
    "discovery": {"nl": "Ontdekking van {}", "en": "Discovery of {}"},
}
YEAR_PROPS = {
    "firstyear": {"nl": "Beginjaar", "en": "First year"},
    "lastyear": {"nl": "Eindjaar", "en": "Last year"},
}


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def clean(text) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def gyear(value):
    """'1648' -> "1648"^^xsd:gYear; '-241' -> "-0241". Jaar 0 en leeg geven None."""
    if value in (None, ""):
        return None
    y = int(value)
    if y == 0:
        return None
    return Literal(("-" if y < 0 else "") + f"{abs(y):04d}", datatype=XSD.gYear)


class _Text(HTMLParser):
    """HTML naar platte tekst; figuren, tabellen en ingesloten spelers vallen weg."""
    SKIP = {"figure", "table", "iframe", "script", "style"}
    BLOCK = {"p", "br", "li", "h2", "h3", "h4", "ul", "ol", "div", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK and not self.skip:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK and not self.skip:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def to_text(fragment: str) -> str:
    p = _Text()
    p.feed(fragment)
    lines = [clean(l) for l in "".join(p.out).replace("\xa0", " ").split("\n")]
    return "\n".join(l for l in lines if l)


def sections(body: str) -> dict:
    """Splitst de body in secties: id -> (kop, taalattribuut of '', inhoud)."""
    out = {}
    parts = re.split(r'<h1 id="([^"]+)">(.*?)</h1>', body or "", flags=re.S)
    for i in range(1, len(parts) - 2, 3):
        sid, title, rest = parts[i], parts[i + 1], parts[i + 2].strip()
        m = re.match(r"<div([^>]*)>(.*)</div>\s*$", rest, flags=re.S)
        attrs, inner = (m.group(1), m.group(2)) if m else ("", rest)
        lang = re.search(r'lang="([^"]+)"', attrs)
        out[sid] = (to_text(title), lang.group(1) if lang else "", inner)
    return out


def description(body: str, lang: str):
    """Tekst van de inhoudelijke secties. Een sectie met een lang-attribuut is
    een terugval op de andere taal en telt hier niet mee."""
    blocks = []
    for sid in TEXT_SECTIONS:
        if sid not in sections(body):
            continue
        title, sec_lang, inner = sections(body)[sid]
        if sec_lang and sec_lang != lang:
            continue
        text = to_text(inner)
        if text:
            blocks.append(f"{title}\n{text}")
    return "\n\n".join(blocks)


def metavalues(body: str):
    m = re.search(r'<table class="metavalues">(.*?)</table>', body or "", flags=re.S)
    if not m:
        return []
    rows = re.findall(r'<th scope="row">(.*?)</th>\s*<td>(.*?)</td>', m.group(1), flags=re.S)
    return [(to_text(k), to_text(v)) for k, v in rows]


def images(body: str):
    seen = []
    for src in re.findall(r'<img[^>]+src="([^"]+)"', body or ""):
        src = src.split("?")[0]
        url = src if src.startswith("http") else SITE.rstrip("/") + src
        if url not in seen:
            seen.append(url)
    return seen


def load_mapping(path: Path, with_proposals: bool):
    """slug -> [(relatie, uri)] uit de mappingtabel."""
    out = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            ok = row.get("akkoord", "").strip().lower() == "ja"
            rel = row.get("voorstel", "").strip()
            if row.get("cht_uri") and rel in ("exactMatch", "closeMatch", "broadMatch") and (ok or with_proposals):
                out.setdefault((row["soort"], row["slug"]), []).append((rel, row["cht_uri"]))
    return out


def convert(args) -> int:
    data = Path(args.data_dir)
    lists = {l: {str(r["id"]): r for r in json.loads((data / f"list_{l}.json").read_text(encoding="utf-8"))}
             for l in LANGS}
    mapping = load_mapping(Path(args.mapping), args.met_voorstellen)
    only = {x.strip() for x in args.ids.split(",") if x.strip()}

    ds = Dataset()
    for prefix, ns in (("schema", SDO), ("geo", GEO), ("skos", SKOS), ("xsd", XSD), ("mass", MASS)):
        ds.bind(prefix, ns)
    g = ds.graph(G_SITES)
    t = ds.graph(G_TYPES)
    warnings, done, skipped = [], 0, 0

    def both(graph, s, p, values: dict):
        for lang in LANGS:
            if values.get(lang):
                graph.add((s, p, Literal(values[lang], lang=lang)))

    def concept(kind: str, key: str, labels: dict, broader=None) -> URIRef:
        c = MASS[f"{kind}/{key}"]
        if (c, RDF.type, SKOS.Concept) not in t:
            t.add((c, RDF.type, SKOS.Concept))
            t.add((c, SKOS.inScheme, SCHEME))
            both(t, c, SKOS.prefLabel, labels)
            if broader is None:
                t.add((c, SKOS.topConceptOf, SCHEME))
            for rel, uri in mapping.get(("hoofdtype" if kind == "type" else "subtype", key), []):
                t.add((c, SKOS[rel], URIRef(uri)))
        if broader is not None:
            t.add((c, SKOS.broader, broader))
        return c

    t.add((SCHEME, RDF.type, SKOS.ConceptScheme))
    both(t, SCHEME, SKOS.prefLabel, {"nl": "MaSS-typen", "en": "MaSS types"})

    for i in sorted(lists["nl"], key=lambda x: int(x)):
        if only and i not in only:
            continue
        path = data / "records" / "nl" / f"{i}.json"
        if not path.exists():
            skipped += 1
            continue
        rec = {"nl": json.loads(path.read_text(encoding="utf-8"))}
        en_path = data / "records" / "en" / f"{i}.json"
        if en_path.exists():
            rec["en"] = json.loads(en_path.read_text(encoding="utf-8"))
        r, li = rec["nl"], {l: lists[l].get(i, {}) for l in LANGS}
        kind = r["type"]
        name = clean(r["name"])
        site = MASS[i]
        # De code kan wijzigen; de lijst is altijd de laatste stand, het record soms nog niet
        page = URIRef(SITE + (li["nl"].get("code") or r["code"]))

        # Typen
        main = concept("type", kind, dict(zip(LANGS, MAIN_TYPES.get(kind, (kind, kind)))))
        sub = None
        sub_nl = clean(li["nl"].get("subtype"))
        if sub_nl:
            sub = concept("subtype", slug(sub_nl), {"nl": sub_nl, "en": clean(li["en"].get("subtype"))}, broader=main)

        # Vindplaats
        g.add((site, RDF.type, SDO.Place))
        g.add((site, SDO.identifier, Literal(i)))
        g.add((site, SDO.name, Literal(name)))
        g.add((site, SDO.additionalType, main))
        g.add((site, SDO.mainEntityOfPage, page))
        for lang in LANGS:
            if lang in rec:
                text = description(rec[lang].get("body"), lang)
                if text:
                    g.add((site, SDO.description, Literal(text, lang=lang)))
        for url in images(r.get("body")):
            g.add((site, SDO.image, URIRef(url)))

        loc = {l: clean((rec.get(l) or li[l]).get("location")) for l in LANGS}
        if loc["nl"] or loc["en"]:
            where = MASS[f"{i}/location"]
            g.add((site, SDO.containedInPlace, where))
            g.add((where, RDF.type, SDO.Place))
            both(g, where, SDO.name, loc)

        if r.get("lat") and r.get("lon"):
            lat, lon = r["lat"], r["lon"]
            coords, geom = MASS[f"{i}/geo"], MASS[f"{i}/geometry"]
            g.add((site, SDO.geo, coords))
            g.add((coords, RDF.type, SDO.GeoCoordinates))
            g.add((coords, SDO.latitude, Literal(lat, datatype=XSD.decimal)))
            g.add((coords, SDO.longitude, Literal(lon, datatype=XSD.decimal)))
            g.add((site, GEO.hasGeometry, geom))
            g.add((geom, RDF.type, GEO.Geometry))
            g.add((geom, GEO.asWKT, Literal(f"POINT({float(lon)} {float(lat)})", datatype=GEO.wktLiteral)))
        else:
            warnings.append((i, name, "geen coördinaten"))

        # Pagina: auteur, datums en licentie horen bij de beschrijving, niet bij de plek
        g.add((page, RDF.type, SDO.WebPage))
        g.add((page, SDO.mainEntity, site))
        for key, prop in (("created_on", SDO.dateCreated), ("modified_on", SDO.dateModified)):
            if r.get(key):
                g.add((page, prop, Literal(r[key].replace(" ", "T"), datatype=XSD.dateTime)))
        if (r.get("license") or {}).get("href"):
            g.add((page, SDO.license, URIRef(r["license"]["href"])))
        if clean(r.get("author")):
            person = MASS[f"person/{slug(r['author'])}"]
            g.add((page, SDO.author, person))
            g.add((person, RDF.type, SDO.Person))
            g.add((person, SDO.name, Literal(clean(r["author"]))))

        # Jaartallen
        first, last = r.get("firstyear"), r.get("lastyear")
        if first == "0" or last == "0":
            warnings.append((i, name, "jaar 0 overgeslagen"))
        if first and last and int(first) > int(last):
            warnings.append((i, name, f"beginjaar {first} ligt na eindjaar {last}"))

        def event(key: str, about=None) -> URIRef:
            e = MASS[f"{i}/event/{key}"]
            g.add((e, RDF.type, SDO.Event))
            both(g, e, SDO.name, {l: EVENT_NAMES[key][l].format(name) for l in LANGS})
            g.add((e, SDO.location, site))
            g.add((site, SDO.subjectOf, e))
            if about is not None:
                g.add((e, SDO.about, about))
            return e

        if kind in VEHICLE:
            obj = MASS[f"{i}/{VEHICLE[kind]}"]
            g.add((obj, RDF.type, SDO.Vehicle))
            g.add((obj, SDO.name, Literal(name)))
            if sub is not None:
                g.add((obj, SDO.additionalType, sub))
            if r.get("countrycode"):
                country = MASS[f"country/{r['countrycode']}"]
                g.add((obj, SDO.countryOfOrigin, country))
                g.add((country, RDF.type, SDO.Country))
                g.add((country, SDO.identifier, Literal(r["countrycode"])))
                both(g, country, SDO.name, {l: clean((rec.get(l) or {}).get("country")) for l in LANGS})
            # Bouw of indienststelling
            if r.get("firstdate"):
                g.add((obj, SDO.productionDate, Literal(r["firstdate"], datatype=XSD.date)))
            elif gyear(first) is not None:
                if gyear(r.get("firstyearend")) is not None:
                    g.add((obj, SDO.productionDate, Literal(f"{gyear(first)}/{gyear(r['firstyearend'])}")))
                else:
                    g.add((obj, SDO.productionDate, gyear(first)))
            # Tabel met scheepsgegevens
            rows = {l: metavalues((rec.get(l) or {}).get("body")) for l in LANGS}
            for n, (k_nl, v_nl) in enumerate(rows["nl"], start=1):
                pv = MASS[f"{i}/property/{n}"]
                k_en, v_en = rows["en"][n - 1] if len(rows["en"]) == len(rows["nl"]) else ("", "")
                g.add((obj, SDO.additionalProperty, pv))
                g.add((pv, RDF.type, SDO.PropertyValue))
                both(g, pv, SDO.name, {"nl": k_nl, "en": k_en})
                if v_nl == v_en:  # taalonafhankelijk, zoals een naam of aantal
                    g.add((pv, SDO.value, Literal(v_nl)))
                else:
                    both(g, pv, SDO.value, {"nl": v_nl, "en": v_en})
            # Ondergang: het scharnier tussen voertuig en vindplaats
            loss = event("loss", about=obj)
            if r.get("lastdate"):
                g.add((loss, SDO.startDate, Literal(r["lastdate"], datatype=XSD.date)))
            elif gyear(last) is not None:
                g.add((loss, SDO.startDate, gyear(last)))
                if gyear(r.get("lastyearend")) is not None:
                    g.add((loss, SDO.endDate, gyear(r["lastyearend"])))
        else:
            if sub is not None:
                g.add((site, SDO.additionalType, sub))
            # Betekenis van begin- en eindjaar is bij deze typen niet gedocumenteerd
            for key in ("firstyear", "lastyear"):
                if gyear(r.get(key)) is not None:
                    pv = MASS[f"{i}/property/{key}"]
                    g.add((site, SDO.additionalProperty, pv))
                    g.add((pv, RDF.type, SDO.PropertyValue))
                    g.add((pv, SDO.propertyID, Literal(key)))
                    both(g, pv, SDO.name, YEAR_PROPS[key])
                    g.add((pv, SDO.value, gyear(r[key])))

        if gyear(li["nl"].get("discovery")) is not None:
            g.add((event("discovery"), SDO.startDate, gyear(li["nl"]["discovery"])))
        done += 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ds.serialize(destination=str(out), format="trig", encoding="utf-8")
    print(f"{done} records omgezet, {skipped} overgeslagen (nog niet opgehaald)")
    print(f"{len(g)} triples in {G_SITES}, {len(t)} in {G_TYPES}")
    print(f"geschreven: {out}")
    if warnings:
        print(f"{len(warnings)} meldingen over de brongegevens:")
        for i, name, msg in warnings[: args.max_warnings]:
            print(f"  {i} {name}: {msg}")
        if len(warnings) > args.max_warnings:
            print(f"  ... en {len(warnings) - args.max_warnings} meer")
    return 0


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", default=str(here / "data"))
    p.add_argument("--mapping", default=str(here / "model" / "typen_mapping.csv"))
    p.add_argument("--out", default=str(here / "out" / "mass.trig"))
    p.add_argument("--ids", default="", help="alleen deze id's omzetten, gescheiden door komma's")
    p.add_argument("--met-voorstellen", action="store_true",
                   help="neem ook thesauruskoppelingen mee die nog niet op akkoord staan (alleen voor een proef)")
    p.add_argument("--max-warnings", type=int, default=20)
    return convert(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
