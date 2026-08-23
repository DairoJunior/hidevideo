import type { StageKey } from "@/components/ui/ProtectionRail";
export type MediaKind = "video" | "image";
export type Strength = "essential" | "reinforced" | "advanced" | "maximum";
export type UploadItem = { uploadId: string; name: string; mediaKind: MediaKind; size: number; status?: "uploaded" | "failed"; error?: string };
export type WorkflowState = { stage: StageKey; mediaKind: MediaKind | null; strength: Strength | null; uploads: UploadItem[]; settings: Record<string, boolean | number | string>; customized: boolean; executionRoute: "auto" | "local" | "cloud"; jobsSubmitted: boolean };
export type WorkflowAction = { type: "selectMedia"; media: MediaKind } | { type: "uploadCompleted"; upload: UploadItem } | { type: "selectStrength"; strength: Strength } | { type: "setField"; key: string; value: boolean | number | string } | { type: "restorePreset" } | { type: "setExecutionRoute"; route: WorkflowState["executionRoute"] };
