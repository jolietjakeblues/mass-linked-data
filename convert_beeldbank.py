#!/usr/bin/env python3
"""Zet de koppeltabel Memorix -> MaSS om naar de koppelgraph met de beeldbank.

Per gekoppeld Memorix-record krijgt de MaSS-vindplaats:
- de Memorix-naam als schema:alternateName (als die afwijkt van de MaSS-naam);
- de Memorix-UUID en het Priref als schema:identifier (schema:PropertyValue);
- een rdfs:seeAlso naar de vondstlocatie in CHO, als de tabel er een noemt.

Alleen rijen met 'akkoord' in de kolom beoordeling gaan mee. Met --met-kandidaten
gaan voor een proef ook de nog niet beoordeelde rijen met status 'kandidaat' mee.

Nodig: rdflib (pip install rdflib).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from rdflib import Dataset, Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS

SITE = "https://mass.cultureelerfgoed.nl/"
MASS = Namespace(SITE + "id/")
SDO = Namespace("https://schema.org/")
G_LINKS = URIRef("https://linkeddata.cultureelerfgoed.nl/rce/mass/graphs/beeldbank")
NAMES = {
    "memorix-uuid": {"nl": "UUID van het scheepswrak in Memorix Maior (beeldbank RCE)",
                     "en": "UUID of the shipwreck in Memorix Maior (RCE image library)"},
    "memorix-priref": {"nl": "Priref van het scheepswrak in Memorix Maior (beeldbank RCE)",
                       "en": "Priref of the shipwreck in Memorix Maior (RCE image library)"},
}


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--tabel", required=True, help="de koppeltabel (CSV, puntkomma-gescheiden)")
    p.add_argument("--out", default=str(here / "out" / "beeldbank.trig"))
    p.add_argument("--data-dir", default=str(here / "data"),
                   help="map met list_nl.json, om te controleren of de MaSS-records nog bestaan")
    p.add_argument("--met-kandidaten", action="store_true",
                   help="neem ook onbeoordeelde rijen met status 'kandidaat' mee (alleen voor een proef)")
    args = p.parse_args(argv)

    with open(args.tabel, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    known = {}
    list_path = Path(args.data_dir) / "list_nl.json"
    if list_path.exists():
        known = {str(r["id"]): r for r in json.loads(list_path.read_text(encoding="utf-8"))}

    ds = Dataset()
    for prefix, ns in (("schema", SDO), ("mass", MASS), ("rdfs", RDFS)):
        ds.bind(prefix, ns)
    g = ds.graph(G_LINKS)
    used, skipped, problems = 0, {}, []

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    for row in rows:
        verdict = row.get("beoordeling", "").strip().lower()
        if verdict in ("akkoord", "ja"):
            pass
        elif verdict:
            skip("beoordeeld, niet akkoord")
            continue
        elif not (args.met_kandidaten and row["match_status"] == "kandidaat"):
            skip("niet beoordeeld" if row["match_status"] != "geen" else "geen kandidaat")
            continue
        uris = [u.strip() for u in row["mass_uri"].split("|") if u.strip()]
        if len(uris) != 1:
            problems.append((row["memorix_naam"], f"{len(uris)} MaSS-URI's in de rij; er moet er precies één staan"))
            continue
        mass_id = uris[0].rsplit("/", 1)[1]
        if known and mass_id not in known:
            problems.append((row["memorix_naam"], f"id/{mass_id} staat niet meer in de MaSS-lijst"))
            continue
        site, uuid = MASS[mass_id], row["memorix_uuid"].strip()

        mass_names = {norm(row.get("mass_naam", ""))}
        if mass_id in known:
            mass_names.add(norm(re.sub(r"\s*\([^()]*\)\s*$", "", known[mass_id]["name"])))
        if norm(row["memorix_naam"]) not in mass_names:
            g.add((site, SDO.alternateName, Literal(row["memorix_naam"].strip())))

        for key, value, node in (("memorix-uuid", uuid, MASS[f"{mass_id}/memorix/{uuid}"]),
                                 ("memorix-priref", row.get("memorix_priref", "").strip(),
                                  MASS[f"{mass_id}/memorix/{uuid}/priref"])):
            if not value:
                continue
            g.add((site, SDO.identifier, node))
            g.add((node, RDF.type, SDO.PropertyValue))
            g.add((node, SDO.propertyID, Literal(key)))
            for lang, text in NAMES[key].items():
                g.add((node, SDO.name, Literal(text, lang=lang)))
            g.add((node, SDO.value, Literal(value)))

        cho = row.get("cho_vondstlocatie_uri", "").strip()
        if cho:
            g.add((site, RDFS.seeAlso, URIRef(cho)))
        used += 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ds.serialize(destination=str(out), format="trig", encoding="utf-8")
    sites = {s for s in g.subjects(SDO.identifier, None)}
    print(f"{used} Memorix-records gekoppeld aan {len(sites)} MaSS-vindplaatsen, {len(g)} triples")
    print(f"geschreven: {out}")
    for reason, n in sorted(skipped.items()):
        print(f"  overgeslagen, {reason}: {n}")
    for name, msg in problems:
        print(f"  PROBLEEM {name}: {msg}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
