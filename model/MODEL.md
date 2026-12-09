# Doelmodel MaSS als linked data

Status: voorstel, getoetst op 2.576 van de 2.739 records (113.403 triples, voldoet aan de
regels). Daarvan zijn 90 records vers opgehaald; de rest komt uit de cache van oktober 2025
en heeft nog geen Engelse versie. Besloten op 8 december 2026:
`id/{id}` is de vindplaats (zie Besluiten). De regels staan in [shapes.ttl](shapes.ttl), een
uitgewerkt voorbeeld in [voorbeelden.trig](voorbeelden.trig), de koppeling van typen aan de
Cultuurhistorische Thesaurus in [typen_mapping.csv](typen_mapping.csv).

## Uitgangspunten

1. **Alleen wat de API gestructureerd levert.** Niets wordt uit de lopende tekst afgeleid.
   Verrijking (gebeurtenissen, personen, compagnieën) kan later in een eigen graph.
2. **Alleen bestaande schema.org-eigenschappen, binnen hun domein.** Daarnaast GeoSPARQL voor
   de geometrie en SKOS voor de typen.
3. **Vindplaats en vaartuig zijn twee dingen.** Het schip voer van 1633 tot 1648 en kwam uit
   Nederland; de vindplaats ligt bij Bahia en is in 1981 ontdekt.
4. **Alles is opnieuw op te bouwen uit de ruwe JSON.** De RDF wordt nooit met de hand bewerkt.

## De knopen

```
                      schema:mainEntityOfPage
  Vindplaats  ─────────────────────────────────►  Pagina (schema:WebPage)
  (schema:Place)                                   auteur, datums, licentie
   │  │  │
   │  │  └─ schema:containedInPlace ─►  Plaatsaanduiding ("Bahia, Brazilië")
   │  └──── schema:geo / geo:hasGeometry ─►  coördinaten
   │
   └─ schema:subjectOf ─►  Ondergang (schema:Event)  ── schema:about ─►  Vaartuig (schema:Vehicle)
                           Ontdekking (schema:Event)                      type, land, bouwjaar
```

| Knoop | URI | Klasse | Wanneer |
|---|---|---|---|
| Vindplaats | `…/id/{id}` | `schema:Place` | altijd |
| Pagina | `https://mass.cultureelerfgoed.nl/{code}` | `schema:WebPage` | altijd |
| Vaartuig | `…/id/{id}/ship` of `…/aircraft` | `schema:Vehicle` | type `wreck` of `plane` |
| Ondergang | `…/id/{id}/event/loss` | `schema:Event` | type `wreck` of `plane` |
| Ontdekking | `…/id/{id}/event/discovery` | `schema:Event` | als `discovery` gevuld is |
| Plaatsaanduiding | `…/id/{id}/location` | `schema:Place` | als `location` gevuld is |
| Coördinaten | `…/id/{id}/geo` en `…/geometry` | `schema:GeoCoordinates`, `geo:Geometry` | als `lat` en `lon` gevuld zijn |
| Scheepsgegeven | `…/id/{id}/property/{n}` | `schema:PropertyValue` | per rij in de gegevenstabel |
| Type | `…/id/type/{type}`, `…/id/subtype/{slug}` | `skos:Concept` | per voorkomend type |
| Land | `…/id/country/{code}` | `schema:Country` | per voorkomend land |
| Auteur | `…/id/person/{slug}` | `schema:Person` | per voorkomende auteur |

`…` staat voor `https://mass.cultureelerfgoed.nl`.

## Van API-veld naar RDF

