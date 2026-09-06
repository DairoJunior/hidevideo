/**
 * Signing in, both ways, and the guard that sends people here.
 *
 * The API answers a correct password with 200 either way — a session, or
 * `{twofa_required: true}` and nothing else — so the two outcomes are told
 * apart by shape rather than by status. That is the whole reason these two
 * tests are separate: a client that branched on the status code would read a
 * challenge as a success and drop someone on a screen with no session.
 */

import { OPERATOR, test, expect } from "./support/api";
import { alerts } from "./support/screen";

test("a correct password without a second factor signs in and leaves the form", async ({
  page,
  api,
}) => {
  // Signed out, so that reaching the module list afterwards can only be the
  // login having worked rather than a session that was already there.
  await api.refuse("**/api/auth/me", 401, "Sessão ausente.");

  await page.goto("/login/");

  await page.getByLabel("Usuário").fill(OPERATOR.username);
  await page.getByLabel("Senha").fill("uma-senha-correta");
  await page.getByRole("button", { name: "Entrar" }).click();

  await expect(page.getByRole("heading", { name: "Olá, operadora." })).toBeVisible();
  await expect(page).toHaveURL("/");

  const [attempt] = api.callsTo("/api/auth/login");
  expect(attempt?.body).toEqual({ username: OPERATOR.username, password: "uma-senha-correta" });
});

test("a 2FA account is asked for the code, and the password is re-sent with it", async ({
  page,
  api,
}) => {
  await api.refuse("**/api/auth/me", 401, "Sessão ausente.");
  // The challenge first, the session second: the same endpoint, answering
  // differently because the request now carries a code.
  await api.sequence("**/api/auth/login", [{ twofa_required: true }, { user: OPERATOR }]);

  await page.goto("/login/");
  await page.getByLabel("Usuário").fill(OPERATOR.username);
  await page.getByLabel("Senha").fill("uma-senha-correta");
  await page.getByRole("button", { name: "Entrar" }).click();

  await expect(page.getByText("Confirme o código do autenticador.")).toBeVisible();
  await page.getByLabel("Código de verificação").fill("123456");
  await page.getByRole("button", { name: "Confirmar" }).click();

  await expect(page.getByRole("heading", { name: "Olá, operadora." })).toBeVisible();

  // The invariant worth pinning: nothing is remembered between the two
  // requests, so the second one carries the password again rather than a token
  // the client held across a round trip.
  const attempts = api.callsTo("/api/auth/login");
  expect(attempts).toHaveLength(2);
  expect(attempts[1]?.body).toEqual({
    username: OPERATOR.username,
    password: "uma-senha-correta",
    totp_code: "123456",
  });
});

test("a rejected code is announced and cleared, and the password is not asked for again", async ({
  page,
  api,
}) => {
  await api.refuse("**/api/auth/me", 401, "Sessão ausente.");
  await api.json("**/api/auth/login", { twofa_required: true });

  await page.goto("/login/");
  await page.getByLabel("Usuário").fill(OPERATOR.username);
  await page.getByLabel("Senha").fill("uma-senha-correta");
  await page.getByRole("button", { name: "Entrar" }).click();

  const code = page.getByLabel("Código de verificação");
  await expect(code).toBeVisible();

  // Declared after the challenge landed, so the second attempt is the one that
  // is refused. Later declarations win, which is what makes a mid-test change
  // of the server's mind expressible at all.
  await api.refuse("**/api/auth/login", 401, "Código inválido.");
  await code.fill("000000");
  await page.getByRole("button", { name: "Confirmar" }).click();

  await expect(alerts(page)).toHaveText("Código inválido.");
  // Retyping a code is reasonable; retyping the password is not, so the form
  // stays on the second step with the box emptied.
  await expect(code).toHaveValue("");
});

test("an unauthenticated visit to a protected screen arrives at the login form", async ({
  page,
  api,
}) => {
  await api.refuse("**/api/auth/me", 401, "Sessão ausente.");

  await page.goto("/upload/");

  await expect(page).toHaveURL("/login/");
  await expect(page.getByLabel("Usuário")).toBeVisible();
});
