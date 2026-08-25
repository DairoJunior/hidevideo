import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ExecutionStep } from "./ExecutionStep";
it("explains why local is disabled and leaves cloud selectable", () => {
  render(<ExecutionStep route="auto" onChange={vi.fn()} decision={{ local_supported: false, cloud_available: true, reasons: ["Acelerador compatível não detectado."] }} />);
  expect(screen.getByRole("button", { name: /Este computador/i })).toBeDisabled();
  expect(screen.getByText("Acelerador compatível não detectado.")).toBeVisible();
  expect(screen.getByRole("button", { name: /Nuvem/i })).toBeEnabled();
});
