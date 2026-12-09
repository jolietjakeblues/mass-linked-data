#!/usr/bin/env python3
"""Koppelt de foto's en tekeningen van Museum Batavialand aan MaSS-vindplaatsen en zet dat om naar RDF.

De records (data/batavia/, zie fetch_batavia.py) noemen het wrak in dcterms:isPartOf, bijvoorbeeld
    "Naam schip: -, Type schip: kogge A57NOP / NA57 tweede helft 13de eeuw Rutten Flevoland"
Daarin staan de kavelcode zoals de beeldbank van de RCE die gebruikt (A57NOP) en de naam in MaSS (NA57).

Per verschillende wrakaanduiding wordt de MaSS-vindplaats gezocht:
    code    de MaSS-code staat in de aanduiding (Flevolandse kavelcode gevolgd door de MaSS-vorm)
    naam    een deel van de aanduiding is gelijk aan precies één naam in MaSS
    tabel   het wrak staat in de koppeltabel van de beeldbank (alleen met --memorix)
De zekerheid is "hoog" bij code, of bij naam en tabel samen; "middel" bij alleen naam; "laag" bij alleen tabel;
"strijdig" als de manieren verschillende vindplaatsen geven.

De uitkomst per aanduiding staat in model/batavia_wrakken.csv. Dat bestand is leidend: wat er staat wordt gebruikt,
ook de kolom "beoordeling" ("ja" of "akkoord" telt altijd mee, "nee" nooit). Een aanduiding die er nog niet in staat,
wordt bij het omzetten ter plekke beoordeeld (zonder de koppeltabel) en gemeld.

Uitvoer: out/batavia.trig, graph https://linkeddata.cultureelerfgoed.nl/rce/mass/graphs/batavialand, met
  - per foto of tekening: soort, naam, nummer, schema:about naar de vindplaats, pagina, beeld en rechten;
  - per vindplaats: de kavelcode als schema:alternateName, zodat een wrak ook op "A57NOP" te vinden is;
  - per foto in de beeldbank van de RCE met hetzelfde nummer: schema:about naar dezelfde vindplaats.

Gebruik:
    python convert_batavia.py                       omzetten (alleen zekerheid hoog)
    python convert_batavia.py --ook middel          ook zekerheid middel (of: middel,laag)
    python convert_batavia.py --tabel-bijwerken     tabel aanvullen met nieuwe aanduidingen en aantallen
    python convert_batavia.py --tabel-bijwerken --memorix beeldbank/koppeltabel_memorix_mass_kandidaten.csv
                                                    alles opnieuw beoordelen, met de koppeltabel van de beeldbank

Nodig: rdflib (pip install rdflib).
"""
from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

from rdflib import Dataset, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD

SDO = Namespace("https://schema.org/")
MASS = "https://mass.cultureelerfgoed.nl/id/"
GRAPH = URIRef("https://linkeddata.cultureelerfgoed.nl/rce/mass/graphs/batavialand")
PAGINA = "https://www.collectienederland.nl/detail/foldout/void_edmrecord/"
SOORTEN = {"fotos": SDO.Photograph, "tekeningen": SDO.VisualArtwork}
KOLOMMEN = ["aanduiding", "aantal_fotos", "aantal_tekeningen", "mass_uri", "mass_naam", "code", "memorix_naam",
            "methode", "zekerheid", "toelichting", "beoordeling"]
GENERIEK = {"onbekend", "noordzee", "waddenzee", "ijsselmeer"}
# Flevolandse kavelcode (A57NOP, Q80/81NOP, K84IIOFL) gevolgd door de vorm die MaSS gebruikt (NA57, NQ80/81)
KAVEL = re.compile(r"([A-Z]{1,2}\d[^\s/]*(?:/\d+)?(?:NOP|OFL|ZFL))\s*/\s*([NOZ][A-Z]{1,2}\d[^\s/]*(?:[/-]\d+\w*)?)")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def kaal(naam: str) -> str:
    """Naam uit de MaSS-lijst zonder het jaartal tussen haakjes aan het eind."""
    return re.sub(r"\s*\([^()]*\)\s*$", "", html.unescape(naam)).strip()


def wraktekst(aanduiding: str) -> str:
    m = re.match(r"Naam schip:\s*(.*?),\s*Type schip:\s*(.*)$", aanduiding)
    return (m.group(2) if m else aanduiding).strip()


