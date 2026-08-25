export type JobDraft = { jobId: string; name: string; status: "processing" | "completed" | "failed" };
const KEY = "hidevideo.jobs.v1";
function availableStorage(): Storage | null { return typeof localStorage !== "undefined" && typeof localStorage.getItem === "function" && typeof localStorage.setItem === "function" ? localStorage : null; }
export function loadJobDrafts(): JobDraft[] { const storage = availableStorage(); if (!storage) return []; try { const value = JSON.parse(storage.getItem(KEY) ?? "[]"); return Array.isArray(value) ? value.filter((item) => item && typeof item.jobId === "string" && typeof item.name === "string") : []; } catch { return []; } }
export function saveJobDraft(draft: JobDraft) { const storage = availableStorage(); if (!storage) return; const drafts = loadJobDrafts().filter((item) => item.jobId !== draft.jobId); storage.setItem(KEY, JSON.stringify([...drafts, { jobId: draft.jobId, name: draft.name, status: draft.status }])); }
export function replaceJobDrafts(drafts: JobDraft[]) { const storage = availableStorage(); if (!storage) return; storage.setItem(KEY, JSON.stringify(drafts.map(({ jobId, name, status }) => ({ jobId, name, status })))); }
