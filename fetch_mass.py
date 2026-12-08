#!/usr/bin/env python3
"""Haalt de MaSS-gegevens stapsgewijs op via de publieke API (v1).

De API (https://mass.cultureelerfgoed.nl/api/) geeft `modified_on` alleen per
record en niet in de lijst. Een echte delta bestaat dus niet. Dit script
benadert die zo:

1. De volledige lijst ophalen per taal (1 aanroep per taal). Vergelijken met
   de vorige stand geeft nieuwe, verdwenen en in de lijstvelden gewijzigde
   records.
2. Die records per stuk ophalen.
3. Met het resterende budget de records nalopen die het langst niet zijn
   gecontroleerd. Zo komen wijzigingen die alleen in de tekst zitten ook mee.

De ruwe JSON wordt bewaard zoals de API die geeft. Omzetten naar RDF is een
aparte stap en zit hier bewust niet in.

Alleen de standaardbibliotheek is nodig (Python 3.9+).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://mass.cultureelerfgoed.nl/api/v1"
USER_AGENT = "mass-linked-data/1.0"


class BudgetOp(Exception):
    """Het maximum aantal aanroepen voor deze run is bereikt."""


class Geblokkeerd(Exception):
    """De API weigert verzoeken (HTTP 403 of 429)."""


class Client:
    """Doet de aanroepen, met een vaste tussenpoos en een maximum per run."""

    def __init__(self, max_calls: int, delay: float, base: str = API):
        self.max_calls = max_calls  # 0 = geen maximum
        self.delay = delay
        self.base = base
        self.calls = 0
        self._last = 0.0

    def get(self, path: str):
        last_error = None
        for wait in (0, 15, 60):
            if self.max_calls and self.calls >= self.max_calls:
                raise BudgetOp()
            if wait:
                time.sleep(wait)
            pause = self.delay - (time.monotonic() - self._last)
            if pause > 0:
                time.sleep(pause)
            self._last = time.monotonic()
            self.calls += 1
            try:
                return self._fetch(f"{self.base}/{path}")
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):
                    raise Geblokkeerd(f"HTTP {e.code} op {path}") from e
                last_error = e
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
                last_error = e
        raise RuntimeError(f"Ophalen mislukt na 3 pogingen: {path}: {last_error}")

    @staticmethod
    def _fetch(url: str):
        req = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=90) as resp:
            return json.loads(resp.read().decode("utf-8"))


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, obj) -> bool:
    """Schrijft alleen als de inhoud anders is. Geeft terug of er geschreven is."""
    text = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def is_missing(res) -> bool:
    """De API geeft bij een onbekend of verwijderd record HTTP 200 met een fout."""
    return isinstance(res, dict) and "error" in res and "id" not in res


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def id_key(i: str):
    return (0, int(i)) if i.isdigit() else (1, i)


def run(args, client: Client) -> int:
    data = Path(args.data_dir)
    langs = [l.strip() for l in args.languages.split(",") if l.strip()]
    primary, others = langs[0], langs[1:]
    state_path = data / "state.json"
    state = load_json(state_path, {"records": {}})
    recs: dict = state["records"]
    rep = {"nieuw": [], "gewijzigd": [], "verwijderd": [], "niet_in_lijst": [],
           "fout": [], "nagelopen": 0}
    exit_code = 0
    budget_op = False
    started = now_utc()
    lists: dict = {}

    def rec_file(lang: str, i: str) -> Path:
        return data / "records" / lang / f"{i}.json"

    try:
        # 1. Lijsten ophalen en controleren
        for lang in langs:
            raw = client.get(f"list/{lang}")
            if not isinstance(raw, list) or not all(isinstance(r, dict) and "id" in r for r in raw):
                raise RuntimeError(f"Onverwacht antwoord op list/{lang}")
            lists[lang] = {str(r["id"]): r for r in raw}
        prev = load_json(data / f"list_{primary}.json", [])
        if prev and len(lists[primary]) < args.min_ratio * len(prev) and not args.force:
            print(f"AFGEBROKEN: de lijst heeft {len(lists[primary])} records, vorige keer "
                  f"{len(prev)}. Dat is minder dan {args.min_ratio:.0%}; er is niets gewijzigd. "
                  f"Gebruik --force als dit klopt.")
            return 2
        for lang in langs:
            save_json(data / f"list_{lang}.json",
                      [lists[lang][i] for i in sorted(lists[lang], key=id_key)])

        if not args.no_references:
            refs = client.get("references")
            if isinstance(refs, list):
                refs.sort(key=lambda r: json.dumps(r, ensure_ascii=False, sort_keys=True))
                save_json(data / "references.json", refs)

        current = set(lists[primary])
        hashes = {
            i: hashlib.sha1(json.dumps([lists[l].get(i) for l in langs], ensure_ascii=False,
                                       sort_keys=True).encode("utf-8")).hexdigest()
            for i in current
        }

        # 2. Records die uit de lijst zijn verdwenen
        for i in sorted(set(recs) - current, key=id_key):
            res = client.get(f"get/{primary}/{i}")
            if is_missing(res):
                for lang in langs:
                    src = rec_file(lang, i)
                    if src.exists():
                        dst = data / "removed" / lang / src.name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(src, dst)
                del recs[i]
                rep["verwijderd"].append(i)
            else:
                save_json(rec_file(primary, i), res)
                recs[i].update({"unlisted": True, "checked": now_utc(),
                                "modified_on": res.get("modified_on")})
                rep["niet_in_lijst"].append(i)

        # 3. Volgorde: nieuw, lijst gewijzigd, onvolledig, daarna langst niet gecontroleerd
        first = {x.strip() for x in args.ids.split(",") if x.strip()}

        def prio(i: str):
            if i in first:
                return (-1, "")
            r = recs.get(i)
            if r is None or not rec_file(primary, i).exists():
                return (0, "")
            if r.get("list_hash") != hashes[i]:
                return (1, "")
            if r.get("pending") or any(not rec_file(l, i).exists() for l in others):
                return (2, "")
            return (3, r.get("checked", ""))

        queue = sorted(current, key=lambda i: (prio(i), id_key(i)))

        # 4. Records ophalen tot het budget op is
        for i in queue:
            old = recs.get(i)
            had_file = rec_file(primary, i).exists()
            reason = None
            if old is None or not had_file:
                reason = "nieuw"
            elif old.get("list_hash") != hashes[i]:
                reason = "lijst"

            res = client.get(f"get/{primary}/{i}")
            if is_missing(res):
                rep["fout"].append(i)  # staat in de lijst, maar is niet op te halen
                continue
            content_changed = save_json(rec_file(primary, i), res)
            if reason is None and content_changed:
                reason = "inhoud"

            if reason:
                pending = list(others)
            else:
                pending = [l for l in others
                           if l in (old or {}).get("pending", []) or not rec_file(l, i).exists()]
            # Eerst de stand vastleggen: bij een afgebroken run blijft 'pending' staan
            recs[i] = {"list_hash": hashes[i], "modified_on": res.get("modified_on"),
                       "checked": now_utc()}
            if pending:
                recs[i]["pending"] = list(pending)
            rep["nagelopen"] += 1
            if reason == "nieuw":
                rep["nieuw"].append(i)
            elif reason:
                rep["gewijzigd"].append({"id": i, "reden": reason})

            for lang in list(pending):
                res_l = client.get(f"get/{lang}/{i}")
                if not is_missing(res_l):
                    save_json(rec_file(lang, i), res_l)
                recs[i]["pending"].remove(lang)
            recs[i].pop("pending", None)

    except BudgetOp:
        budget_op = True
    except Geblokkeerd as e:
        print(f"GESTOPT: de API weigert verzoeken ({e}). De stand tot nu toe is bewaard.")
        exit_code = 3
    finally:
        if recs or state_path.exists():
            save_json(state_path, state)
        changed = rep["nieuw"] or rep["gewijzigd"] or rep["verwijderd"] or rep["niet_in_lijst"]
        if changed:
            line = {"run": started, "nieuw": rep["nieuw"], "gewijzigd": rep["gewijzigd"],
                    "verwijderd": rep["verwijderd"], "niet_in_lijst": rep["niet_in_lijst"]}
            log = data / "changelog.jsonl"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")

    todo = sum(1 for r in recs.values() if r.get("pending"))
    oldest = min((r.get("checked", "") for r in recs.values()), default="")
    summary = [
        f"MaSS ophalen, gestart {started}",
        f"- aanroepen: {client.calls}" + (f" van maximaal {client.max_calls}" if client.max_calls else ""),
        f"- records in de lijst: {len(lists[primary]) if primary in lists else 'onbekend'}",
        f"- records lokaal: {len(recs)}",
        f"- nagelopen in deze run: {rep['nagelopen']}",
        f"- nieuw: {len(rep['nieuw'])}",
        f"- gewijzigd: {len(rep['gewijzigd'])}",
        f"- verwijderd uit MaSS: {len(rep['verwijderd'])}" + (f" ({', '.join(rep['verwijderd'])})" if rep["verwijderd"] else ""),
        f"- niet meer in de lijst, wel op te halen: {len(rep['niet_in_lijst'])}",
        f"- in de lijst, niet op te halen: {len(rep['fout'])}" + (f" ({', '.join(rep['fout'])})" if rep["fout"] else ""),
        f"- nog aan te vullen in een andere taal: {todo}",
        f"- oudste controle: {oldest or 'n.v.t.'}",
        f"- budget op vóór het einde van de rij: {'ja' if budget_op else 'nee'}",
    ]
    text = "\n".join(summary)
    print(text)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return exit_code


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", default=str(Path(__file__).resolve().parent / "data"),
                   help="map voor de opgehaalde gegevens (standaard: data naast dit script)")
    p.add_argument("--languages", default="nl,en",
                   help="talen, de eerste is leidend (standaard: nl,en)")
    p.add_argument("--max-calls", type=int, default=500,
                   help="maximum aantal API-aanroepen per run; 0 = geen maximum (standaard: 500)")
    p.add_argument("--delay", type=float, default=6.0,
                   help="seconden tussen twee aanroepen; 6 blijft onder de limiet van 720 per uur")
    p.add_argument("--min-ratio", type=float, default=0.9,
                   help="breek af als de lijst kleiner is dan dit deel van de vorige (standaard: 0.9)")
    p.add_argument("--ids", default="",
                   help="id's die als eerste worden opgehaald, gescheiden door komma's")
    p.add_argument("--force", action="store_true", help="sla de controle op een gekrompen lijst over")
    p.add_argument("--no-references", action="store_true", help="haal de referenties niet op")
    args = p.parse_args(argv)
    return run(args, Client(args.max_calls, args.delay))


if __name__ == "__main__":
    sys.exit(main())
