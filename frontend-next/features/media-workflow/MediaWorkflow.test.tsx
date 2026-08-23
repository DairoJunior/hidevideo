import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { MediaWorkflow } from "./MediaWorkflow";

it("moves dynamically from media selection to a matching uploader", () => {
  render(<MediaWorkflow role="user" />);
  expect(screen.queryByLabelText("Selecionar vídeos")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Vídeo/i }));
  expect(screen.getByLabelText("Selecionar vídeos")).toHaveAttribute("accept", expect.stringContaining("video/"));
  expect(screen.queryByText(/LSB|EOT|YOLO|CLIP/i)).not.toBeInTheDocument();
});
