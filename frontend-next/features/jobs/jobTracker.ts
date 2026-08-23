import type { UserRole } from "@/lib/api/contracts";

export type TrackedJob = { jobId: string; name: string; status: string; progress: number; stage: string; error?: string };
export type JobUpdate = { status: string; progress?: { percent?: number; stage?: string }; error?: string };
const terminal = new Set(["completed", "failed", "blocked", "interrupted"]);

export function isTerminal(status: string) { return terminal.has(status); }

export function userStage(technicalStage: string | undefined, percent: number, role: UserRole) {
  if (role === "admin" && technicalStage) return technicalStage;
  if (percent >= 100) return "Pronto";
  if (percent >= 90) return "Finalizando";
  if (percent > 5) return "Aplicando proteção";
  return "Preparando";
}

export function mergeJobUpdate(current: TrackedJob, update: JobUpdate, role: UserRole = "user"): TrackedJob {
  const progress = Math.max(current.progress, Math.min(100, update.progress?.percent ?? current.progress));
  return { ...current, status: update.status, progress, stage: userStage(update.progress?.stage, progress, role), error: update.error };
}
