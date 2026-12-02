// Forrás: thesysdev/openui packages/react-ui/src/genui-lib (Card, CardHeader, TextContent, Callout, Table, Col, Charts,
// Form, Input, Select, Button, ListBlock) @ 32062d6 (MIT) — a kabin saját, karcsú komponenskönyvtára: a felsőbb
// könyvtár aláírásai, ahol illik; kép, ikon, külső URL, iframe, lekérdezés (Query/Mutation) és állapotkötés
// ($változó) nélkül. Új: CompareTable, Timeline, Stat; a diagram címe és egysége a 3. és 4. argumentum.
//
// MIÉRT: a Kommandant (12-02): „és a kabinba minden agent tudja használni ezt is”. Az ügynök válasza egy ```openui
// blokkban felületet írhat (táblázat, diagram, összevetés, idővonal, űrlap); a kabin kirajzolja, a Telegram szöveges
// tartalékot kap, a Studio képet. Ez a fájl az EGYETLEN forrás: belőle épül (`build.mjs`)
//   * a böngésző-bundle sémája (static/app/openui/openui-lang.min.js),
//   * a Python-oldal könyvtára (atvett/openui/konyvtar.json: pozicionális sorrend, kötelező mezők, típusok),
//   * a modell útmutatója (atvett/openui/prompt.txt — a felsőbb `prompt()`-tal, bájtra determinisztikus).
// A leírások szándékosan rövidek: az útmutató minden felületes körben a kérésbe megy (lábnyom).
import { z } from "zod/v4";
import { action, createLibrary, defineComponent } from "@openui/lang-core";

const C = (name, props, description) => defineComponent({ name, props: z.object(props), description, component: null });

// ── Tartalom ────────────────────────────────────────────────────────────────
const CardHeader = C("CardHeader", { title: z.string().optional(), subtitle: z.string().optional() },
  "Header with optional title and subtitle");
const TextContent = C("TextContent", {
  text: z.string(),
  size: z.enum(["small", "default", "large", "small-heavy", "large-heavy"]).optional(),
}, "Text block; **bold** and `code` work");
const Callout = C("Callout", {
  variant: z.enum(["info", "warning", "error", "success", "neutral"]),
  title: z.string(),
  description: z.string(),
}, "Banner: warning, key finding, missing data");

// ── Adat ────────────────────────────────────────────────────────────────────
const Col = C("Col", {
  label: z.string(),
  data: z.any(),
  type: z.enum(["string", "number"]).optional(),
  unit: z.string().optional(),
}, "Column: label + data array (one value per row)");
const Table = C("Table", { columns: z.array(Col.ref) }, "Data table, column-oriented");
const CompareRow = C("CompareRow", {
  label: z.string(),
  values: z.array(z.union([z.string(), z.number()]).nullable()),
  better: z.enum(["higher", "lower"]).optional(),
  unit: z.string().optional(),
}, "One criterion: one value per item, in item order; better marks the winning direction");
const CompareTable = C("CompareTable", {
  items: z.array(z.string()),
  rows: z.array(CompareRow.ref),
  best: z.string().optional(),
}, "2–5 options side by side; best names the recommended item");
const Stat = C("Stat", {
  label: z.string(),
  value: z.union([z.number(), z.string()]),
  unit: z.string().optional(),
  delta: z.string().optional(),
  trend: z.enum(["up", "down", "flat"]).optional(),
}, 'Big-number KPI tile; delta is text ("+12% okt.")');
const TagBlock = C("TagBlock", { tags: z.array(z.string()) }, "Row of small labels");
const ListItem = C("ListItem", { title: z.string(), subtitle: z.string().optional() }, "One list row");
const ListBlock = C("ListBlock", {
  items: z.array(ListItem.ref),
  variant: z.enum(["number", "bullet"]).optional(),
}, "Numbered (steps) or bulleted list");
const TimelineItem = C("TimelineItem", {
  date: z.string(),
  title: z.string(),
  details: z.string().optional(),
  status: z.enum(["done", "current", "next"]).optional(),
}, "One dated event; status marks where we are");
const Timeline = C("Timeline", { items: z.array(TimelineItem.ref) }, "Dated events, oldest first");

// ── Diagram ─────────────────────────────────────────────────────────────────
const Series = C("Series", { category: z.string(), values: z.array(z.number().nullable()) },
  "One data series; null = missing value");
const chart = (extra = {}) => ({
  labels: z.array(z.string()),
  series: z.array(Series.ref),
  title: z.string().optional(),
  unit: z.string().optional(),
  ...extra,
});
const BarChart = C("BarChart", chart({ variant: z.enum(["grouped", "stacked"]).optional(), xLabel: z.string().optional() }),
  "Vertical bars: values across categories (months)");
const LineChart = C("LineChart", chart({ xLabel: z.string().optional() }), "Lines: trends over time");
const HorizontalBarChart = C("HorizontalBarChart", chart({ variant: z.enum(["grouped", "stacked"]).optional() }),
  "Horizontal bars: long labels, rankings");
const PieChart = C("PieChart", {
  labels: z.array(z.string()),
  values: z.array(z.number()),
  title: z.string().optional(),
  unit: z.string().optional(),
  variant: z.enum(["pie", "donut"]).optional(),
}, "Shares of a whole, 2–7 slices");

// ── Űrlap és gomb ───────────────────────────────────────────────────────────
const Button = C("Button", {
  label: z.string(),
  action: action().optional(),
  variant: z.enum(["primary", "secondary", "tertiary"]).optional(),
}, "Button; see Actions");
const Buttons = C("Buttons", { buttons: z.array(Button.ref), direction: z.enum(["row", "column"]).optional() },
  "Group of buttons");
