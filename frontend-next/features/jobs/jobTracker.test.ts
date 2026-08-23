import { describe, expect, it } from "vitest";
import { mergeJobUpdate, socketJobUpdate, socketUrl, userStage } from "./jobTracker";

describe("job tracking", () => {
  it("never lets progress move backwards", () => {
    const current = { jobId: "job-1", name: "ad.mp4", status: "processing", progress: 64, stage: "Aplicando proteção" };
    expect(mergeJobUpdate(current, { status: "processing", progress: { percent: 31, stage: "frame 8" } }).progress).toBe(64);
  });

  it("uses generic stages for common users and preserves diagnostics for admins", () => {
    expect(userStage("Perturbing keyframe 18/20", 42, "user")).toBe("Aplicando proteção");
    expect(userStage("Perturbing keyframe 18/20", 42, "admin")).toBe("Perturbing keyframe 18/20");
    expect(userStage("anything", 100, "user")).toBe("Pronto");
  });

  it("builds a same-origin websocket URL and normalizes streamed updates", () => {
    expect(socketUrl("job 1", { protocol: "https:", host: "hidevideo.pro" })).toBe(
      "wss://hidevideo.pro/ws/progress/job%201",
    );
    expect(socketJobUpdate({ status: "processing", percent: 37, stage: "frame 8" })).toEqual({
      status: "processing",
      progress: { percent: 37, stage: "frame 8" },
      error: undefined,
    });
  });
});
