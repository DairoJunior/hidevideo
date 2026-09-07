/**
 * Where the media is going, as a set of answers to the module's own form.
 *
 * A platform is not a server concept — nothing in the job contract knows what
 * "Meta Ads" is. It is a shortcut: choosing one fills in the handful of fields
 * that matter for that destination, and the person can still change any of
 * them afterwards in the advanced options.
 *
 * Only values live here, never wording for the fields themselves. That split
 * is the rule `go/internal/configschema` states: "Only wording is
 * role-dependent. Values are shared, because they are the wire contract."
 * So the labels beside these values come from /api/config-schema, which
 * decides per role what each one is called — and none of them reaches this
 * bundle, which is what `scripts/check-bundle.mjs` enforces.
 *
 * The module is deliberately *not* set here. Which module runs is the answer
 * to step 02, and a platform chosen in step 03 must not silently overwrite it.
 */

import type { ConfigValues } from "./schema";

export type PlatformId = "meta" | "tiktok" | "google" | "custom";

export interface Platform {
  id: PlatformId;
  name: string;
  /** Shown as an outline tag beside the name. Absent for a settled one. */
  badge?: string;
  description: string;
  /**
   * Fields to apply on top of the module's defaults. A field a platform does
   * not mention keeps whatever the server said it should be.
   */
  values: ConfigValues;
}

/** The perturbation budget, in the 1/255 units the engine and the UI both use. */
export const EPS_UNIT = 1 / 255;

/** Turn a step count into the float the contract carries. */
export function epsFromSteps(steps: number): number {
  return steps * EPS_UNIT;
}

export const PLATFORMS: Platform[] = [
  {
    id: "meta",
    name: "Meta Ads",
    description: "Facebook e Instagram Ads.",
    // Meta re-encodes hard on upload and matches against known files, so the
    // preset is: survive the re-encode, and do not match.
    values: {
      compression_robust: true,
      hash_attack: true,
      eps: epsFromSteps(4),
    },
  },
  {
    id: "tiktok",
    name: "TikTok Ads",
    badge: "Em teste",
    description: "TikTok Ads Manager.",
    values: {
      compression_robust: true,
      nsfw_attack: true,
      eps: epsFromSteps(6),
    },
  },
  {
    id: "google",
    name: "Google / YouTube",
    badge: "Beta",
    description: "Google Ads e YouTube.",
    values: {
      compression_robust: true,
      target_model: "both",
      eps: epsFromSteps(4),
    },
  },
  {
    id: "custom",
    name: "Personalizado",
    description: "Configure cada opção manualmente.",
    // Nothing applied: the module's own defaults stand until they are changed.
    values: {},
  },
];

export function platformById(id: PlatformId): Platform {
  const found = PLATFORMS.find((platform) => platform.id === id);
  // The id comes from this file's own union, so this cannot happen at runtime;
  // it is here so the return type is not optional at every call site.
  if (found === undefined) throw new Error(`unknown platform: ${id}`);
  return found;
}

/**
 * Apply a platform on top of the values already in the form.
 *
 * A merge rather than a replacement: the person may have set the intensity or
 * a guard before choosing a destination, and only the fields the platform
 * actually names should move.
 */
export function applyPlatform(values: ConfigValues, platform: Platform): ConfigValues {
  return { ...values, ...platform.values };
}