| API-veld | Knoop | Eigenschap | Toelichting |
|---|---|---|---|
| `id` | Vindplaats | `schema:identifier` | |
| `name` (uit `get`) | Vindplaats, Vaartuig | `schema:name` | De naam met jaartal uit de lijst vervalt. |
| `type` | Vindplaats | `schema:additionalType` | Een van vijf hoofdtypen. |
| `subtype` (alleen lijst) | Vaartuig, anders Vindplaats | `schema:additionalType` | Nederlands en Engels label op het concept. |
| `code` | Vindplaats | `schema:mainEntityOfPage` | |
| `location` | Plaatsaanduiding | `schema:name` @nl en @en | |
| `lat`, `lon` | Coördinaten | `schema:latitude`, `schema:longitude`, `geo:asWKT` | Beide vormen: schema.org voor afnemers, WKT voor kaarten in de LDV. |
| `body` | Vindplaats | `schema:description` @nl en @en | Platte tekst van Historie, Beschrijving en Status. Een sectie die terugvalt op de andere taal telt niet mee. |
| `body`, afbeeldingen | Vindplaats | `schema:image` | Alleen de URL. |
| `body`, gegevenstabel | Scheepsgegeven | `schema:name`, `schema:value` | Kapitein, opvarenden, lengte, breedte, tonnage. |
| `country`, `countrycode` | Vaartuig | `schema:countryOfOrigin` | Land van herkomst, niet de ligging. |
| `firstdate`, `firstyear`, `firstyearend` | Vaartuig | `schema:productionDate` | Datum, jaar, of bij een bereik `1737/1738`. |
| `lastdate`, `lastyear` | Ondergang | `schema:startDate` | |
| `lastyearend` | Ondergang | `schema:endDate` | Samen met `startDate` de grenzen van de datering, geen duur. |
| `discovery` (alleen lijst) | Ontdekking | `schema:startDate` | |
| `author` | Pagina | `schema:author` | |
| `created_on`, `modified_on` | Pagina | `schema:dateCreated`, `schema:dateModified` | Zonder tijdzone, zoals de API ze geeft. |
| `license.href` | Pagina | `schema:license` | Direct de URL, geen kopie per record. |
| `feet`, `deleted_on` | – | – | Weergave-instelling en altijd leeg. |

Bij de typen `site`, `structure` en `other` staan `firstyear` en `lastyear` als
`schema:additionalProperty` op de vindplaats. De API legt alleen uit wat ze bij een schip
betekenen (bouw en ondergang); bij een slagveld of ankerplaats is dat niet gedocumenteerd.

## Graphs

| Graph | Inhoud |
|---|---|
| `https://linkeddata.cultureelerfgoed.nl/rce/mass/graphs/sites` | Vindplaatsen en alles wat eraan hangt |
| `…/rce/mass/graphs/typen` | Typenlijst met koppeling naar de thesaurus |
| `…/rce/mass/graphs/batavialand` | Foto's en tekeningen van Museum Batavialand bij een vindplaats, en de kavelcodes als alternatieve naam |
| `…/rce/mass/graphs/beeldbank` | Koppeling met de beeldbank, uit de koppeltabel (wordt nog niet gepubliceerd) |

De namen volgen de conventie van de Linked Data Voorziening, waar de dataset `rce/mass` heet.

## Koppeling met de beeldbank

De uitspraken komen uit Memorix Maior en niet uit MaSS; daarom staan ze in een eigen graph.
`convert_beeldbank.py` maakt die uit de koppeltabel en neemt alleen rijen mee met `akkoord`
in de kolom `beoordeling`.

| Uit de koppeltabel | Op de vindplaats | Toelichting |
|---|---|---|
| `memorix_naam` | `schema:alternateName` | Alleen als die afwijkt van de MaSS-naam (`F86NOP` naast `NF86`). |
| `memorix_uuid` | `schema:identifier` → `…/id/{id}/memorix/{uuid}` | `schema:PropertyValue` met `propertyID` `memorix-uuid`. |
| `memorix_priref` | `schema:identifier` → `…/memorix/{uuid}/priref` | `propertyID` `memorix-priref`. |
| `cho_vondstlocatie_uri` | `rdfs:seeAlso` | Geen `sameAs`: niet bevestigd dat wraklocatie en vondstlocatie hetzelfde zijn. |

Eén vindplaats kan meerdere Memorix-records hebben (dubbelen in Memorix). De koppeling van
een foto aan een wrak staat niet in de openbare gegevens van de beeldbank; die komt uit de
gegevens van Museum Batavialand (zie hieronder).

## Beeldmateriaal van Museum Batavialand

Museum Batavialand beheert de maritieme archeologische rijkscollectie en levert de foto's en
tekeningen aan Collectie Nederland. Elk record noemt het wrak in `dcterms:isPartOf`, als
tekst: `kogge A57NOP / NA57 tweede helft 13de eeuw Rutten Flevoland`. `convert_batavia.py`
zoekt daar de MaSS-vindplaats bij; de uitkomst per aanduiding staat in
[batavia_wrakken.csv](batavia_wrakken.csv) en is daar te corrigeren. Alleen koppelingen met
zekerheid `hoog` (of met `ja` in de kolom `beoordeling`) komen in de graph.

