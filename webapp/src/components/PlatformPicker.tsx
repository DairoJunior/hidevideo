"use client";

/**
 * Where the media is going, and what that implies.
 *
 * Choosing a destination fills in the handful of fields that matter for it —
 * survive this platform's re-encode, do not match its hashes — and the person
 * can still change any of them in the advanced options afterwards.
 *
 * The summary beside the picker is derived from the values that will actually
 * be sent, not from a written-out description of them. The design spells the
 * rows out as strings ("Anti-compressão · Ligado"), which is a second copy of
 * the preset that can disagree with the first; reading them back off the form
 * means the panel cannot say one thing while the job does another. The wording
 * for each field comes from the schema, so it stays role-appropriate.
 */

import { PLATFORMS, type Platform, type PlatformId } from "@/lib/platforms";
import { formatValue, type ConfigValues, type SchemaModule } from "@/lib/schema";

export function PlatformPicker({
  selected,
  onSelect,
  disabled,
}: {
  selected: PlatformId;
  onSelect: (platform: Platform) => void;
  disabled: boolean;
}) {
  return (
    <div className="platform-grid" role="group" aria-label="Onde vai publicar?">
      {PLATFORMS.map((platform) => (
        <button
          key={platform.id}
          type="button"
          className="hv-pick hv-pick-flat"
          aria-pressed={selected === platform.id}
          disabled={disabled}
          onClick={() => onSelect(platform)}
        >
          <span className="name">
            {platform.name}
            {platform.badge === undefined ? null : (
              <span className="tag tag-outline">{platform.badge}</span>
            )}
          </span>
          <small>{platform.description}</small>
        </button>
      ))}
    </div>
  );
}

/** One row of the preset panel: a field's label and its value as words. */
interface PresetRow {
  key: string;
  label: string;
  value: string;
}

/**
 * Read the current answers back as the rows the preset panel shows.
 *
 * Only fields the schema actually describes are listed, and each is looked up
 * by name rather than assumed — this client is not allowed to know that
 * `eps` exists, only that the server said there is a field called that with
 * that label.
 */
export function presetRows(module: SchemaModule, values: ConfigValues): PresetRow[] {
  const rows: PresetRow[] = [];

  for (const group of module.groups) {
    for (const field of group.fields) {
      const value = values[field.name];

      // A guard that is off is not worth a row: the panel is a summary of what
      // will happen, and "Anti-hash · Desligado" is a line about nothing.
      if (field.control === "toggle") {
        if (value === true) rows.push({ key: field.name, label: field.label, value: "Ligado" });
        continue;
      }

      if (field.control === "choice" && typeof value === "string") {
        const choice = field.choices?.find((option) => option.value === value);
        if (choice !== undefined) {
          rows.push({ key: field.name, label: field.label, value: choice.label });
        }
        continue;
      }

      // Numbers are formatted by the step the server sent, which is what turns
      // a 1/255 step into "4/255" — the same helper the slider's own label
      // uses, so the two cannot word the same value differently. Deliberately
      // not keyed off the field's name: this bundle is not allowed to know
      // which fields exist, only what it was handed.
      if ((field.control === "slider" || field.control === "number") && typeof value === "number") {
        rows.push({ key: field.name, label: field.label, value: formatValue(field, value) });
      }
    }
  }
  return rows;
}

export function PresetSummary({
  module,
  values,
  platformName,
}: {
  module: SchemaModule;
  values: ConfigValues;
  platformName: string;
}) {
  const rows = presetRows(module, values);

  return (
    <div className="preset-box">
      <div className="preset-label">Preset · {platformName}</div>
      <div className="preset-row">
        <span className="k">Modo</span>
        <span className="v">{module.name}</span>
      </div>
      {rows.map((row) => (
        <div className="preset-row" key={row.key}>
          <span className="k">{row.label}</span>
          <span className="v">{row.value}</span>
        </div>
      ))}
    </div>
  );
}