def positie(naam: str, tekst: str) -> int:
    m = re.search(r"(?<![A-Za-z0-9])" + re.escape(naam) + r"(?![A-Za-z0-9])", tekst, re.I)
    return m.start() if m else -1


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def mass_namen(data_dir: Path) -> dict[str, dict[str, str]]:
    lijst = json.load(open(data_dir / "list_nl.json", encoding="utf-8"))
    out: dict[str, dict[str, str]] = collections.defaultdict(dict)
    for r in lijst:
        out[norm(kaal(r["name"]))][str(r["id"])] = kaal(r["name"])
    return out


def via_code(tekst: str, mass) -> tuple[dict[str, str], str]:
    """(MaSS-vindplaatsen, kavelcode) voor het eerste wrak in de tekst; "zie ook ..." erna is een verwijzing."""
    m = KAVEL.search(tekst)
    if not m:
        return {}, ""
    code = m.group(2)
    vormen = {code}
    d = re.fullmatch(r"([NOZ][A-Z]{1,2})(\d+)[/-](\d+)(\w*)", code)      # NQ80/81 of NQ80-81 -> NQ80/NQ81
    if d:
        vormen.add(f"{d.group(1)}{d.group(2)}/{d.group(1)}{d.group(3)}{d.group(4)}")
    gevonden: dict[str, str] = {}
    for v in vormen:
        gevonden.update(mass.get(norm(v), {}))
    return gevonden, m.group(1)


def via_naam(tekst: str, mass) -> dict[str, str]:
    """MaSS-vindplaats waarvan de naam in de tekst staat: minstens twee woorden, of één woord met een cijfer."""
    woorden = re.findall(r"[^\s/]+", tekst)
    for n in range(6, 0, -1):
        gevonden: dict[str, str] = {}
        for i in range(len(woorden) - n + 1):
            stuk = " ".join(woorden[i:i + n]).strip(" ,;.()'\"")
            sleutel = norm(stuk)
            if len(sleutel) < 5 or (n == 1 and not re.search(r"\d", stuk)):
                continue
            if re.fullmatch(r"[\d\s.\-]+(eeuw)?", stuk):
                continue
            treffers = mass.get(sleutel)
            if treffers and len(treffers) == 1:
                gevonden.update(treffers)
        if gevonden:
            return gevonden            # de langste aanduiding wint
    return {}


def via_memorix(tekst: str, memorix: list[dict]) -> dict | None:
    """Het wrak uit de koppeltabel van de beeldbank dat in de tekst wordt genoemd."""
    kandidaten = []
    for k in memorix:
        n = k["memorix_naam"].strip()
        code = k["soort_naam"] == "kavelcode Flevoland"
        if len(n) < 4 or (not code and n.lower() in GENERIEK):
            continue
        p = positie(n, tekst)
        if p < 0:
            continue
        if not code and " " not in n and not re.search(r"\d", n) and p > len(tekst) * 0.6:
            continue                   # een los woord achteraan is de plaatsnaam, niet het wrak
        kandidaten.append((0 if code else 1, p, -len(n), k["memorix_naam"]))
    if not kandidaten:
        return None
    kandidaten.sort()
    naam = kandidaten[0][3]
    return next(k for k in memorix if k["memorix_naam"] == naam)


def beoordeel(aanduiding: str, mass, memorix: list[dict]) -> dict:
    tekst = wraktekst(aanduiding)
    rij = dict.fromkeys(KOLOMMEN, "")
    rij["aanduiding"] = aanduiding
    op_code, code = via_code(tekst, mass)
    op_naam = {} if op_code else via_naam(tekst, mass)
    mx = via_memorix(tekst, memorix) if memorix else None
    op_tabel = {}
    if mx:
        rij["memorix_naam"] = mx["memorix_naam"].strip()
        if mx["match_status"] == "kandidaat" and mx["mass_uri"]:
            op_tabel = {mx["mass_uri"].rsplit("/", 1)[-1]: mx["mass_naam"]}

    keuze, methoden, toel = {}, [], []
    if len(op_code) == 1 or len(op_naam) == 1:
        keuze = op_code if len(op_code) == 1 else op_naam
        methoden = ["code" if len(op_code) == 1 else "naam"]
        if op_tabel and set(op_tabel) != set(keuze):
            rij["zekerheid"] = "strijdig"
            toel.append(f"koppeltabel beeldbank zegt {MASS}{next(iter(op_tabel))}")
        elif op_tabel:
            rij["zekerheid"] = "hoog"
            methoden.append("tabel")
        else:
            rij["zekerheid"] = "hoog" if methoden == ["code"] else "middel"
    elif len(op_code) > 1 or len(op_naam) > 1:
        rij["zekerheid"] = "strijdig"
        toel.append("past op meer dan één MaSS-vindplaats: " + ", ".join(sorted({**op_code, **op_naam}.values())))
    elif op_tabel:
        keuze, methoden = op_tabel, ["tabel"]
        rij["zekerheid"] = "laag"
        toel.append("alleen via de koppeltabel van de beeldbank, niet beoordeeld")
    elif code or mx or "/" in tekst or re.search(r"\d", tekst):
        toel.append("wrak niet in MaSS gevonden")
    else:
        toel.append("alleen een scheepstype, geen wrak")
    if keuze:
        mid, naam = next(iter(keuze.items()))
        rij["mass_uri"], rij["mass_naam"] = MASS + mid, naam
    if methoden[:1] == ["code"]:
        rij["code"] = code
    rij["methode"] = "+".join(methoden)
    rij["toelichting"] = "; ".join(toel)
    return rij


