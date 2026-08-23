import { apiRequest } from "@/lib/api/client";
export async function submitJob(payload: Record<string, unknown>) { return apiRequest<{ job_id: string }>("/api/process", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }); }
export async function readJob(jobId: string) { return apiRequest<{ status: string; progress?: { percent?: number; stage?: string }; error?: string }>(`/api/status/${encodeURIComponent(jobId)}`); }
