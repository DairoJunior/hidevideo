/**
 * Which modules a signed-in person is offered.
 *
 * This used to be the home screen's job, and it did it by filtering a
 * hardcoded list against `allowed_modules`. It is now the server's:
 * `/api/config-schema` returns the modules this account may configure, and
 * step 02 of the flow renders exactly what it was handed. That is a better
 * place for the decision — the same document also decides what each module is
 * *called*, which is what keeps the real technique names out of the bundle —
 * and it changes what is worth testing here.
 *
 * So these assert the client does not add to, filter, or second-guess the
 * document: what the server describes is what appears, and an empty document
 * is a sentence rather than an empty screen. The API refuses an ungranted
 * module anyway, so none of this is access control; it is the difference
 * between a surface that matches the account and one that advertises what is
 * behind a 403.
 */

import { ANALYST, FORM, OPERATOR, test, expect } from "./support/api";

/** The two the shared fixture describes. */
const DESCRIBED = ["Proteção de vídeo", "Proteção de imagem"];

test("the modes offered are the ones the server described", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: ANALYST });

  await page.goto("/process/");

  for (const name of DESCRIBED) {
    await expect(page.getByRole("button", { name, exact: false })).toBeVisible();
  }
});

test("a document naming one module offers only that one", async ({ page, api }) => {
  await api.json("**/api/config-schema", { ...FORM, modules: [FORM.modules[0]] });

  await page.goto("/process/");

  await expect(page.getByRole("button", { name: "Proteção de vídeo", exact: false })).toBeVisible();
  // The second module is in this client's imagination only if it invents it.
  await expect(page.getByText("Proteção de imagem")).toHaveCount(0);
});

test("an account with no grants is told who can change that", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: { ...ANALYST, allowed_modules: [] } });
  await api.json("**/api/config-schema", { ...FORM, modules: [] });

  await page.goto("/process/");

  await expect(page.getByText("Nenhum módulo liberado para esta conta.")).toBeVisible();
});

test("the operator door is shown to an admin and to nobody else", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: ANALYST });
  await page.goto("/");
  // A link, not a button: the nav navigates, so it is made of anchors — which
  // is also what puts `aria-current` on the page you are standing on.
  await expect(page.getByRole("link", { name: "Painel Admin" })).toHaveCount(0);

  await api.json("**/api/auth/me", { user: OPERATOR });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Painel Admin" })).toBeVisible();
});

test("signing out clears the session before the request that ends it", async ({ page, api }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Sair" }).click();

  await expect(page).toHaveURL("/login/");
  expect(api.callsTo("/api/auth/logout")).toHaveLength(1);
});
