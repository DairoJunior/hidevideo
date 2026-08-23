import { afterEach, expect, it, vi } from "vitest";

import { apiRequest } from "./client";

afterEach(() => vi.unstubAllGlobals());

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  })));
}

it("normalizes structured FastAPI errors", async () => {
  mockFetch(422, { detail: { code: "invalid_media", message: "Arquivo inválido.", action: "Escolha outro arquivo." } });
  await expect(apiRequest("/api/process", { method: "POST" })).rejects.toMatchObject({
    code: "invalid_media",
    message: "Arquivo inválido.",
    action: "Escolha outro arquivo.",
  });
});

it("never exposes object Object for an unknown error", async () => {
  mockFetch(500, { detail: { unexpected: true } });
  await expect(apiRequest("/api/process")).rejects.toMatchObject({
    message: "Não foi possível concluir a solicitação.",
  });
});
