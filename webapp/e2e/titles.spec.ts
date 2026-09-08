/**
 * Every screen names itself in the tab.
 *
 * There is no `metadata` export anywhere in this app and there cannot be one:
 * every page is a client component, `output: "export"` means no server, and
 * Next's metadata needs a server component to run in. What puts a title on
 * each route is a `<title>` rendered inside the component, which React hoists
 * into the head at runtime — so the prerendered HTML in `out/` still carries
 * the layout's "HideVideo" and only the browser ever sees the real one.
 *
 * That is exactly why this file exists. The mechanism is invisible to every
 * other check: `tsc` sees a valid element, the build succeeds, the static HTML
 * looks unchanged, and a refactor that moves a page to a server component or
 * drops the element takes all seven titles down without failing anything. The
 * only place the behaviour is observable is a real browser, after hydration.
 *
 * The job screen gets more than a name. It is the screen someone leaves open
 * for minutes while a worker runs, in a tab among other tabs, so its title
 * carries the state — and the percentage in it is the only part of this
 * interface a person can read without coming back to the page.
 */

import { MULTIPART_STARTED, QUEUED, failed, finished, jobResults, processing, test, expect } from "./support/api";

const JOB = QUEUED.job_id;
const UPLOAD = MULTIPART_STARTED.upload_id;

/**
 * The specific half comes first because a narrow tab is cut from the right:
 * "Painel Admin · Hi…" still says where you are, "HideVideo · Pai…" does not.
 */
const ROUTES: [path: string, title: string][] = [
  ["/", "Seus processamentos · HideVideo"],
  ["/upload/", "Enviar mídia · HideVideo"],
  ["/process/", "Configurar processamento · HideVideo"],
  ["/admin/", "Painel Admin · HideVideo"],
  ["/login/", "Entrar · HideVideo"],
  ["/desktop/authorize/", "Autorizar aplicativo · HideVideo"],
];

for (const [path, title] of ROUTES) {
  test(`${path} names itself in the tab`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveTitle(title);
  });
}

/**
 * No id in the URL is not an error state, so the tab keeps the plain name of
 * the screen rather than announcing a failure the person has not hit.
 */
test("the job screen without an id keeps the plain name", async ({ page }) => {
  await page.goto("/job/");
  await expect(page).toHaveTitle("Processamento · HideVideo");
});

test("a running job puts its percentage in the tab", async ({ page, api }) => {
  // The same frame repeatedly, like job.spec.ts: the poll ticks once a second
  // and a single frame would leave the assertion racing a number that has
  // already moved on.
  await api.json("**/api/status/*", processing(JOB, 12, 36));

  await page.goto(`/job/?id=${JOB}&upload=${UPLOAD}`);

  await expect(page).toHaveTitle("12% · Processando · HideVideo");
});

/**
 * A job that has not started has no percentage to put anywhere. "0%" in a tab
 * reads as stuck, which is the same reason the bar on this screen stays
 * indeterminate until there is something to measure.
 */
test("a queued job says so instead of showing zero", async ({ page, api }) => {
  await api.json("**/api/status/*", { ...processing(JOB, 0, 0), status: "queued" });

  await page.goto(`/job/?id=${JOB}&upload=${UPLOAD}`);

  await expect(page).toHaveTitle("Na fila · HideVideo");
});

test("a finished job says so", async ({ page, api }) => {
  await api.json("**/api/status/*", finished(JOB));
  await api.json("**/api/results/*", jobResults(JOB, false));

  await page.goto(`/job/?id=${JOB}&upload=${UPLOAD}`);

  await expect(page).toHaveTitle("Concluído · HideVideo");
});

test("a failed job says so, in the tab as well as on the page", async ({ page, api }) => {
  await api.json("**/api/status/*", failed(JOB, "O worker ficou sem memória."));
  await api.json("**/api/results/*", { ...jobResults(JOB, false), status: "failed" });

  await page.goto(`/job/?id=${JOB}&upload=${UPLOAD}`);

  await expect(page).toHaveTitle("Falhou · HideVideo");
});
