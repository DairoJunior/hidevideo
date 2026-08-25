import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { StrengthStep } from "./StrengthStep";
import { initialState } from "./workflowReducer";

it("selects reinforced protection without submitting a job", () => {
  const dispatch = vi.fn();
  render(<StrengthStep state={{ ...initialState, mediaKind: "video" }} dispatch={dispatch} />);
  fireEvent.click(screen.getByRole("button", { name: /Reforçada/i }));
  expect(dispatch).toHaveBeenCalledWith({ type: "selectStrength", strength: "reinforced" });
});
