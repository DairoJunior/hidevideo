#!/usr/bin/env node
/**
 * Refuse to ship a bundle that names something a regular user must not see.
 *
 * The product's confidentiality rests on the server masking real model and
 * technique names before they are serialised — see backend/auth/labels.py and
 * its Go port. That control is worth nothing if the same names are sitting in
 * the JavaScript, so this greps the built output for them.
 *
 * The list is read from labels.py itself rather than copied, because a name
 * added there and not here would be exactly the leak this exists to stop.
 */

import { readFile, readdir } from "node:fs/promises";
import { join } from "node:path";

const OUT = "out";
const LABELS = "../backend/auth/labels.py";

/** Escape a name for use in a regular expression. */
function escape(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Pull the LABELS dict keys out of the Python source. */
async function forbiddenNames() {
  const source = await readFile(LABELS, "utf8");
  const start = source.indexOf("LABELS: dict[str, str] = {");
  if (start < 0) throw new Error(`check-bundle: could not find LABELS in ${LABELS}`);
  const end = source.indexOf("\n}", start);
  const block = source.slice(start, end);

  const names = [];
  for (const match of block.matchAll(/^\s*"([^"]+)"\s*:/gm)) {
    names.push(match[1]);
  }
  if (names.length === 0) throw new Error("check-bundle: LABELS parsed as empty");
  return names;
}

/**
 * How to look for a name.
 *
 * Some of the entries are ordinary words — "clip" is a CSS property, React
 * ships `clipPath` and `clipboardData`, and "EAST" is a direction — so a
 * substring search for those fires on every build. They are only meaningful as
 * a *value*, and a leaked value arrives as a string literal, so they are
 * matched quoted and exactly.
 *
 * Everything else is matched anywhere, which is the stricter half: yolov8n,
 * ViT-B/32, ArcFace, EfficientNet-B0 — and the all-caps acronyms, which is the
 * part that changed. `^[A-Z]+$` used to send YOLO, CLIP, CRNN, PGD, FGSM and
 * UAP down the quoted path alongside "clip", on the reasoning that they were
 * ordinary words. They are not, and the leak shape they actually have is a
 * sentence: a hardcoded "Modelo YOLO" in the client matched nothing, while a
 * bare `"YOLO"` did. Nothing in the current build matches any of them
 * unquoted, which is what made the stricter rule free rather than a
 * negotiation.
 *
 * EAST keeps the exception it earns by being a word. A backstop that fails
 * every build over a compass direction gets turned off, which costs more than
 * the coverage it buys.
 */
const AMBIGUOUS_ACRONYMS = new Set(["EAST"]);

function isAmbiguousWord(name) {
  return /^[a-z]+$/.test(name) || AMBIGUOUS_ACRONYMS.has(name);
}

function patternFor(name) {
  const escaped = escape(name);
  if (isAmbiguousWord(name)) {
    // Quoted, and the whole string: "clip" is a leak, "clip-path" is React.
    return new RegExp(`(["'\`])${escaped}\\1`);
  }
  return new RegExp(escaped);
}

async function bundleFiles(dir) {
  const found = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) found.push(...(await bundleFiles(path)));
    else if (/\.(js|html|json|txt)$/.test(entry.name)) found.push(path);
  }
  return found;
}

const names = await forbiddenNames();
const files = await bundleFiles(OUT);
if (files.length === 0) {
  console.error("check-bundle: nothing in out/ — did the build run?");
  process.exit(1);
}

const findings = [];
for (const file of files) {
  const contents = await readFile(file, "utf8");
  for (const name of names) {
    if (patternFor(name).test(contents)) findings.push({ file, name });
  }
}

if (findings.length > 0) {
  console.error("check-bundle: sensitive names found in the built output:");
  for (const { file, name } of findings) console.error(`  ${file}: ${name}`);
  console.error(
    "\nThese are masked by the API before serialisation; the client must never " +
      "contain them. See backend/auth/labels.py.",
  );
  process.exit(1);
}

console.log(`check-bundle: ${files.length} files scanned, ${names.length} names, none present`);
