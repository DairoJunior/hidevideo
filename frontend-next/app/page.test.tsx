import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import Page from "./page";

it("renders the five-stage HideVideo workspace", () => {
  render(<Page />);
  expect(screen.getByRole("main", { name: "Configurar proteção" })).toBeInTheDocument();
  const rail = within(screen.getByRole("navigation", { name: "Etapas da proteção" }));
  expect(rail.getByText("Mídia")).toBeInTheDocument();
  expect(rail.getByText("Força")).toBeInTheDocument();
  expect(rail.getByText("Ajustes")).toBeInTheDocument();
  expect(rail.getByText("Destino")).toBeInTheDocument();
  expect(rail.getByText("Processamento")).toBeInTheDocument();
});
