// Karcsú `zod/v4` a böngésző-bundle-nek: ugyanaz a klasszikus API, de a 40+ nyelvi fájl (locales) és a JSON-sémából
// olvasás nélkül (mérve: 357 kB → 143 kB minifikálva). A ZOD_DIR előtagot a build.mjs oldja fel.
import * as schemas from "ZOD_DIR/classic/schemas.js";
export * from "ZOD_DIR/classic/schemas.js";
export * from "ZOD_DIR/classic/checks.js";
export * from "ZOD_DIR/classic/errors.js";
export * from "ZOD_DIR/classic/parse.js";
import { config } from "ZOD_DIR/core/index.js";
import en from "ZOD_DIR/locales/en.js";
config(en());
export { toJSONSchema } from "ZOD_DIR/core/json-schema-processors.js";
export const z = schemas;