De uitspraken komen niet uit MaSS en staan daarom in een eigen graph, `…/graphs/batavialand`.

| Knoop | URI | Eigenschappen |
|---|---|---|
| Foto (`schema:Photograph`) of tekening (`schema:VisualArtwork`) | de URI van het object op Collectie Nederland (`http://data.collectienederland.nl/resource/document/…`) | `schema:about` → vindplaats, `schema:name` (de beschrijving), `schema:identifier` (inventarisnummer), `schema:url` (pagina op Collectie Nederland), `schema:image`, `schema:license` (Creative Commons) of `schema:usageInfo` (andere rechtenverklaring), `schema:dateCreated` als de bron een nette datum geeft |
| Vindplaats | `…/id/{id}` | `schema:alternateName` met de kavelcode (`A57NOP`), zodat het wrak ook onder die naam te vinden is |
| Foto in de beeldbank van de RCE | de URI uit de dataset `rce/afbeeldingen` | `schema:about` → vindplaats, als het inventarisnummer gelijk is aan dat van een gekoppelde foto van Batavialand |

Stand 9 december 2026: 17.712 van de 27.368 foto's en 5.428 van de 7.801 tekeningen wijzen
naar een van 225 vindplaatsen; 211 vindplaatsen hebben een kavelcode als alternatieve naam;
1.742 foto's in de beeldbank van de RCE zijn op inventarisnummer herkend.

Kanttekeningen:

- De URI van het object op Collectie Nederland is zelf niet opvraagbaar (404). De pagina in
  `schema:url` en het beeld in `schema:image` zijn dat wel.
- De namen van fotografen en tekenaars worden niet overgenomen.
- De foto of tekening wordt hier niet opnieuw beschreven: alleen wat nodig is om hem te tonen
  en terug te vinden. De volledige beschrijving staat op Collectie Nederland.
- De tekeningen hebben de rechtenverklaring "In Copyright"; de foto's CC BY-SA 3.0.

## Typen

MaSS heeft vijf hoofdtypen en 131 subtypen als vrije tekst. Elk krijgt een eigen concept met
een Nederlands en Engels label, zodat `schema:additionalType` altijd een URI is. De koppeling
naar de Cultuurhistorische Thesaurus staat los daarvan in `typen_mapping.csv` en kan groeien.

Het omzetscript neemt een koppeling pas mee als de kolom `akkoord` op `ja` staat. De kolom
`voorstel` is automatisch gevuld bij precies één exact label in de thesaurus.

| | Aantal subtypen | Records |
|---|---|---|
| Voorstel `exactMatch` | 70 | 1.677 |
| Treffer met een andere betekenis (Jacht, Structuur, Onbekend, Kruiser, Karveel) | 5 | 229 |
| Geen exact label in de thesaurus | 56 | 721 |

Van de hoofdtypen hebben `wreck` (scheepswrakken) en `site` (sites) een voorstel. Voor
vliegtuigwrakken heeft de thesaurus geen term.

## Wat er niet in zit

- **Referenties** (4.971 in de API). Ze hebben geen gedocumenteerde identificatie en de
  auteurs zijn ongestructureerde tekst.
- **Aliassen.** Die geeft de API alleen via de zoekfunctie, niet per record.
- **Gebeurtenissen en personen uit de tekst**, zoals in de proefgraph voor 3061.
- **Bijschriften en makers van afbeeldingen.**
- **De vondsten van Museum Batavialand** (ruim 41.000 op Collectie Nederland). Ze noemen het
  wrak op dezelfde manier als de foto's, maar een vondst gaat niet "over" een vindplaats: hij
  komt ervandaan. schema.org heeft daar geen passende eigenschap voor; zie de open punten.
  `fetch_batavia.py --sets vondsten` haalt ze al wel op.
