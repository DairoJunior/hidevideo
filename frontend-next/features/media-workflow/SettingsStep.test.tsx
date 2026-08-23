import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { SettingsStep } from "./SettingsStep";
import { initialState } from "./workflowReducer";
const state = { ...initialState, mediaKind: "video" as const, strength: "reinforced" as const, settings: { hv5_compression_robust: true } };
it("reveals functional labels to users and technical labels to admins", () => {
  const dispatch = vi.fn();
  const { rerender } = render(<SettingsStep role="user" state={state} dispatch={dispatch} />);
  expect(screen.getByText("Resistência à compactação")).toBeVisible();
  expect(screen.queryByText(/EOT/i)).not.toBeInTheDocument();
  rerender(<SettingsStep role="admin" state={state} dispatch={dispatch} />);
  expect(screen.getByText(/EOT\/JPEG diferenciável/i)).toBeVisible();
});
