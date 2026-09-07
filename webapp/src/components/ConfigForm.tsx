"use client";

import { ReferenceFacePicker } from "@/components/ReferenceFacePicker";
import type { ModuleId } from "@/lib/api";
import {
  formatValue,
  isVisible,
  parseNumeric,
  type ConfigValues,
  type SchemaField,
  type SchemaGroup,
  type SchemaModule,
} from "@/lib/schema";

/**
 * Renders the form the server described.
 *
 * Nothing here knows a field name. Every label, bound, choice and default came
 * from `/api/config-schema`, which is what keeps the real model names out of
 * this bundle and lets a regular user and an admin see different wording for
 * the same control. An unrecognised control is skipped rather than guessed at:
 * a widget rendered as the wrong type would silently send the wrong value.
 */
export function ConfigForm({
  module,
  values,
  onChange,
  disabled,
}: {
  module: SchemaModule;
  values: ConfigValues;
  onChange: (name: string, value: unknown) => void;
  disabled: boolean;
}) {
  return (
    <>
      {module.groups.map((group) => (
        <ConfigGroup
          key={group.id}
          group={group}
          values={values}
          onChange={onChange}
          disabled={disabled}
        />
      ))}
    </>
  );
}

function ConfigGroup({
  group,
  values,
  onChange,
  disabled,
}: {
  group: SchemaGroup;
  values: ConfigValues;
  onChange: (name: string, value: unknown) => void;
  disabled: boolean;
}) {
  const visible = group.fields.filter((field) => isVisible(field, values));
  // A group whose every field is conditional can end up empty; an empty
  // titled box reads as something failing to load.
  if (visible.length === 0) return null;

  const fields = (
    <div className="adv-grid">
      {visible.map((field) => (
        <Control
          key={field.name}
          field={field}
          value={values[field.name]}
          onChange={onChange}
          disabled={disabled}
        />
      ))}
    </div>
  );

  // <details> rather than a button and a state flag: it is disclosure, the
  // browser already implements it, and it stays open across a re-render
  // without this component tracking anything.
  if (group.advanced === true) {
    return (
      <details className="config-group">
        <summary>{group.title}</summary>
        {fields}
      </details>
    );
  }
  return (
    <section className="config-group">
      <h3>{group.title}</h3>
      {fields}
    </section>
  );
}

