// A felsőbb lang-core telemetriája (opt-in PostHog) helyett üres függvények: a kabin bundle-je semmit nem küld ki
// (a CSP `connect-src 'self'` amúgy is tiltaná).
export function prepareParserParseTelemetry() { return undefined; }
export function captureParserParseResult() {}
export function captureParserParseException() {}
export function recordSystemPromptGeneration() {}
