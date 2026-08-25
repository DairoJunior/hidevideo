/**
 * The module list, which is the first thing a signed-in person sees.
 *
 * What it renders is a filter over what the account was granted, and the point
 * of testing it in a browser is that the filter is the only thing standing
 * between a regular user and the name of a module they were not sold. The API
 * refuses those modules anyway — it has to, since nothing stops a request being
 * made directly — so this is not access control; it is the difference between a
 * product surface that matches the account and one that advertises what is
 * behind a 403.
 */

import {
  ANALYST,
  ANALYST_MODULE_NAMES,
  OPERATOR,
  WITHHELD_MODULE_NAMES,
  test,
  expect,
} from "./support/api";

test("only the granted modules are offered", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: ANALYST });

  await page.goto("/");

  for (const name of ANALYST_MODULE_NAMES) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }
  for (const name of WITHHELD_MODULE_NAMES) {
    await expect(page.getByRole("heading", { name })).toHaveCount(0);
  }
});

test("an account with every module granted is offered every module", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: OPERATOR });

  await page.goto("/");

  for (const name of [...ANALYST_MODULE_NAMES, ...WITHHELD_MODULE_NAMES]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }
});

test("an account with no grants is told who can change that", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: { ...ANALYST, allowed_modules: [] } });

  await page.goto("/");

  await expect(page.getByText("Nenhum módulo liberado para esta conta.")).toBeVisible();
});

test("the operator door is shown to an admin and to nobody else", async ({ page, api }) => {
  await api.json("**/api/auth/me", { user: ANALYST });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Administração" })).toHaveCount(0);

  await api.json("**/api/auth/me", { user: OPERATOR });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Administração" })).toBeVisible();
});

test("signing out clears the session before the request that ends it", async ({ page, api }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Sair" }).click();

  await expect(page).toHaveURL("/login/");
  expect(api.callsTo("/api/auth/logout")).toHaveLength(1);
});
