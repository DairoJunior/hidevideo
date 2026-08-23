import type { Strength } from "./types";
const factor: Record<Strength, [number, number]> = { essential: [1, 2], reinforced: [3, 6], advanced: [6, 12], maximum: [10, 20] };
export function estimateProcessing(durationSeconds: number, strength: Strength) { const [min, max] = factor[strength]; return { minSeconds: Math.max(15, Math.round(durationSeconds * min)), maxSeconds: Math.max(30, Math.round(durationSeconds * max)), confidence: "indicativa" as const }; }
