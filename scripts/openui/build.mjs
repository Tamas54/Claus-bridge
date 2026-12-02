// A kabin OpenUI-bundle-jének építése — a gépen, egyszer; a Railway csak Pythont épít, a kész fájlok a repóban vannak.
//
//   OPENUI_FORRAS=~/Claus/refs/openui OPENUI_ESZKOZ=~/.cache/openui-build node scripts/openui/build.mjs
//
// OPENUI_FORRAS: a Tamas54/openui fork klónja a rögzített commiton (UPSTREAM.md). OPENUI_ESZKOZ: egy mappa, amibe
// `npm install esbuild@0.25.12 zod@4.4.3` ment (a scripts/openui/package.json szerint). A kimenet:
//   static/app/openui/openui-lang.min.js   — ESM, a lang-core elemzője + kiértékelője + a kabin sémája
//   atvett/openui/konyvtar.json            — a séma és a pozicionális sorrend a Python-oldalnak
//   atvett/openui/prompt.txt               — a modell útmutatója (a felsőbb generatePrompt-tal)
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, statSync } from "node:fs";
import { tmpdir, homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ITT = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(ITT, "../..");
const kifejt = (p) => p.replace(/^~(?=\/)/, homedir());
const FORRAS = path.resolve(kifejt(process.env.OPENUI_FORRAS || "~/Claus/refs/openui"));
const ESZKOZ = path.resolve(kifejt(process.env.OPENUI_ESZKOZ || "~/.cache/openui-build"));
const LANG_CORE = path.join(FORRAS, "packages/lang-core/src");
const ZOD_DIR = path.join(ESZKOZ, "node_modules/zod/v4");
const esbuild = await import(path.join(ESZKOZ, "node_modules/esbuild/lib/main.js"));

const commit = execFileSync("git", ["-C", FORRAS, "rev-parse", "HEAD"]).toString().trim();
const verzio = JSON.parse(readFileSync(path.join(FORRAS, "packages/lang-core/package.json"), "utf8")).version;
const forras = { repo: "https://github.com/Tamas54/openui (fork: thesysdev/openui)", commit, csomag: "@openuidev/lang-core",
  verzio, licenc: "MIT" };

const csonk = {
  name: "kabin-csonkok",
  setup(b) {
    b.onResolve({ filter: /telemetry\/runtime(\.ts)?$/ }, () => ({ path: path.join(ITT, "stub/telemetry.js") }));
    b.onResolve({ filter: /^@openui\/lang-core$/ }, () => ({ path: path.join(LANG_CORE, "index.ts") }));
    b.onResolve({ filter: /^@openui\/lang-core\// }, (a) => ({ path: path.join(LANG_CORE, a.path.slice("@openui/lang-core/".length)) }));
    b.onResolve({ filter: /^ZOD_DIR\// }, (a) => ({ path: path.join(ZOD_DIR, a.path.slice("ZOD_DIR/".length)) }));
  },
};
const karcsuZod = {
  name: "karcsu-zod",
  setup(b) { b.onResolve({ filter: /^zod\/v4$/ }, () => ({ path: path.join(ITT, "stub/zod-v4.js") })); },
};
const kozos = { bundle: true, format: "esm", target: "es2020", logLevel: "warning", nodePaths: [path.join(ESZKOZ, "node_modules")],
  define: { __OPENUI_LANG_CORE_VERSION__: JSON.stringify(verzio) } };

// 1. a könyvtár → konyvtar.json + prompt.txt (node-on, a teljes zoddal: a prompt a felsőbb generátoré)
const tmp = mkdtempSync(path.join(tmpdir(), "openui-gen-"));
const gen = path.join(tmp, "gen.mjs");
await esbuild.build({ ...kozos, platform: "node", entryPoints: [path.join(ITT, "gen.mjs")], outfile: gen, plugins: [csonk] });
execFileSync(process.execPath, [gen, path.join(REPO, "atvett/openui/konyvtar.json"), path.join(REPO, "atvett/openui/prompt.txt"),
  JSON.stringify(forras)], { stdio: "inherit" });

// 2. a böngésző-bundle (karcsú zoddal, telemetria nélkül)
const ki = path.join(REPO, "static/app/openui/openui-lang.min.js");
await esbuild.build({ ...kozos, platform: "browser", entryPoints: [path.join(ITT, "entry.mjs")], outfile: ki, minify: true,
  legalComments: "eof", plugins: [csonk, karcsuZod],
  banner: { js: `/* OpenUI Lang (lang-core ${verzio}, ${commit.slice(0, 7)}) — MIT, Thesys Inc.; lásd LICENSE és UPSTREAM.md */` } });
console.log(`kész: ${path.relative(REPO, ki)} ${statSync(ki).size} bájt · forrás ${commit}`);
