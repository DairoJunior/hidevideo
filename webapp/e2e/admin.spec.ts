/**
 * The operator panel, and who is allowed to see it.
 *
 * Worth being exact about what is being tested, because it is easy to read this
 * file as a test of access control and it is not one. The API refuses every
 * route behind this screen to a non-admin with a 403, reading the role off the
 * account on each request — that is the control, it is tested in Go, and it
 * holds whatever this bundle renders. What the browser can check is the other
 * half: that a regular user is not shown a page whose every request would fail,
 * and that the two guards this screen puts in front of a destructive action —
 * a typed word, and an enrolled second factor — are really in front of it
 * rather than decoration around it.
 */

import { ANALYST, MODELS, OPERATOR, QUEUE, test, expect } from "./support/api";
import { alerts } from "./support/screen";

/** The one release in the fixture that is not already live. */
const CANDIDATE = MODELS.releases[1];

test("a regular account is refused the panel, and nothing behind it is asked for", async ({
  page,
  api,
}) => {
  await api.json("**/api/auth/me", { user: ANALYST });

  await page.goto("/admin/");

  await expect(alerts(page)).toHaveText("Esta área é restrita a administradores.");
  /*
   * The refusal is only worth something if it happened before the network did.
   * The API would answer all three of these with a 403, so a screen that asked
   * anyway would work — and would put three failed requests and a half-rendered
   * panel in front of somebody who is simply not an operator.
   */
  expect(api.callsTo("/api/admin/")).toHaveLength(0);
  expect(api.callsTo("/api/auth/users")).toHaveLength(0);
});

test("a signed-out visitor is told to sign in rather than told they are not allowed", async ({
  page,
  api,
}) => {
  await api.refuse("**/api/auth/me", 401, "Sessão ausente.");

  await page.goto("/admin/");

  // Two different sentences on purpose: one of them names a step to take and
  // the other does not, and telling a signed-out operator they lack the role
  // sends them looking for the wrong problem.
  await expect(page.getByText("Entre para continuar.")).toBeVisible();
});

test("the queue, the releases and the accounts all arrive", async ({ page }) => {
  await page.goto("/admin/");

  // Three independent reads, fetched in parallel, and the panel is only honest
  // if all three landed — a section stuck on "Carregando…" is how a failed read
  // looks here.
  await expect(page.getByRole("heading", { name: "Fila", exact: true })).toBeVisible();
  await expect(page.getByText("Sem despacho")).toBeVisible();
  await expect(page.getByRole("cell", { name: String(QUEUE.queued_jobs) }).first()).toBeVisible();

  await expect(page.getByRole("cell", { name: MODELS.releases[0]?.release ?? "" })).toBeVisible();
  await expect(page.getByRole("cell", { name: OPERATOR.username })).toBeVisible();
  await expect(page.getByRole("cell", { name: ANALYST.username })).toBeVisible();
});

test("an admin with no second factor cannot change which release the workers run", async ({
  page,
  api,
}) => {
  await api.json("**/api/auth/me", { user: { ...OPERATOR, totp_enabled: false } });

  await page.goto("/admin/");

  // Said before the buttons are reached rather than discovered from a 403: the
  // API requires the factor either way, and a refusal after the click teaches
  // the same thing at a worse moment.
  await expect(
    page.getByText("Ative o segundo fator na sua conta para poder promover ou reverter"),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Promover" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Reverter" })).toBeDisabled();
});

test("a release is not promoted unless the word is actually typed", async ({ page, api }) => {
  await page.goto("/admin/");

  // Playwright dismisses a dialog nobody handled, which is the same thing as
  // somebody pressing Escape — the case that has to send nothing.
  await page.getByRole("button", { name: "Promover" }).click();

  await expect(page.getByRole("heading", { name: "Releases de modelo" })).toBeVisible();
  expect(api.callsTo("/api/admin/models/promote")).toHaveLength(0);
});

test("the typed word travels with the request that changes the release", async ({ page, api }) => {
  /*
   * The word is asked for here and sent, rather than filled in by the client,
   * because the API requires it and a client that answered its own confirmation
   * would turn a deliberate gesture into a single click. A window.confirm would
   * have been the same mistake in a nicer shape.
   */
  page.on("dialog", (dialog) => void dialog.accept("PROMOVER"));

  await page.goto("/admin/");
  await page.getByRole("button", { name: "Promover" }).click();

  await expect
    .poll(() => api.callsTo("/api/admin/models/promote").length)
    .toBeGreaterThan(0);
  const [asked] = api.callsTo("/api/admin/models/promote");
  expect(asked?.body).toEqual({ release_id: CANDIDATE?.id, confirmation: "PROMOVER" });
});

