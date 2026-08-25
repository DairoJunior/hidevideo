"use client";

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
    <div className="config-fields">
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
      <p className="notice small" id={hintId}>
        {field.hint}
      </p>
    );

  switch (field.control) {
    case "toggle":
      return (
        <div className="field toggle-field">
          <label htmlFor={id}>
            <input
              id={id}
              type="checkbox"
              checked={value === true}
              disabled={disabled}
              {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
              onChange={(event) => onChange(field.name, event.target.checked)}
            />
            <span>{field.label}</span>
          </label>
          {hint}
        </div>
      );

    case "choice":
      return (
        <fieldset className="field choice-field">
          <legend>{field.label}</legend>
          {/*
            Radios rather than a button group: they are one control with one
            value, which is what this is, and they arrow-key and announce
            correctly without any of that being reimplemented.
          */}
          <div className="choices">
            {(field.choices ?? []).map((choice) => (
              <label className="choice" key={choice.value}>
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
          <label htmlFor={id}>
            {field.label} <span className="value">{formatValue(field, value)}</span>
          </label>
          <input
            id={id}
            type="range"
            min={field.min}
            max={field.max}
            step={field.step}
            value={typeof value === "number" ? value : 0}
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
            The reference is an upload of its own and has to go through the
            upload path before it can be named here. Until that screen exists
            this takes the id, which is what the API wants and what an admin
            can already obtain — better than a control that pretends to work.
          */}
          <input
            id={id}
            type="text"
            value={typeof value === "string" ? value : ""}
            placeholder="ID de um envio anterior"
            disabled={disabled}
            {...(hintId === undefined ? {} : { "aria-describedby": hintId })}
            onChange={(event) =>
              onChange(field.name, event.target.value === "" ? null : event.target.value)
            }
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
 */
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
    <div className="module-grid">
      {modules.map((module) => (
        <button
          key={module.id}
          type="button"
          className={module.id === selected ? "module selected" : "module"}
          disabled={disabled}
          aria-pressed={module.id === selected}
          onClick={() => onSelect(module.id)}
        >
          <h3>{module.name}</h3>
          <p>{module.summary}</p>
        </button>
      ))}
    </div>
  );
}
