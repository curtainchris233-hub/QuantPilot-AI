import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { sanitizeFixturePayload } from "./fixture-privacy.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_PATH = path.join(HERE, "../fixtures/design-api.fixtures.json");
const payload = JSON.parse(fs.readFileSync(FIXTURES_PATH, "utf8"));
const sanitized = sanitizeFixturePayload(payload);
fs.writeFileSync(FIXTURES_PATH, `${JSON.stringify(sanitized)}\n`);
console.log(`Sanitized ${FIXTURES_PATH}`);