test("a wrong word is refused by the screen rather than sent to be refused", async ({
  page,
  api,
}) => {
  page.on("dialog", (dialog) => void dialog.accept("promover"));

  await page.goto("/admin/");
  await page.getByRole("button", { name: "Promover" }).click();

  // Case-sensitive, like the API. Sending it to find out would be spending a
  // round trip to learn something already known here.
  await expect(page.getByRole("heading", { name: "Releases de modelo" })).toBeVisible();
  expect(api.callsTo("/api/admin/models/promote")).toHaveLength(0);
});

test("an admin's grants are stated, not offered as checkboxes", async ({ page }) => {
  await page.goto("/admin/");

  const operatorRow = page.getByRole("row").filter({ hasText: OPERATOR.username });
  // An admin's effective grants are complete whatever is stored on the row, so
  // checkboxes here would be a control that changes nothing observable.
  await expect(operatorRow.getByText("todos")).toBeVisible();
  await expect(operatorRow.locator('input[type="checkbox"]')).toHaveCount(0);
});

test("granting a module to a regular account sends the whole new set", async ({ page, api }) => {
  await page.goto("/admin/");

  const analystRow = page.getByRole("row").filter({ hasText: ANALYST.username });
  await expect(analystRow.getByLabel("video 1")).toBeChecked();
  await expect(analystRow.getByLabel("video 2")).not.toBeChecked();

  // `click`, not `check`. The checkbox is controlled by the fetched list, so
  // the click does not set it — the round trip does, and `check` verifies the
  // new state the instant it has clicked, before any of that has happened.
  // Asserting afterwards is the same check with the wait Playwright retries.
  await analystRow.getByLabel("video 2").click();
  await expect(analystRow.getByLabel("video 2")).toBeChecked();

  await expect.poll(() => api.callsTo("/modules").length).toBeGreaterThan(0);
  const [granted] = api.callsTo("/modules");
  // The whole set rather than a delta: the route replaces the grants, so a
  // client sending only the change would silently revoke everything else.
  expect(granted?.method).toBe("PATCH");
  expect(granted?.body).toEqual({
    allowed_modules: [...ANALYST.allowed_modules, "hide_video_2"],
  });
});

test("an admin is not offered the button that deletes their own account", async ({ page }) => {
  await page.goto("/admin/");

  // The API refuses this too — an operator deleting themselves would lock the
  // panel behind an account that no longer exists — but there is no reason to
  // render the button and find out.
  const operatorRow = page.getByRole("row").filter({ hasText: OPERATOR.username });
  await expect(operatorRow.getByRole("button", { name: "Remover" })).toHaveCount(0);

  const analystRow = page.getByRole("row").filter({ hasText: ANALYST.username });
  await expect(analystRow.getByRole("button", { name: "Remover" })).toBeVisible();
});

test("a new account is created with nothing granted", async ({ page, api }) => {
  await page.goto("/admin/");

  const create = page.getByRole("button", { name: "Criar" });
  // Nothing to create yet, and the button says so rather than sending a request
  // that would come back 422.
  await expect(create).toBeDisabled();

  await page.getByLabel("Usuário", { exact: true }).fill("novata");
  await page.getByLabel("Senha", { exact: true }).fill("uma-senha-longa");
  await create.click();

  await expect.poll(() => api.callsTo("/api/auth/users").length).toBeGreaterThan(0);
  const [created] = api.callsTo("/api/auth/users").filter((call) => call.method === "POST");
  // Modules are a deliberate second step, in the row above: an account that is
  // created with grants is one somebody has to remember to review.
  expect(created?.body).toEqual({
    username: "novata",
    password: "uma-senha-longa",
    role: "user",
    allowed_modules: [],
  });

  // And the panel shows it, which is the half a request assertion cannot cover:
  // `act()` re-reads the list after every write, so a row that does not appear
  // here means the screen is displaying something the server has moved past.
  const createdRow = page.getByRole("row").filter({ hasText: "novata" });
  await expect(createdRow).toBeVisible();
  await expect(createdRow.getByLabel("video 1")).not.toBeChecked();
});

test("the door to the old interface leaves the app instead of routing inside it", async ({
  page,
}) => {
  await page.goto("/admin/");

  const door = page.getByRole("link", { name: "Abrir a interface antiga" });
  await expect(door).toHaveAttribute("href", "/legacy/");
  // A plain anchor, because /legacy/ is another application and not part of
  // this export — the client router would resolve it inside the bundle and
  // land on the 404 page instead of leaving. And `noopener` because the old app
  // shares this origin, which is exactly what would let it reach back through
  // `window.opener` and drive this window.
  await expect(door).toHaveAttribute("target", "_blank");
  await expect(door).toHaveAttribute("rel", "noopener");
});
