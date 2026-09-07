/**
 * Every screen opens in a real browser and becomes interactive.
 *
 * The dumbest test in the suite and the reason it was written. A missing
 * `mime.types` at the edge once served the bundle as `application/octet-stream`;
 * the browser refused to execute it, every screen rendered its loading shell and
 * stopped there, and CI stayed green because CI was reading status codes. So
 * each assertion below is deliberately for something that *only exists after
 * hydration*: the export prerenders "Carregando…" for these screens, so the
 * heading appearing at all is proof that the JavaScript ran.
 *
 * The strict fixture does the rest — a console error, an uncaught exception or
 * a Content-Security-Policy refusal fails the test whether or not this file
 * asserted anything about it.
 */

import { test, expect } from "./support/api";

/**
 * Each screen, and something on it that the static HTML does not contain.
 *
 * `/job/` and `/desktop/authorize/` are opened without their query strings on
 * purpose: both have a "you did not tell me what to act on" state, and it is a
 * state a person reaches by bookmarking the page, so it is worth knowing it
 * renders rather than throwing.
 */
const SCREENS: { path: string; heading: string; onlyAfterHydration: string }[] = [
  { path: "/", heading: "Olá, operadora.", onlyAfterHydration: "Seus processamentos" },
  {
    path: "/upload/",
    heading: "Envie a mídia",
    onlyAfterHydration: "Escolha um arquivo ou arraste-o para cá",
  },
  {
    path: "/process/",
    heading: "O que humanos veem vs. o que a IA vê",
    onlyAfterHydration: "Proteção de vídeo",
  },
  {
    path: "/job/",
    heading: "Aplicando a proteção",
    onlyAfterHydration: "Este endereço não diz qual processamento acompanhar",
  },
  { path: "/admin/", heading: "Painel Admin", onlyAfterHydration: "Fila" },
  {
    path: "/desktop/authorize/",
    heading: "Autorizar aplicativo",
    onlyAfterHydration: "Este endereço está incompleto",
  },
];

for (const screen of SCREENS) {
  test(`${screen.path} renders and hydrates in a browser`, async ({ page }) => {
    await page.goto(screen.path);

    await expect(page.getByRole("heading", { name: screen.heading })).toBeVisible();
    await expect(page.getByText(screen.onlyAfterHydration).first()).toBeVisible();
  });
}

/**
 * The login screen prerenders its whole form, so there is nothing on it that
 * proves hydration by being present. `login.spec.ts` proves it by submitting;
 * what this adds is that the form is reachable and the browser stayed quiet
 * while it loaded, which is the half that the mime.types incident broke.
 */
test("/login/ renders its form", async ({ page }) => {
  await page.goto("/login/");

  await expect(page.getByLabel("Usuário")).toBeVisible();
  await expect(page.getByLabel("Senha")).toBeVisible();
  await expect(page.getByRole("button", { name: "Entrar" })).toBeEnabled();
});