const Input = C("Input", {
  name: z.string(),
  placeholder: z.string().optional(),
  type: z.enum(["text", "email", "number", "date"]).optional(),
  rules: z.object({ required: z.boolean().optional(), maxLength: z.number().optional(), min: z.number().optional(),
    max: z.number().optional() }).optional(),
}, "Single-line input; name = field key");
const TextArea = C("TextArea", { name: z.string(), placeholder: z.string().optional(), rows: z.number().optional() },
  "Multi-line input");
const SelectItem = C("SelectItem", { value: z.string(), label: z.string() }, "Option");
const Select = C("Select", { name: z.string(), items: z.array(SelectItem.ref), placeholder: z.string().optional() },
  "Dropdown");
const FormControl = C("FormControl", {
  label: z.string(),
  input: z.union([Input.ref, TextArea.ref, Select.ref]),
  hint: z.string().optional(),
}, "Labelled field");
const Form = C("Form", { name: z.string(), buttons: Buttons.ref, fields: z.array(FormControl.ref) },
  "Form; its buttons send the values with their sentence");

// ── Elrendezés ──────────────────────────────────────────────────────────────
const Stack = C("Stack", {
  children: z.array(z.any()),
  direction: z.enum(["row", "column"]).optional(),
  gap: z.enum(["s", "m", "l"]).optional(),
}, "Flex container; rows wrap on a phone");
const Card = C("Card", { children: z.array(z.any()), variant: z.enum(["card", "sunk", "clear"]).optional() },
  "One answer block; children stack top to bottom");

export const csoportok = [
  { name: "Layout", components: ["Card", "Stack"] },
  { name: "Content", components: ["CardHeader", "TextContent", "Callout"],
    notes: ['- Last child: TextContent("Forrás: <tool or page, date>", "small").'] },
  { name: "Tables", components: ["Table", "Col", "CompareTable", "CompareRow"],
    notes: ['- Table([Col("Hónap", months), Col("Költés", usd, "number", "USD")]). At most 40 rows; say how many are left out.'] },
  { name: "Charts", components: ["BarChart", "LineChart", "HorizontalBarChart", "PieChart", "Series"],
    notes: ['- BarChart(months, [Series("LLM", usd)], "Havi LLM-költés", "USD"): title and unit are never left out. At most 12 categories.'] },
  { name: "Data Display", components: ["Stat", "TagBlock", "ListBlock", "ListItem", "Timeline", "TimelineItem"],
    notes: ['- 2–4 Stats side by side: Stack([...], "row").'] },
  { name: "Forms and buttons", components: ["Form", "FormControl", "Input", "TextArea", "Select", "SelectItem",
    "Button", "Buttons"] },
];

export const kabinKonyvtar = createLibrary({
  root: "Card",
  componentGroups: csoportok,
  components: [Card, Stack, CardHeader, TextContent, Callout, Table, Col, CompareTable, CompareRow,
    BarChart, LineChart, HorizontalBarChart, PieChart, Series, Stat, TagBlock, ListBlock, ListItem, Timeline,
    TimelineItem, Form, FormControl, Input, TextArea, Select, SelectItem, Button, Buttons],
});

export const promptBeallitas = {
  inlineMode: false,
  toolCalls: false,
  bindings: false,
  builtinFunctions: false,
  preamble: "You can draw UI in the Kommandant's kabin (the Bridge web app) with OpenUI Lang. Use it only when the "
    + "request asks for a table, chart, comparison, timeline, form or a set of key figures. All visible text is "
    + "Hungarian.",
  additionalRules: [
    "Write 1–3 sentences of prose first; they must stand on their own (Telegram gets only a text version of the block).",
    "Then exactly one ```openui fenced block, starting with root = Card([...]).",
    "Numbers come only from tool results or the conversation; never invent data. Give the unit and the source.",
    'Number columns: type "number" and a unit. Arrays may be plucked (rows.usd); @Sum @Avg @Min @Max @Round @Count work on arrays.',
    "No images, icons, external URLs, HTML or scripts: they are not rendered.",
  ],
  examples: [
    `root = Card([head, kpi, chart, tbl, src])
head = CardHeader("Havi LLM-költés", "2026. augusztus–november")
kpi = Stack([Stat("November", 41.2, "USD", "+18% okt.", "up"), Stat("Átlag", @Round(@Avg(usd), 1), "USD")], "row")
months = ["aug.", "szept.", "okt.", "nov."]
usd = [28.4, 30.0, 34.9, 41.2]
chart = BarChart(months, [Series("Költés", usd)], "Havi LLM-költés", "USD")
tbl = Table([Col("Hónap", months), Col("Költés", usd, "number", "USD")])
src = TextContent("Forrás: llm_kapu könyvelés, 2026-12-02", "small")`,
  ],
};

// A felsőbb prompt két szakasza helyett a mieink (gen.mjs cseréli, determinisztikusan): az Action-szakasz külső URL-t
// mutat példának (nálunk tilos), a Hoisting-szakasz a folyamatos rajzolásról szól (a kabin kész választ rajzol).
export const ACTION_SZAKASZ = `## Actions

A button's action is one step:
- @ToAssistant("<sentence>") sends that sentence to you as the Kommandant's message, with the form values. Write it in Hungarian, as he would say it: Button("Részletek", @ToAssistant("Mutasd részletesen a B ajánlatot")). A button without an action sends its label.
- @OpenUrl("/app/?nezet=…") opens one of our own kabin pages. Nothing else.
A button never acts by itself: sending, paying or publishing stops at a draft he approves in the kabin.
`;
export const SORREND_SZAKASZ = `## Order

Write root = Card(...) first. A name may be used before its definition; every name must be reachable from root.
`;