- **Wrakken die niet in MaSS staan.** Ruim 230 wrakaanduidingen van Batavialand (ongeveer
  5.300 verwijzingen van foto's en tekeningen) hebben geen vindplaats in MaSS, zoals W13ZFL,
  Oostvoornse Meer en Arnhem 3 Meinerswijk. Hun beeldmateriaal zit dus niet in de graph.
- **Het veld `stories`.** Het staat niet in de API-documentatie en komt bij 12 records voor:
  een stukje HTML met links naar verhalen van Wij en Water.

## Besluiten

- **`id/{id}` is de vindplaats** (8 december 2026). In de huidige graph is het een `Vehicle`.
  De URI blijft gelijk, maar wie nu op `Vehicle` zoekt, vindt na de overgang het schip op
  `id/{id}/ship`. De koppeling met de beeldbank wijst naar `id/{id}` en blijft geldig: een
  foto van een opgraving gaat over de vindplaats.

- **Foto's en tekeningen van Batavialand in een eigen graph** (9 december 2026), gekoppeld
  via de wrakaanduiding op Collectie Nederland. De kavelcode komt als alternatieve naam op de
  vindplaats. De identificaties uit Memorix (uuid, priref) worden niet gepubliceerd zolang
  onzeker is of die registratie bij de vernieuwing van de beeldbank blijft bestaan.

## Open punten

Voor jou, over het beeldmateriaal van Batavialand:

- **[batavia_wrakken.csv](batavia_wrakken.csv) beoordelen.** Vooral de rijen met zekerheid
  `middel` (54, ongeveer 1.600 verwijzingen): de Zwammerdam-schepen en De Meern 1 kloppen,
  maar "Texelstroom IV" koppelt daar aan een vindplaats die "Noord Holland" heet. Zet `ja`
  of `nee` in de kolom `beoordeling`.
- **De vondsten.** Voorstel: de vondst als `schema:Thing` met `dcterms:spatial` naar de
  vindplaats, of wachten tot MaSS of Batavialand zelf de relatie als gegeven aanbiedt.
- **Wrakken die niet in MaSS staan**: laten invoeren in MaSS (de wens van Batavialand), of
  een eigen graph met wrakken buiten MaSS.

Voor jou, over MaSS zelf:

1. **De datering van de ondergang** staat als `startDate` en `endDate`. Dat is gangbaar, maar
   leest ook als duur. Het alternatief is één tekstwaarde `1500/1600`.
2. **De typenmapping** moet worden beoordeeld; de 56 zonder treffer vragen zoekwerk of nieuwe
   thesaurustermen.

Voor de beheerder van MaSS:

3. **`https://mass.cultureelerfgoed.nl/id/4039` geeft "Page not found".** Een doorverwijzing
   van `/id/{id}` naar de pagina maakt de URI's opvraagbaar.
4. **`modified_on` in de lijst** maakt een echte delta mogelijk.
5. **`subtype`, `discovery` en aliassen in het record**, en een vaste identificatie per
   subtype. Nu hangt de URI van een subtype aan het Nederlandse label.
6. **De betekenis van begin- en eindjaar** bij vindplaatsen, structuren en overige objecten.
7. **Velden die de website wel toont en de API niet geeft:** status, bescherming, processtap,
   nationaliteit en eigenaar (al opgemerkt in de README van
   [Het-Zinkende-Schip/MaSS-RDF](https://github.com/Het-Zinkende-Schip/MaSS-RDF)).

## Herkomst

De graph die sinds 17 oktober 2025 op de Linked Data Voorziening staat, komt uit
[Het-Zinkende-Schip/MaSS-RDF](https://github.com/Het-Zinkende-Schip/MaSS-RDF): een omzetting
met SPARQL Anything, zonder bijwerkmechanisme. Dit model vervangt die omzetting. De
namespace `https://sdo.org/` in de gepubliceerde graph is daar op 28 oktober 2025 in de
query hersteld, maar de uitvoer is daarna niet opnieuw gemaakt of geladen.

De datasetbeschrijving op de voorziening zegt dat MaSS geen exacte posities wil geven. Het
model neemt de coördinaten over zoals de API ze levert, met zeven decimalen.

Meldingen over de brongegevens (uit de lijst van 8 december 2026): bij 7 records ligt het
beginjaar na het eindjaar (zoals Pavlopetri, 2000 en 1200; vermoedelijk jaren vóór Christus
zonder minteken), 1 record heeft jaar 0, 90 records hebben geen coördinaten.

## Gebruik

```
python convert_mass.py                    # data/ -> out/mass.trig
python convert_mass.py --met-voorstellen  # ook koppelingen die nog niet op akkoord staan
python validate_mass.py                   # controleert out/mass.trig tegen shapes.ttl
python convert_beeldbank.py --tabel beeldbank/koppeltabel_memorix_mass_kandidaten.csv  # -> out/beeldbank.trig
python validate_mass.py --data out/mass.trig out/beeldbank.trig  # beide samen controleren
```
