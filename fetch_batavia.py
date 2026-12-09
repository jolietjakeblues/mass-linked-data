#!/usr/bin/env python3
"""Haalt de foto's en tekeningen van de maritieme archeologische rijkscollectie (Museum Batavialand) op.

Bron is de OAI-PMH van Collectie Nederland (formaat edm). Van elk record blijft alleen over wat nodig is om het aan
een MaSS-vindplaats te koppelen en te tonen: nummer, soort, beschrijving, datering, de verwijzing naar het wrak
(dcterms:isPartOf), het beeld en de rechten. Namen van makers worden niet bewaard.

Uitvoer in data/batavia/, één regel JSON per record, gesorteerd op nummer:
    fotos.jsonl, tekeningen.jsonl      de records van Collectie Nederland
    rce_beeldbank.jsonl                inventarisnummer en URI van de maritieme foto's in de beeldbank van de RCE
                                       (uit de Linked Data Voorziening), om dezelfde foto's daar te kunnen aanwijzen

Elke run haalt alles opnieuw op: de bron meldt geen verwijderde records. Een set wordt alleen overschreven als hij
volledig is binnengekomen en niet sterk is gekrompen.

Alleen de standaardbibliotheek van Python is nodig.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

OAI = "https://prod.dcn.hubs.delving.org/api/oai-pmh/"
SPARQL = "https://api.linkeddata.cultureelerfgoed.nl/datasets/rce/afbeeldingen/sparql"
USER_AGENT = "mass-linked-data/1.0"
SETS = {
    "fotos": "maritieme-archeologische-rijkscollectie-fotos",
    "tekeningen": "maritieme-archeologische-rijkscollectie-bouwkundige-tekeningen",
    # de vondsten hebben dezelfde wrakverwijzing, maar staan nog niet in het model (zie model/MODEL.md)
    "vondsten": "maritieme-archeologische-rijkscollectie-maritieme-vondsten",
}
STANDAARD = "fotos,tekeningen"
BEELDBANK_COLLECTIES = ("Maritieme archeologie", "RCE - Maritieme Archeologie")

NS = {
    "oai": "http://www.openarchives.org/OAI/2.0/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "edm": "http://www.europeana.eu/schemas/edm/",
    "nave": "http://schemas.delving.eu/nave/terms/",
    "ore": "http://www.openarchives.org/ore/terms/",
}
RDF_ABOUT = f"{{{NS['rdf']}}}about"
RDF_RESOURCE = f"{{{NS['rdf']}}}resource"


def get(url: str, data: bytes | None = None, accept: str = "*/*", tries: int = 4) -> bytes:
    """Haalt een adres op; bij een storing wordt het na 10, 30 en 90 seconden opnieuw geprobeerd."""
    waits = [10, 30, 90]
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": accept})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == tries - 1:
                raise
            print(f"  storing ({e}); opnieuw over {waits[attempt]} s", file=sys.stderr)
            time.sleep(waits[attempt])
    raise RuntimeError("onbereikbaar")


def texts(node, path: str) -> list[str]:
    return [" ".join(e.text.split()) for e in node.findall(path, NS) if e.text and e.text.strip()]


def parse_record(rec) -> dict | None:
    """Zet één OAI-record om naar de compacte vorm; None als er geen beschrijving van het object in zit."""
    ident = rec.findtext("oai:header/oai:identifier", namespaces=NS)
    cho = agg = extra = None
    for d in rec.iterfind(".//rdf:Description", NS):
        types = {t.get(RDF_RESOURCE) for t in d.findall("rdf:type", NS)}
        if NS["edm"] + "ProvidedCHO" in types:
            cho = d
        elif NS["ore"] + "Aggregation" in types:
            agg = d
        elif NS["nave"] + "DelvingResource" in types:
            extra = d
    if cho is None or not ident:
        return None
    out = {"id": ident.strip(), "uri": cho.get(RDF_ABOUT)}
    for key, path in (("nummer", "dc:identifier"), ("soort", "dc:type"), ("beschrijving", "dc:description"),
                      ("titel", "dc:title"), ("datering", "dcterms:created"), ("wrak", "dcterms:isPartOf")):
        values = texts(cho, path)
        if values:
            out[key] = values
    if agg is not None:
        beeld = [e.get(RDF_RESOURCE) for e in agg.findall("edm:isShownBy", NS) if e.get(RDF_RESOURCE)]
        rechten = [e.get(RDF_RESOURCE) for e in agg.findall("edm:rights", NS) if e.get(RDF_RESOURCE)]
        if beeld:
            out["beeld"] = beeld[0]
        if rechten:
            out["rechten"] = rechten[0]
    if extra is not None:
        coll = texts(extra, "nave:collection")
        if coll:
            out["collectie"] = coll[0]
    return out


def harvest(set_spec: str, delay: float) -> tuple[dict[str, dict], int, int]:
    """Geeft (records per id, aantal door de bron aangekondigd, aantal records zonder objectbeschrijving)."""
    records: dict[str, dict] = {}
    announced, skipped, pages = -1, 0, 0
    params = {"verb": "ListRecords", "metadataPrefix": "edm", "set": set_spec}
    while True:
        root = ET.fromstring(get(OAI + "?" + urllib.parse.urlencode(params)))
        err = root.find("oai:error", NS)
        if err is not None:
            raise RuntimeError(f"OAI-fout {err.get('code')}: {err.text}")
        for rec in root.iterfind("oai:ListRecords/oai:record", NS):
            parsed = parse_record(rec)
            if parsed is None:
                skipped += 1
            else:
                records[parsed["id"]] = parsed
        pages += 1
        token = root.find("oai:ListRecords/oai:resumptionToken", NS)
        if token is not None and token.get("completeListSize"):
            announced = int(token.get("completeListSize"))
        if pages % 50 == 0:
            print(f"  {len(records)} records", flush=True)
        if token is None or not (token.text or "").strip():
            break
        params = {"verb": "ListRecords", "resumptionToken": token.text.strip()}
        time.sleep(delay)
    return records, announced, skipped


def beeldbank() -> list[dict]:
    """De maritieme foto's in de beeldbank van de RCE: URI en inventarisnummer."""
    graph = "https://linkeddata.cultureelerfgoed.nl/rce/afbeeldingen/graphs/photos"

    def select(query: str) -> list[dict]:
        raw = get(SPARQL, data=urllib.parse.urlencode({"query": "PREFIX sdo: <https://schema.org/>\n" + query}).encode(),
                  accept="application/sparql-results+json")
        return json.loads(raw)["results"]["bindings"]

    # Eerst de collecties, dan per collectie de foto's: in één vraag loopt het eindpunt in een time-out.
    # STR(): de namen hebben een taalaanduiding.
    names = ", ".join(json.dumps(n, ensure_ascii=False) for n in BEELDBANK_COLLECTIES)
    collecties = [b["c"]["value"] for b in select(
        f"SELECT ?c WHERE {{ GRAPH <{graph}> {{ ?c a sdo:Collection ; sdo:name ?naam . "
        f"FILTER(STR(?naam) IN ({names})) }} }}")]
    if not collecties:
        raise RuntimeError("de collecties zijn niet gevonden")
    rows: dict[str, dict] = {}
    step = 2000
    for c in collecties:
        offset = 0
        while True:
            bindings = select(
                f"SELECT ?foto ?nummer WHERE {{ GRAPH <{graph}> {{ ?foto sdo:isPartOf <{c}> ; sdo:identifier ?i . "
                f'?i sdo:propertyID "inventarisnummer" ; sdo:value ?nummer . }} }} '
                f"ORDER BY ?foto ?nummer LIMIT {step} OFFSET {offset}")
            for b in bindings:
                rows[b["foto"]["value"] + "|" + b["nummer"]["value"]] = {
                    "foto": b["foto"]["value"], "nummer": b["nummer"]["value"]}
            if len(bindings) < step:
                break
            offset += step
    return [rows[k] for k in sorted(rows)]


