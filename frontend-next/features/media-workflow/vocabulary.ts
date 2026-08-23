import type { UserRole } from "@/lib/api/contracts";
const labels = { lsb_mode: { user: "Proteção estatística", admin: "LSB cloak/embed" }, hv5_compression_robust: { user: "Resistência à compactação", admin: "EOT/JPEG diferenciável" }, hv5_ensemble_enabled: { user: "Cobertura ampliada", admin: "Ensemble attack" }, hv5_diversity_intensity: { user: "Diversidade visual", admin: "Embedding diversity" }, hv5_audio_perturb: { user: "Proteção sonora", admin: "Audio perturbation" } } as const;
export type VocabularyKey = keyof typeof labels;
export function labelFor(key: VocabularyKey, role: UserRole) { return labels[key][role]; }
export const userVisibleCatalog = Object.fromEntries(Object.entries(labels).map(([key, value]) => [key, value.user]));
