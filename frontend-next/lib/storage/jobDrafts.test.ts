import { beforeEach, expect, it, vi } from "vitest";
import { loadJobDrafts, saveJobDraft } from "./jobDrafts";
const memory = new Map<string, string>();
beforeEach(() => { memory.clear(); vi.stubGlobal("localStorage", { getItem: (key: string) => memory.get(key) ?? null, setItem: (key: string, value: string) => memory.set(key, value), clear: () => memory.clear() }); });
it("restores job IDs without storing credentials", () => {
  saveJobDraft({ jobId: "job-1", name: "ad.mp4", status: "processing" });
  expect(localStorage.getItem("hidevideo.jobs.v1")).not.toMatch(/token|cookie|authorization/i);
  expect(loadJobDrafts()).toEqual([{ jobId: "job-1", name: "ad.mp4", status: "processing" }]);
});
