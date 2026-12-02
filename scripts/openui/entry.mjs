// A kabin böngésző-bundle-je (static/app/openui/openui-lang.min.js): a felsőbb lang-core elemzője és kiértékelője,
// és a kabin könyvtárának sémája (a konyvtar.mjs-ből, build-időben). React és a felsőbb komponensek NÉLKÜL — a
// rajzolás a mi vanilla kódunk (static/app/openui.js).
export { createParser, createStreamingParser } from "@openui/lang-core/parser/index.ts";
export { evaluateRoot } from "@openui/lang-core/runtime/evaluate-tree.ts";
export { createStore } from "@openui/lang-core/runtime/store.ts";
export { BuiltinActionType, isElementNode } from "@openui/lang-core/parser/types.ts";
import KONYVTAR from "../../atvett/openui/konyvtar.json";
export const SEMA = KONYVTAR.sema;
export const GYOKER = KONYVTAR.gyoker;
export const FORRAS = KONYVTAR.forras;
