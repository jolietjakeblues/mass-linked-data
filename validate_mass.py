#!/usr/bin/env python3
"""Controleert de uitvoer van convert_mass.py (en convert_batavia.py, convert_beeldbank.py) tegen model/shapes.ttl.

Zonder --data worden out/mass.trig en, als het bestaat, out/batavia.trig samen gecontroleerd.

Nodig: rdflib en pyshacl (pip install rdflib pyshacl).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pyshacl import validate
from rdflib import Dataset, Graph
from rdflib.namespace import SH


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    standaard = [str(here / "out" / "mass.trig")]
    if (here / "out" / "batavia.trig").exists():
        standaard.append(str(here / "out" / "batavia.trig"))
    p.add_argument("--data", nargs="+", default=standaard,
                   help="een of meer TriG-bestanden; ze worden samen gecontroleerd")
    p.add_argument("--shapes", default=str(here / "model" / "shapes.ttl"))
    p.add_argument("--max", type=int, default=25, help="aantal meldingen dat wordt getoond")
    args = p.parse_args(argv)

    ds = Dataset()
    for path in args.data:
        ds.parse(path, format="trig")
    union = Graph()  # de regels gelden voor beide graphs samen
    for s, pr, o, _ in ds.quads():
        union.add((s, pr, o))
    shapes = Graph().parse(args.shapes, format="turtle")

    conforms, report, _ = validate(union, shacl_graph=shapes, inference="none")
    results = list(report.subjects(SH.resultSeverity, None))
    print(f"{len(union)} triples uit {len(args.data)} bestand(en) gecontroleerd: "
          f"{'voldoet' if conforms else 'voldoet NIET'}")
    if not conforms:
        print(f"{len(results)} meldingen")
        for r in results[: args.max]:
            print(f"  {report.value(r, SH.focusNode)} | {report.value(r, SH.resultPath)} | "
                  f"{report.value(r, SH.resultMessage)}")
    return 0 if conforms else 1


if __name__ == "__main__":
    sys.exit(main())
