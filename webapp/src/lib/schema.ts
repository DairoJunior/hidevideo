/**
 * The processing form, as the server describes it.
 *
 * Nothing about this form is written into the app. Several of the controls are
 * named after real models and techniques, hiding those from a regular user is
 * a product requirement, and `scripts/check-bundle.mjs` refuses to ship a
 * bundle containing them — so the client is told what to render, and what it
 * is told depends on who is asking. `go/internal/configschema` is the other
 * half of this, and the replacement for `backend/auth/page_filter.py`.
 *
 * The consequence for this file is that it may not assume anything: not which
 * fields exist, not their order, not their defaults, not even which modules
 * are in the document. A control whose `control` is unrecognised is skipped
 * rather than guessed at, which is the only safe way to fail — a widget
 * rendered wrong silently sends the wrong value.
 */

import { request, type ModuleId } from "./api";

export type Control = "text" | "choice" | "toggle" | "slider" | "number" | "upload_id";

export interface Choice {
  value: string;
  label: string;
}

/** Hides a field until another one holds a given value. */
export interface Condition {
  field: string;
  equals: unknown;
}

export interface SchemaField {
  name: string;
  control: Control;
  label: string;
  hint?: string;
  /** What the server applies if nothing is sent. Never re-derived here. */
  default: unknown;
  min?: number;
  max?: number;
  step?: number;
  choices?: Choice[];
  show_when?: Condition;
  placeholder?: string;
}

export interface SchemaGroup {
  id: string;
  title: string;
  /** Collapsed by default: most people need four of the fifty parameters. */
  advanced?: boolean;
  fields: SchemaField[];
}

export interface SchemaModule {
  id: ModuleId;
  name: string;
  summary: string;
  groups: SchemaGroup[];
}

export interface ConfigSchema {
  version: string;
  modules: SchemaModule[];
}

/**
 * The version this client knows how to render.
 *
 * A mismatch is refused rather than attempted: the document decides what is
 * sent to `/api/process`, and rendering a shape this code does not understand
 * risks submitting a job configured differently from what was on screen.
 */
export const SUPPORTED_SCHEMA_VERSION = "1";

export class UnsupportedSchema extends Error {
  constructor(version: string) {
    super(
      `Esta versão do aplicativo não conhece o formulário do servidor (${version}). ` +
        "Recarregue a página.",
    );
    this.name = "UnsupportedSchema";
  }
}

export async function fetchSchema(signal?: AbortSignal): Promise<ConfigSchema> {
  const schema = await request<ConfigSchema>(
    "/api/config-schema",
    signal ? { signal } : {},
  );
  if (schema.version !== SUPPORTED_SCHEMA_VERSION) throw new UnsupportedSchema(schema.version);
  return schema;
}

// --- values ---------------------------------------------------------------

/** A form's current answers, keyed by field name. */
export type ConfigValues = Record<string, unknown>;

/**
 * The starting values for a module: every field at the server's default.
 *
 * Taken from the document rather than from a table here, so what is shown and
 * what the job runs with cannot disagree — that is the whole reason the server
 * builds this from the same table it validates against.
 */
export function initialValues(module: SchemaModule): ConfigValues {
  const values: ConfigValues = {};
  for (const group of module.groups) {
    for (const field of group.fields) {
      values[field.name] = field.default;
    }
  }
  return values;
}

/**
 * Whether a field is currently on screen.
 *
 * `Object.is` rather than `===` only so a NaN default cannot make a field
 * flicker; the comparison is otherwise ordinary.
 */
export function isVisible(field: SchemaField, values: ConfigValues): boolean {
  const condition = field.show_when;
  if (condition === undefined) return true;
  return Object.is(values[condition.field], condition.equals);
}

/**
 * What to send to `/api/process`.
 *
 * Hidden fields are dropped. A weight belonging to an attack that is switched
 * off is not a value the user chose — sending it would store a configuration
 * the form never showed, and the stored config is what a result is later
 * explained by. The server fills its own defaults for anything omitted.
 */
export function submittableValues(
  module: SchemaModule,
  values: ConfigValues,
): ConfigValues {
  const payload: ConfigValues = {};
  for (const group of module.groups) {
    for (const field of group.fields) {
      if (!isVisible(field, values)) continue;
      const value = values[field.name];
      if (value === undefined || value === null) continue;
      payload[field.name] = value;
    }
  }
  return payload;
}

/**
 * Coerce what an input element produced into what the field expects.
 *
 * A range and a number input both hand back strings, and `/api/process` types
 * its parameters strictly — a string where a float belongs is a 422 that reads
 * like a validation bug.
 */
export function parseNumeric(field: SchemaField, raw: string): number | null {
  const value = Number(raw);
  if (!Number.isFinite(value)) return null;
  if (field.min !== undefined && value < field.min) return field.min;
  if (field.max !== undefined && value > field.max) return field.max;
  return value;
}

/**
 * A slider's value as something readable.
 *
 * `eps` is a fraction of 255 everywhere it is reasoned about — the code, the
 * tests and the acceptance runs all say "4/255" — so a slider stepping by
 * 1/255 shows that rather than 0.0157. The rule is derived from the step the
 * server sent, not from the field's name, because naming a field here is
 * exactly the coupling this file exists to avoid.
 */
export function formatValue(field: SchemaField, value: unknown): string {
  if (typeof value !== "number") return String(value ?? "");

  const step = field.step;
  if (step !== undefined && step > 0) {
    const perByte = Math.abs(step - 1 / 255) < 1e-9;
    if (perByte) return `${Math.round(value * 255)}/255`;
    // Show exactly as many decimals as the step implies; a 0.05 step showing
    // 0.30000000000000004 is the usual floating-point embarrassment.
    const decimals = Math.max(0, Math.ceil(-Math.log10(step)));
    return value.toFixed(decimals);
  }
  return String(value);
}
