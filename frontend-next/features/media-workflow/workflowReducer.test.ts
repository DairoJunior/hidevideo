import { expect, it } from "vitest";

import { initialState, workflowReducer } from "./workflowReducer";
import { labelFor, userVisibleCatalog } from "./vocabulary";

const fakeUpload = { uploadId: "up-1", name: "ad.mp4", mediaKind: "video" as const, size: 120 };

it("moves from media to settings without losing uploaded files", () => {
  const selected = workflowReducer(initialState, { type: "selectMedia", media: "video" });
  const uploaded = workflowReducer(selected, { type: "uploadCompleted", upload: fakeUpload });
  const strengthened = workflowReducer(uploaded, { type: "selectStrength", strength: "reinforced" });
  expect(strengthened.uploads).toEqual([fakeUpload]);
  expect(strengthened.stage).toBe("settings");
});

it("marks a preset customized and restores it", () => {
  const selected = workflowReducer(initialState, { type: "selectMedia", media: "video" });
  const strengthened = workflowReducer(selected, { type: "selectStrength", strength: "reinforced" });
  const customized = workflowReducer(strengthened, { type: "setField", key: "metadata_clean", value: false });
  expect(customized.customized).toBe(true);
  expect(workflowReducer(customized, { type: "restorePreset" }).customized).toBe(false);
});

it("uses outcome language for users and technical language for admins", () => {
  expect(labelFor("lsb_mode", "user")).toBe("Proteção estatística");
  expect(labelFor("lsb_mode", "admin")).toBe("LSB cloak/embed");
  expect(JSON.stringify(userVisibleCatalog)).not.toMatch(/YOLO|CLIP|EOT|JPEG diferenciável|embedding/i);
});
