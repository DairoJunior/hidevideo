import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ProtectionRail } from "./ProtectionRail";
import { SegmentedChoice } from "./SegmentedChoice";

it("marks the current stage and keeps every stage named", () => {
  render(<ProtectionRail current="strength" states={{ media: "complete", strength: "active" }} />);
  expect(screen.getByText("Força")).toHaveAttribute("aria-current", "step");
  expect(screen.getByText("Mídia")).toHaveAccessibleName(/concluída/i);
});

it("changes the pressed segment with a real button", () => {
  const onChange = vi.fn();
  render(
    <SegmentedChoice
      label="Tipo de mídia"
      value="video"
      onChange={onChange}
      options={[{ value: "video", label: "Vídeo" }, { value: "image", label: "Imagem" }]}
    />,
  );
  const image = screen.getByRole("button", { name: "Imagem" });
  fireEvent.click(image);
  expect(onChange).toHaveBeenCalledWith("image");
  expect(screen.getByRole("button", { name: "Vídeo" })).toHaveAttribute("aria-pressed", "true");
});
