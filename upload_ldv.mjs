#!/usr/bin/env node
// Zet een of meer TriG-bestanden in de dataset rce/mass op de Linked Data Voorziening van de RCE.
//
// Elke graph die in de bestanden voorkomt, wordt in de dataset vervangen: eerst
// verwijderd, daarna opnieuw geladen. Andere graphs blijven staan, tenzij ze met
// --remove-graph worden genoemd.
//
// Gebruik:
//   node upload_ldv.mjs out/mass.trig --dry-run      (laat zien wat er zou gebeuren)
//   node upload_ldv.mjs out/mass.trig                (token in TRIPLYDB_TOKEN)
//   node upload_ldv.mjs out/mass.trig out/batavia.trig
//   node upload_ldv.mjs out/mass.trig --remove-graph <IRI> [--remove-graph <IRI>]
//
// Nodig: Node.js en het pakket @triply/triplydb (npm install).

import App from "@triply/triplydb";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const API = "https://api.linkeddata.cultureelerfgoed.nl";
const ACCOUNT = "rce";
const DATASET = "mass";
const here = path.dirname(fileURLToPath(import.meta.url));

const args = process.argv.slice(2);
const dryRun = args.includes("--dry-run");
const allowPartial = args.includes("--ook-onvolledig");
const remove = [];
const files = [];
for (let i = 0; i < args.length; i++) {
  if (args[i] === "--remove-graph") remove.push(args[++i]);
  else if (!args[i].startsWith("--")) files.push(args[i]);
}
const absent = files.filter((f) => !fs.existsSync(f));
if (files.length === 0 || absent.length) {
  console.error(absent.length ? `Bestand niet gevonden: ${absent.join(", ")}`
    : "Geef het TriG-bestand op, bijvoorbeeld: node upload_ldv.mjs out/mass.trig");
  process.exit(2);
}
const file = files.join(", ");

// Welke graphs staan er in de bestanden? Een bestand zonder graph is een fout: dan zou er niets vervangen worden.
const inFile = [];
for (const f of files) {
  const text = fs.readFileSync(f, "utf8");
  const found = [...new Set([...text.matchAll(/^\s*<([^>\s]+)>\s*\{/gm)].map((m) => m[1]))];
  if (found.length === 0) {
    console.error(`Geen graphs gevonden in ${f}; er wordt niets geüpload.`);
    process.exit(2);
  }
  for (const g of found) if (!inFile.includes(g)) inFile.push(g);
}
if (inFile.length === 0) {
  console.error(`Geen graphs gevonden in ${file}; er wordt niets geüpload.`);
  process.exit(2);
}

// Geen halve dataset publiceren: alle records uit de lijst moeten zijn opgehaald.
const listPath = path.join(here, "data", "list_nl.json");
const recDir = path.join(here, "data", "records", "nl");
if (fs.existsSync(listPath) && fs.existsSync(recDir)) {
  const listed = JSON.parse(fs.readFileSync(listPath, "utf8")).map((r) => String(r.id));
  const fetched = new Set(fs.readdirSync(recDir).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5)));
  const missing = listed.filter((id) => !fetched.has(id)).length;
  // 'pending' in state.json: het record is nog niet in alle talen opgehaald
  const statePath = path.join(here, "data", "state.json");
  const state = fs.existsSync(statePath) ? JSON.parse(fs.readFileSync(statePath, "utf8")).records : {};
  const pending = Object.values(state).filter((r) => r.pending && r.pending.length).length;
  console.log(`Records: ${listed.length} in de lijst, ${missing} nog niet opgehaald, ${pending} nog niet in alle talen`);
  if ((missing || pending) && !allowPartial && !dryRun) {
    console.error("GESTOPT: de gegevens zijn nog niet volledig opgehaald. Er is niets geüpload. " +
      "Gebruik --ook-onvolledig om toch te uploaden.");
    process.exit(3);
  }
}

const token = process.env.TRIPLYDB_TOKEN;
if (!token && !dryRun) {
  console.error("GESTOPT: de omgevingsvariabele TRIPLYDB_TOKEN ontbreekt.");
  process.exit(2);
}

async function graphs(dataset) {
  const out = new Map();
  for await (const g of dataset.getGraphs()) {
    const info = typeof g.getInfo === "function" ? await g.getInfo() : g;
    out.set(info.graphName, info.numberOfStatements);
  }
  return out;
}

function show(title, map) {
  console.log(title);
  for (const [name, n] of map) console.log(`  ${String(n).padStart(8)}  ${name}`);
}

const app = App.get(token ? { token, url: API } : { url: API });
const account = await app.getAccount(ACCOUNT);
const dataset = await account.getDataset(DATASET);

const before = await graphs(dataset);
show(`Dataset ${ACCOUNT}/${DATASET} nu:`, before);

const toDelete = [...new Set([...inFile, ...remove])].filter((g) => before.has(g));
const missing = remove.filter((g) => !before.has(g));
console.log(`In ${file}: ${inFile.join(", ")}`);
console.log(`Te vervangen of te verwijderen: ${toDelete.length ? toDelete.join(", ") : "geen"}`);
if (missing.length) console.log(`Niet aanwezig, dus niet te verwijderen: ${missing.join(", ")}`);

if (dryRun) {
  console.log("Proefrun: er is niets gewijzigd.");
  process.exit(0);
}

for (const g of toDelete) {
  console.log(`Verwijderen: ${g}`);
  await dataset.deleteGraph(g);
}
console.log(`Uploaden: ${file}`);
await dataset.importFromFiles(files);

const after = await graphs(dataset);
show(`Dataset ${ACCOUNT}/${DATASET} na het uploaden:`, after);
const failed = inFile.filter((g) => !after.get(g));
if (failed.length) {
  console.error(`MISLUKT: deze graphs staan er niet of zijn leeg: ${failed.join(", ")}`);
  process.exit(1);
}
console.log("Klaar.");