function Control({
  field,
  value,
  onChange,
  disabled,
}: {
  field: SchemaField;
  value: unknown;
  onChange: (name: string, value: unknown) => void;
  disabled: boolean;
}) {
  const id = `cfg-${field.name}`;
  const hintId = field.hint === undefined ? undefined : `${id}-hint`;

  const hint =
    field.hint === undefined ? null : (
      <p className="field-hint" id={hintId}>
        {field.hint}
      </p>
    );

  switch (field.control) {
    case "toggle":
      return (
        <label className="guard" htmlFor={id}>
          <input
            id={id}
            type="checkbox"
            checked={value === true}
            disabled={disabled}
            {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
            onChange={(event) => onChange(field.name, event.target.checked)}
          />
          <span>
            <span>{field.label}</span>
            {field.hint === undefined ? null : (
              <span className="hint" id={hintId}>
                {field.hint}
              </span>
            )}
          </span>
        </label>
      );

    case "choice":
      return (
        <fieldset className="field">
          <legend>{field.label}</legend>
          {/*
            Radios rather than a button group: they are one control with one
            value, which is what this is, and they arrow-key and announce
            correctly without any of that being reimplemented.
          */}
          <div className="seg" role="radiogroup" aria-label={field.label}>
            {(field.choices ?? []).map((choice) => (
              <label className="seg-opt" key={choice.value}>
                <input
                  type="radio"
                  name={id}
                  value={choice.value}
                  checked={value === choice.value}
                  disabled={disabled}
                  onChange={() => onChange(field.name, choice.value)}
                />
                <span>{choice.label}</span>
              </label>
            ))}
          </div>
          {hint}
        </fieldset>
      );

    case "slider":
      return (
        <div className="field">
          {/*
            The value is hidden from the accessible name and handed to
            `aria-valuetext` instead. Left inside the label it renamed the
            control on every drag; and without it a screen reader reads
            `aria-valuenow`, which for the intensity slider is the raw float
            (0.0157) rather than the 4/255 the label shows and the engine,
            the tests and the acceptance runs all reason in.
          */}
          <label htmlFor={id}>
            {field.label}{" "}
            <span className="value" aria-hidden="true">
              {formatValue(field, value)}
            </span>
          </label>
          <input
            id={id}
            type="range"
            min={field.min}
            max={field.max}
            step={field.step}
            value={typeof value === "number" ? value : 0}
            aria-valuetext={formatValue(field, value)}
            disabled={disabled}
            {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
            onChange={(event) => {
              const parsed = parseNumeric(field, event.target.value);
              if (parsed !== null) onChange(field.name, parsed);
            }}
          />
          {hint}
        </div>
      );

    case "number":
      return (
        <div className="field">
          <label htmlFor={id}>{field.label}</label>
          <input
            className="input"
            id={id}
            type="number"
            min={field.min}
            max={field.max}
            step={field.step}
            value={typeof value === "number" ? value : ""}
            disabled={disabled}
            {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
            onChange={(event) => {
              const parsed = parseNumeric(field, event.target.value);
              // An empty box while someone is retyping is not an error; the
              // server fills its own default for anything omitted.
              onChange(field.name, parsed);
            }}
          />
          {hint}
        </div>
      );

    case "text":
      return (
        <div className="field">
          <label htmlFor={id}>{field.label}</label>
          <input
            className="input"
            id={id}
            type="text"
            value={typeof value === "string" ? value : ""}
            placeholder={field.placeholder}
            disabled={disabled}
            {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
            onChange={(event) => onChange(field.name, event.target.value)}
          />
          {hint}
        </div>
      );

    case "upload_id":
      return (
        <div className="field">
          <label htmlFor={id}>{field.label}</label>
          {/*
            The reference is an upload of its own, and the embedding a worker
            makes from it is what the attack actually compares against. The
            picker does both and hands back the id the API wants — this used to
            be a text box for an id obtained some other way.
          */}
          <ReferenceFacePicker
            id={id}
            value={typeof value === "string" && value !== "" ? value : null}
            disabled={disabled}
            {...(hintId === undefined ? {} : { describedBy: hintId })}
            onChange={(uploadId) => onChange(field.name, uploadId)}
          />
          {hint}
        </div>
      );

    default:
      // An unrecognised control means this client is older than the schema it
      // was handed. Skipping the field leaves it at the server's default,
      // which is the only outcome that cannot send something unintended.
      return null;
  }
}

/**
 * Which module to configure.
 *
 * Separate from the form because the choice is not part of the schema — it is
 * which schema to use.
 *
 * The name and the summary come from the server, which decides per role what a
 * module is called; nothing here knows a technique's real name. The tags are
 * this app's own product wording — "em teste", "rápido" — which name nothing
 * confidential and so may live in the bundle.
 */
const MODULE_TAGS: Partial<Record<ModuleId, { label: string; outline?: boolean }[]>> = {
  hide_video_1: [{ label: "Em teste", outline: true }, { label: "Mais forte" }],
  hide_video_2: [{ label: "Ultra rápido" }, { label: "Sem GPU" }],
  hide_video_3: [{ label: "Áudio" }, { label: "Texto" }, { label: "Leve" }],
  hide_video_4: [{ label: "Fala" }, { label: "Experimental", outline: true }],
  hide_video_5: [{ label: "Híbrido" }, { label: "Experimental", outline: true }],
  hide_image_1: [{ label: "Imagem" }, { label: "Em teste", outline: true }],
  hide_image_2: [{ label: "Imagem" }, { label: "Máximo" }],
};

export function ModulePicker({
  modules,
  selected,
  onSelect,
  disabled,
}: {
  modules: SchemaModule[];
  selected: string;
  onSelect: (id: string) => void;
  disabled: boolean;
}) {
  return (
    <div className="mode-grid">
      {modules.map((module) => (
        <button
          key={module.id}
          type="button"
          className="hv-pick"
          disabled={disabled}
          aria-pressed={module.id === selected}
          onClick={() => onSelect(module.id)}
        >
          <span className="title">{module.name}</span>
          <span className="desc">{module.summary}</span>
          <span className="tag-row">
            {(MODULE_TAGS[module.id] ?? []).map((tag) => (
              <span className={`tag ${tag.outline === true ? "tag-outline" : "tag-neutral"}`} key={tag.label}>
                {tag.label}
              </span>
            ))}
          </span>
        </button>
      ))}
    </div>
  );
}