def read_table(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r["aanduiding"]: {k: (r.get(k) or "") for k in KOLOMMEN} for r in csv.DictReader(f, delimiter=";")}


def write_table(path: Path, rijen: dict[str, dict]) -> None:
    volgorde = {"strijdig": 0, "laag": 1, "middel": 2, "hoog": 3, "": 4}
    def sleutel(r):
        return (volgorde.get(r["zekerheid"], 4), -(int(r["aantal_fotos"] or 0) + int(r["aantal_tekeningen"] or 0)),
                r["aanduiding"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, KOLOMMEN, delimiter=";", lineterminator="\n")
        w.writeheader()
        for r in sorted(rijen.values(), key=sleutel):
            w.writerow(r)


def datum(waarden: list[str]):
    """Een nette datum uit dcterms:created ("1978-09-27 1978-09-27", "1985"); anders niets."""
    delen = {d for w in waarden for d in w.split()}
    if len(delen) != 1:
        return None
    d = delen.pop()
    for patroon, soort in ((r"\d{4}-\d{2}-\d{2}", XSD.date), (r"\d{4}-\d{2}", XSD.gYearMonth), (r"\d{4}", XSD.gYear)):
        if re.fullmatch(patroon, d):
            return Literal(d, datatype=soort)
    return None


def iri(tekst: str) -> URIRef:
    return URIRef(quote(tekst, safe=":/?#[]@!$&'()*+,;=%-._~"))


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", default=str(here / "data"))
    p.add_argument("--tabel", default=str(here / "model" / "batavia_wrakken.csv"))
    p.add_argument("--out", default=str(here / "out" / "batavia.trig"))
    p.add_argument("--ook", default="", help="extra zekerheidsniveaus: middel, laag (kommagescheiden)")
    p.add_argument("--tabel-bijwerken", action="store_true", help="vul de tabel aan in plaats van om te zetten")
    p.add_argument("--memorix", help="koppeltabel van de beeldbank; met --tabel-bijwerken wordt alles opnieuw beoordeeld")
    args = p.parse_args(argv)
    data = Path(args.data_dir)
    niveaus = {"hoog"} | {x.strip() for x in args.ook.split(",") if x.strip()}

    sets = {naam: read_jsonl(data / "batavia" / f"{naam}.jsonl") for naam in SOORTEN}
    if not any(sets.values()):
        print("Geen gegevens van Batavialand in data/batavia/; er is niets omgezet.")
        return 0
    mass = mass_namen(data)
    bekend = {i for d in mass.values() for i in d}
    aantallen = {naam: collections.Counter(w for r in recs for w in r.get("wrak", [])) for naam, recs in sets.items()}
    aanduidingen = sorted(set().union(*aantallen.values()))
    tabel = read_table(Path(args.tabel))

    if args.tabel_bijwerken:
        memorix = []
        if args.memorix:
            with open(args.memorix, encoding="utf-8-sig", newline="") as f:
                memorix = [r for r in csv.DictReader(f, delimiter=";") if r["memorix_naam"].strip()]
        nieuw = 0
        for a in aanduidingen:
            oud = tabel.get(a)
            if oud is None or memorix:
                rij = beoordeel(a, mass, memorix)
                rij["beoordeling"] = oud["beoordeling"] if oud else ""
                nieuw += oud is None
                tabel[a] = rij
            tabel[a]["aantal_fotos"] = aantallen["fotos"].get(a, 0)
            tabel[a]["aantal_tekeningen"] = aantallen["tekeningen"].get(a, 0)
        for a in set(tabel) - set(aanduidingen):          # komt niet meer voor in de bron
            tabel[a]["aantal_fotos"] = tabel[a]["aantal_tekeningen"] = 0
        write_table(Path(args.tabel), tabel)
        z = collections.Counter(r["zekerheid"] or "geen vindplaats" for r in tabel.values())
        print(f"Tabel bijgewerkt: {len(tabel)} aanduidingen, {nieuw} nieuw"
              f"{' (alles opnieuw beoordeeld met de koppeltabel)' if memorix else ''}")
        print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(z.items())))
        return 0

    # omzetten
    nieuw, vervallen = [], []
    doel: dict[str, tuple[str, str]] = {}                # aanduiding -> (mass_uri, kavelcode)
    for a in aanduidingen:
        rij = tabel.get(a)
        if rij is None:
            rij = beoordeel(a, mass, [])
            nieuw.append(rij)
        b = rij["beoordeling"].strip().lower()
        if not rij["mass_uri"] or b in ("nee", "afgekeurd"):
            continue
        if b not in ("ja", "akkoord") and rij["zekerheid"] not in niveaus:
            continue
        if rij["mass_uri"].rsplit("/", 1)[-1] not in bekend:
            vervallen.append(rij)
            continue
        doel[a] = (rij["mass_uri"], rij["code"])

    ds = Dataset()
    ds.bind("schema", SDO)
    g = ds.graph(GRAPH)
    per_nummer: dict[str, set[str]] = collections.defaultdict(set)
    telling = collections.Counter()
    for naam, recs in sets.items():
        for r in recs:
            vindplaatsen = {doel[w][0] for w in r.get("wrak", []) if w in doel}
            if not vindplaatsen:
                continue
            telling[naam] += 1
            s = iri(r["uri"])
            nummer = (r.get("nummer") or [r["id"]])[0]
            titel = (r.get("beschrijving") or r.get("titel") or [f"{(r.get('soort') or [naam])[0]} {nummer}"])[0]
            g.add((s, RDF.type, SOORTEN[naam]))
            g.add((s, SDO.name, Literal(titel)))
            g.add((s, SDO.identifier, Literal(nummer)))
            g.add((s, SDO.url, iri(PAGINA + r["id"])))
            if r.get("beeld"):
                g.add((s, SDO.image, iri(r["beeld"])))
            rechten = r.get("rechten", "")
            if "creativecommons.org" in rechten:
                g.add((s, SDO.license, iri(rechten)))
            elif rechten.startswith("http"):
                g.add((s, SDO.usageInfo, iri(rechten)))
            d = datum(r.get("datering", []))
            if d is not None:
                g.add((s, SDO.dateCreated, d))
            for v in vindplaatsen:
                g.add((s, SDO.about, URIRef(v)))
            if naam == "fotos":
                per_nummer[norm(nummer)] |= vindplaatsen

    codes = collections.defaultdict(set)
    for a, (uri, code) in doel.items():
        if code:
            codes[uri].add(code)
    for uri, cs in codes.items():
        for c in cs:
            g.add((URIRef(uri), SDO.alternateName, Literal(c)))

    for b in read_jsonl(data / "batavia" / "rce_beeldbank.jsonl"):
        for v in per_nummer.get(norm(re.sub(r"^\[MA\]", "", b["nummer"])), ()):
            g.add((URIRef(b["foto"]), SDO.about, URIRef(v)))
            telling["beeldbank"] += 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ds.serialize(destination=str(out), format="trig")

    regels = [
        "### Batavialand omzetten",
        f"- foto's bij een MaSS-vindplaats: {telling['fotos']} van {len(sets['fotos'])}",
        f"- tekeningen bij een MaSS-vindplaats: {telling['tekeningen']} van {len(sets['tekeningen'])}",
        f"- foto's in de beeldbank van de RCE met hetzelfde nummer: {telling['beeldbank']}",
        f"- vindplaatsen met beeldmateriaal: {len({o for o in g.objects(None, SDO.about)})}",
        f"- vindplaatsen met een kavelcode als alternatieve naam: {len(codes)}",
        f"- triples: {len(g)} (zekerheid: {', '.join(sorted(niveaus))})",
    ]
    if nieuw:
        regels.append(f"- LET OP: {len(nieuw)} aanduidingen staan nog niet in model/batavia_wrakken.csv "
                      f"(draai convert_batavia.py --tabel-bijwerken); "
                      f"{sum(1 for r in nieuw if r['aanduiding'] in doel)} daarvan zijn nu al gekoppeld")
    if vervallen:
        regels.append(f"- LET OP: {len(vervallen)} aanduidingen wijzen naar een vindplaats die niet meer in MaSS staat: "
                      + ", ".join(sorted({r['mass_uri'] for r in vervallen})))
    print("\n".join(regels) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
