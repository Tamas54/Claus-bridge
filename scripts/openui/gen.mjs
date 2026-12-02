// A könyvtárból: a JSON-séma + a pozicionális sorrend (Python-oldal) és a modell útmutatója (prompt.txt). Az
// útmutató a felsőbb `library.prompt()` kimenete; két szakaszát a mieinkre cseréljük (lásd konyvtar.mjs), és a
// „Final Verification” a mi szabályainkkal zárul. Determinisztikus: ugyanabból a könyvtárból bájtra ugyanaz.
import { writeFileSync } from "node:fs";
import { ACTION_SZAKASZ, SORREND_SZAKASZ, kabinKonyvtar, promptBeallitas } from "./konyvtar.mjs";
const [kiJson, kiPrompt, forras] = process.argv.slice(2);
const sema = kabinKonyvtar.toJSONSchema();
const spec = kabinKonyvtar.toSpec();
const komponensek = {};
for (const nev of Object.keys(sema.properties || {})) {
  const d = sema.$defs[nev];
  komponensek[nev] = { parameterek: Object.keys(d.properties || {}), kotelezo: d.required || [],
    alairas: spec.components[nev].signature };
}
writeFileSync(kiJson, JSON.stringify({ forras: JSON.parse(forras), gyoker: "Card", komponensek, sema }, null, 1) + "\n");

const szakasz = (s, cim, uj) => {
  const i = s.indexOf(`## ${cim}`);
  if (i < 0) return s;
  const j = s.indexOf("\n## ", i + 3);
  return s.slice(0, i) + uj + (j < 0 ? "" : s.slice(j + 1));
};
let p = kabinKonyvtar.prompt(promptBeallitas);
p = szakasz(p, "Action — Button Behavior", ACTION_SZAKASZ + "\n");
p = szakasz(p, "Hoisting & Streaming", SORREND_SZAKASZ + "\n");
for (const tiltott of ["https://", "http://"]) if (p.includes(tiltott)) throw new Error(`az útmutatóban külső URL maradt: ${tiltott}`);
writeFileSync(kiPrompt, p.replace(/\n{3,}/g, "\n\n").trimEnd() + "\n");