def write_jsonl(path: Path, rows: list[dict]) -> bool:
    """Schrijft alleen als de inhoud is gewijzigd; geeft terug of er is geschreven."""
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for _ in f)


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", default=str(here / "data" / "batavia"))
    p.add_argument("--sets", default=STANDAARD, help=f"kommagescheiden, uit: {', '.join(SETS)} (standaard {STANDAARD})")
    p.add_argument("--delay", type=float, default=0.3, help="pauze tussen OAI-pagina's in seconden")
    p.add_argument("--min-ratio", type=float, default=0.9,
                   help="een set die kleiner is dan dit deel van de vorige keer wordt niet overschreven")
    p.add_argument("--geen-beeldbank", action="store_true", help="sla de lijst uit de beeldbank van de RCE over")
    args = p.parse_args(argv)
    out = Path(args.data_dir)
    lines, code = [], 0

    for name in [s.strip() for s in args.sets.split(",") if s.strip()]:
        if name not in SETS:
            print(f"Onbekende set: {name}", file=sys.stderr)
            return 2
        print(f"{name}: ophalen ...", flush=True)
        try:
            records, announced, skipped = harvest(SETS[name], args.delay)
        except Exception as e:  # een storing bij de bron mag de bestaande gegevens niet aantasten
            lines.append(f"- {name}: NIET opgehaald ({e}); de bestaande gegevens blijven staan")
            code = 1
            continue
        path = out / f"{name}.jsonl"
        before = count_lines(path)
        got = len(records) + skipped
        if announced >= 0 and got != announced:
            lines.append(f"- {name}: ONVOLLEDIG, {got} van {announced} records; niet overschreven")
            code = 1
        elif before and len(records) < before * args.min_ratio:
            lines.append(f"- {name}: gekrompen van {before} naar {len(records)} records; niet overschreven")
            code = 2
        else:
            changed = write_jsonl(path, [records[k] for k in sorted(records)])
            with_ref = sum(1 for r in records.values() if r.get("wrak"))
            lines.append(f"- {name}: {len(records)} records, {with_ref} met een wrakverwijzing"
                         f"{f', {skipped} zonder beschrijving overgeslagen' if skipped else ''}"
                         f" ({'gewijzigd' if changed else 'ongewijzigd'}, was {before})")

    if not args.geen_beeldbank:
        try:
            rows = beeldbank()
            path = out / "rce_beeldbank.jsonl"
            before = count_lines(path)
            if before and len(rows) < before * args.min_ratio:
                lines.append(f"- beeldbank RCE: gekrompen van {before} naar {len(rows)}; niet overschreven")
            else:
                changed = write_jsonl(path, rows)
                lines.append(f"- beeldbank RCE: {len(rows)} inventarisnummers "
                             f"({'gewijzigd' if changed else 'ongewijzigd'})")
        except Exception as e:
            lines.append(f"- beeldbank RCE: NIET opgehaald ({e}); de bestaande lijst blijft staan")

    summary = "### Batavialand ophalen\n" + "\n".join(lines) + "\n"
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
