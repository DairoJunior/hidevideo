import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import Page from "./page";

it("renders the five-stage HideVideo workspace", () => {
  render(<Page />);
  expect(screen.getByRole("main", { name: "Configurar proteção" })).toBeInTheDocument();
  expect(screen.getByText("Mídia")).toBeInTheDocument();
  expect(screen.getByText("Força")).toBeInTheDocument();
  expect(screen.getByText("Ajustes")).toBeInTheDocument();
  expect(screen.getByText("Destino")).toBeInTheDocument();
  expect(screen.getByText("Processamento")).toBeInTheDocument();
});
