/**
 * The configure screen, which renders a form it was handed.
 *
 * Nothing about this form is written into the app: `/api/config-schema` decides
 * which modules an account may configure, what each control is called and what
 * its default is, and the client renders what it is told. That is the mechanism
 * keeping real model and technique names out of the bundle at all, so "the
 * client renders an arbitrary document correctly" is not a convenience here —
 * it is the product requirement. A browser is the only place to check it: the
 * conditional fields, the collapsed group and the values that reach
 * `/api/process` are all decided by the DOM.
 */

import type { Page } from "@playwright/test";
import { FORM, MULTIPART_STARTED, QUEUED, test, expect } from "./support/api";
import { alerts } from "./support/screen";

/** The screen is reached with an upload already in hand, as the flow arranges. */
const WITH_UPLOAD = `/process/?upload=${MULTIPART_STARTED.upload_id}`;

/**
 * Open the screen and walk to step 03, where the form is.
 *
 * The screen is two steps now — pick a module and a route, then configure it —
 * so every test about the form has to get past the first one. Written once
 * here rather than repeated, and it asserts the step it landed on so a spec
 * that silently stayed on step 02 fails here rather than three lines later
 * against a control that was never rendered.
 */
async function configureStep(page: Page): Promise<void> {
  await page.goto(WITH_UPLOAD);
  await page.getByRole("button", { name: "Continuar" }).click();
  await expect(page.getByRole("heading", { name: "Onde vai publicar?" })).toBeVisible();
}

test("the form is the one the server described, down to the units", async ({ page }) => {
  await page.goto(WITH_UPLOAD);

  // Step 02 offers the module by the name the document gave it.
  const module = FORM.modules[0];
  await expect(page.getByRole("button", { name: module?.name ?? "", exact: false })).toBeVisible();

  await configureStep(page);

  // A step of 1/255 is shown as "4/255" rather than 0.0157, and the rule comes
  // from the step the server sent — not from the field's name, which this
  // bundle is not allowed to know. Twice over: once on the slider's own label
  // and once in the preset panel, which reads the value back rather than
  // repeating a written-out copy of it.
  await expect(page.getByText("4/255").first()).toBeVisible();

  // The upload arrived in the URL, so the screen is reloadable and the previous
  // one had nothing to stash. It is not offered as a box when it is already
  // known — the box is the fallback for arriving without one.
  await expect(page.getByLabel("Arquivo enviado")).toHaveCount(0);
});

test("a conditional field appears only once its condition is met", async ({ page }) => {
  await configureStep(page);

  const weight = page.getByLabel("Peso do reforço");
  await expect(weight).toHaveCount(0);

  await page.getByLabel("Reforçar o resultado").check();
  await expect(weight).toBeVisible();

  await page.getByLabel("Reforçar o resultado").uncheck();
  await expect(weight).toHaveCount(0);
});

test("an advanced group starts collapsed and opens", async ({ page }) => {
  await configureStep(page);

  const note = page.getByLabel("Observação");
  await expect(note).toBeHidden();

  await page.getByText("Avançado").click();
  await expect(note).toBeVisible();
});

test("a field that is not on screen is not submitted", async ({ page, api }) => {
  await configureStep(page);
  await page.getByRole("button", { name: "Processar", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Processamento na fila" })).toBeVisible();
  await expect(page.getByText(QUEUED.job_id)).toBeVisible();

  /*
   * The conditional weight is absent, and that is the assertion. A weight
   * belonging to something switched off is not a value anybody chose, and the
   * stored config is what a result is later explained by — so sending it would
   * record a configuration the form never showed.
   */
  const [submitted] = api.callsTo("/api/process");
  expect(submitted?.body).toEqual({
    intensidade: 4 / 255,
    reforcar: false,
    observacao: "",
    video_id: MULTIPART_STARTED.upload_id,
    hide_mode: FORM.modules[0]?.id,
    execution_route: "auto",
  });
});

test("switching the condition on puts its field into the submission", async ({ page, api }) => {
  await configureStep(page);
  await page.getByLabel("Reforçar o resultado").check();
  await page.getByRole("button", { name: "Processar", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Processamento na fila" })).toBeVisible();

  const [submitted] = api.callsTo("/api/process");
  expect(submitted?.body).toMatchObject({ reforcar: true, reforco_peso: 0.5 });
});

test("a route the policy refuses is explained, and cannot be submitted", async ({ page, api }) => {
  await page.goto(WITH_UPLOAD);

  // The 409 both `/api/runtime/recommend` and `/api/process` answer with: a
  // sentence, and every requirement the local profile failed. Declared before
  // the radio is touched so the refusal is the answer to that question.
  await api.refuse("**/api/runtime/recommend", 409, {
    message: "Este módulo não pode rodar neste computador.",
    decision: {
      policy_version: 4,
      requested_route: "local",
      selected_route: "unavailable",
      local_supported: false,
      reasons: [
        "Nenhum acelerador compatível foi declarado por este cliente.",
        "FFmpeg não foi declarado por este cliente.",
      ],
    },
  });

  await page.getByRole("button", { name: "Este computador", exact: false }).click();

  // The refusal is answered on the step that asked the question.
  const refusal = alerts(page);
  await expect(refusal).toContainText("Este módulo não pode rodar neste computador.");
  // A list rather than one joined sentence: each reason is a separate
  // requirement and run together they read as a complaint nobody finishes.
  await expect(refusal.getByRole("listitem")).toHaveCount(2);

  // And it still stands one step later, where the submit button is. Disabled
  // because the same policy answers `/api/process`, so the request would be
  // refused again — and nothing was sent to find that out.
  await page.getByRole("button", { name: "Continuar" }).click();
  await expect(page.getByRole("button", { name: "Processar", exact: true })).toBeDisabled();
  expect(api.callsTo("/api/process")).toHaveLength(0);
});

test("a module with no grants at all says so instead of showing an empty form", async ({
  page,
  api,
}) => {
  await api.json("**/api/config-schema", { ...FORM, modules: [] });

  await page.goto("/process/");

  await expect(page.getByText("Nenhum módulo liberado para esta conta.")).toBeVisible();
});

test("a schema this client does not know how to render is refused rather than guessed at", async ({
  page,
  api,
}) => {
  // The document decides what is sent to `/api/process`, so rendering a shape
  // this code does not understand risks submitting a job configured
  // differently from what was on screen.
  await api.json("**/api/config-schema", { ...FORM, version: "99" });

  await page.goto("/process/");

  await expect(alerts(page)).toContainText("não conhece o formulário do servidor");
});
