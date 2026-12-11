# mass-linked-data

[MaSS](https://mass.cultureelerfgoed.nl/) (Maritime Stepping Stones) als linked data. Deze
repository haalt de gegevens op via de [publieke API](https://mass.cultureelerfgoed.nl/api/),
zet ze om naar RDF, controleert het resultaat en publiceert het in de dataset
[rce/mass](https://linkeddata.cultureelerfgoed.nl/rce/mass) op de Linked Data Voorziening van
de Rijksdienst voor het Cultureel Erfgoed.

| Script | Doet |
|---|---|
| `fetch_mass.py` | Haalt de wijzigingen op en bewaart de ruwe JSON in `data/`. |
| `convert_mass.py` | Zet `data/` om naar `out/mass.trig` volgens [model/MODEL.md](model/MODEL.md). |
| `validate_mass.py` | Controleert de uitvoer tegen [model/shapes.ttl](model/shapes.ttl). |
| `upload_ldv.mjs` | Zet de uitvoer in de dataset `rce/mass`. |
| `fetch_batavia.py` | Haalt de foto's en tekeningen van Museum Batavialand op bij Collectie Nederland en bewaart ze in `data/batavia/`. |
| `convert_batavia.py` | Koppelt die foto's en tekeningen aan MaSS-vindplaatsen en zet ze om naar `out/batavia.trig`. |
| `convert_beeldbank.py` | Zet de koppeltabel Memorix → MaSS om naar de koppelgraph met de beeldbank. Draait niet in de workflow. |

Het ophalen heeft alleen Python nodig (3.9 of nieuwer). Omzetten en controleren vragen
`rdflib` en `pyshacl` (`pip install -r requirements.txt`); uploaden vraagt Node.js
(`npm install`).

## Ophalen

De API geeft `modified_on` alleen per record, niet in de lijst, en staat 720 aanroepen per
uur toe. Alles per record ophalen kost ruim 2.700 aanroepen per taal. Daarom:

1. **Lijst vergelijken.** Elke run haalt de volledige lijst op (één aanroep per taal) en
   vergelijkt die met de vorige. Dat geeft nieuwe, verdwenen en in de lijstvelden gewijzigde
   records.
2. **Die records ophalen.** Verdwenen records worden eerst nagevraagd; geeft de API
   "No record found", dan gaat het bestand naar `data/removed/`.
3. **De rest nalopen.** Met het resterende budget worden de records opgehaald die het langst
   niet zijn gecontroleerd. Wijzigingen die alleen in de tekst zitten, komen zo binnen
   ongeveer zes dagen mee (bij 500 aanroepen per dag).

De Engelse versie van een record wordt alleen opnieuw opgehaald als de Nederlandse is
gewijzigd. Aanname: `modified_on` verandert ook als alleen de Engelse tekst is aangepast.

```
python fetch_mass.py                  # maximaal 500 aanroepen, 6 seconden ertussen
python fetch_mass.py --max-calls 0    # alles in één keer nalopen
python fetch_mass.py --ids 4039,233   # deze records eerst
```

Beveiligingen: krimpt de lijst tot onder 90% van de vorige keer, dan stopt het script zonder
iets te wijzigen (`--force` slaat dat over). Bij HTTP 403 of 429 stopt het en bewaart het de
stand. Een afgebroken run gaat de volgende keer verder waar hij was.

## Wat er in `data/` staat

| Pad | Inhoud |
|---|---|
| `list_nl.json`, `list_en.json` | De volledige lijst per taal. `subtype` en `discovery` staan alleen hier, niet in het record. |
| `records/nl/{id}.json`, `records/en/{id}.json` | Het volledige record per taal, zoals de API het geeft. |
| `removed/` | Records die uit MaSS zijn verdwenen. |
| `references.json` | Alle literatuur- en bronverwijzingen. |
| `state.json` | Per record: wanneer gecontroleerd, `modified_on`, en wat nog opgehaald moet worden. |
| `changelog.jsonl` | Eén regel per run waarin iets is veranderd. |
| `batavia/fotos.jsonl`, `batavia/tekeningen.jsonl` | De foto's en tekeningen van Museum Batavialand, één regel per record. |
| `batavia/rce_beeldbank.jsonl` | Inventarisnummer en URI van de maritieme foto's in de beeldbank van de RCE. |

### Startvulling

Op 8 december 2026 is `data/records/nl/` gevuld met 2.486 records uit de cache van
[Het-Zinkende-Schip/MaSS-RDF](https://github.com/Het-Zinkende-Schip/MaSS-RDF) (stand oktober
2025), naast 90 vers opgehaalde records. In `state.json` staan de overgenomen records met
controledatum 2025-10-17, zodat het script ze als eerste ververst. Bij 169 daarvan zijn de
lijstvelden sindsdien gewijzigd; die gaan voor. De Engelse versies ontbreken nog.

De startvulling bespaart geen aanroepen: elk record wordt nog één keer nagelopen en krijgt
dan zijn Engelse versie. Dat zijn ongeveer 5.300 aanroepen: twee handmatige runs met
`max_calls` op 3400, of ongeveer elf dagelijkse runs.

## Foto's en tekeningen van Museum Batavialand

Museum Batavialand beheert de maritieme archeologische rijkscollectie en levert de foto's en
tekeningen daarvan aan [Collectie Nederland](https://www.collectienederland.nl/). Elk record
noemt het wrak in `dcterms:isPartOf`, bijvoorbeeld:

> Naam schip: -, Type schip: kogge A57NOP / NA57 tweede helft 13de eeuw Rutten Flevoland

`A57NOP` is de kavelcode zoals de beeldbank van de RCE die gebruikt, `NA57` de naam in MaSS.

```
python fetch_batavia.py                         # OAI-PMH van Collectie Nederland -> data/batavia/
python convert_batavia.py                       # data/batavia/ -> out/batavia.trig
python convert_batavia.py --tabel-bijwerken     # nieuwe wrakaanduidingen in de tabel zetten
```

`fetch_batavia.py` haalt elke keer alles op (de bron meldt geen verwijderde records) en
overschrijft een set alleen als die volledig is binnengekomen. `convert_batavia.py` zoekt per
wrakaanduiding de vindplaats in MaSS. De uitkomst staat in
[model/batavia_wrakken.csv](model/batavia_wrakken.csv) en is daar te corrigeren:

| Zekerheid | Betekenis | In de RDF |
|---|---|---|
| `hoog` | De MaSS-code staat in de aanduiding, of naam en koppeltabel van de beeldbank geven dezelfde vindplaats. | ja |
| `middel` | Alleen een naam in de aanduiding is gelijk aan een naam in MaSS. | alleen met `--ook middel` |
| `laag` | Alleen via de koppeltabel van de beeldbank. | alleen met `--ook laag` |
| `strijdig` | De manieren geven verschillende vindplaatsen. | nee |

De kolom `beoordeling` gaat voor: `ja` of `akkoord` telt altijd mee, `nee` nooit. Een
aanduiding die nog niet in de tabel staat, wordt bij het omzetten gemeld.

## Omzetten, controleren en publiceren

```
python convert_mass.py                          # data/ -> out/mass.trig
python convert_batavia.py                       # data/batavia/ -> out/batavia.trig
python validate_mass.py                         # controleert beide bestanden samen
node upload_ldv.mjs out/mass.trig out/batavia.trig --dry-run     # laat zien wat er zou gebeuren
node upload_ldv.mjs out/mass.trig out/batavia.trig               # token in TRIPLYDB_TOKEN
```

Het uploadscript vervangt in de dataset alleen de graphs die in de bestanden staan
(`…/rce/mass/graphs/sites`, `…/typen` en `…/batavialand`). Andere graphs blijven staan, tenzij
ze met `--remove-graph` worden genoemd. Het weigert zolang niet alle records in alle talen
zijn opgehaald.

## De workflow

`.github/workflows/mass-ophalen.yml` draait dagelijks en is ook met de hand te starten.
**De workflow commit en pusht zelf de map `data/`.** Daarna zet hij om en controleert hij;
voldoet de RDF niet aan de regels, dan mislukt de run. Het resultaat is 30 dagen te
downloaden als artifact `mass-rdf`.

`.github/workflows/batavia-ophalen.yml` haalt elke zondag de foto's en tekeningen van
Batavialand op en legt `data/batavia/` vast. Omzetten en uploaden daarvan gebeurt in de
dagelijkse workflow. De twee workflows draaien nooit tegelijk.

Wordt de repository gewijzigd terwijl een run loopt, dan haalt de workflow die wijzigingen
eerst op voordat hij de data vastlegt. De rest van de run werkt dan met de nieuwe scripts.
Alleen als iemand tegelijk dezelfde bestanden in `data/` heeft gewijzigd, mislukt de run.

Uploaden gebeurt alleen als beide zijn ingesteld (Settings → Secrets and variables → Actions):

| Soort | Naam | Waarde |
|---|---|---|
| Secret | `TRIPLYDB_TOKEN` | Een API-token van de voorziening met schrijfrechten op `rce/mass`. |
| Variable | `LDV_UPLOAD` | `true` |

### Overgang naar het nieuwe model

De dataset bevat nu nog twee graphs van het oude model. Bij de overgang:

1. Wacht tot de startvulling compleet is.
2. Beoordeel [model/typen_mapping.csv](model/typen_mapping.csv) (kolom `akkoord`).
3. Zet `TRIPLYDB_TOKEN` en `LDV_UPLOAD`.
4. Start de workflow één keer met de hand met `verwijder_oude_graphs` aangevinkt. Dat
   verwijdert `…/joop-van-der-heiden/mass/graphs/default` en
   `https://mass.cultureelerfgoed.nl/graph/3061`. Dit is niet terug te draaien, en `id/{id}`
   verandert daarmee van voertuig naar vindplaats.

## De map `beeldbank/`

Werkmateriaal van de koppeling met de beeldbank van de RCE: de koppeltabel, de
concept-koppelgraph en bronmateriaal. De map staat in `.gitignore` en hoort niet in de
repository, omdat er persoonsgegevens in staan.

## Herkomst en licentie

De eerste omzetting van MaSS naar RDF is gemaakt door Bob Coret
([Het-Zinkende-Schip/MaSS-RDF](https://github.com/Het-Zinkende-Schip/MaSS-RDF)). Deze
repository is een nieuwe opzet met een ander model en een bijwerkmechanisme; de startvulling
komt uit de cache van die repository.

De code valt onder de [EUPL-1.2](LICENSE). De gegevens zijn van MaSS en vallen onder
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
