/**
 * The history screen, which is what "signed in" now lands on.
 *
 * It replaced a module picker built from a hardcoded list. What is worth
 * testing about the replacement is that it reports the account's own work
 * truthfully: the three shapes a row can have — finished, still running, and
 * media that has aged out — read differently, and the expired one keeps the
 * only action that still means anything.
 */

import { JOB_HISTORY, OPERATOR, test, expect } from "./support/api";

test("the history lists the account's jobs with their state", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Seus processamentos" })).toBeVisible();

  for (const job of JOB_HISTORY.jobs) {
    await expect(page.getByText(job.filename)).toBeVisible();
  }

  // The words, not only the colours: a row's state has to survive being read.
  await expect(page.getByText("Processando", { exact: true })).toBeVisible();
  await expect(page.getByText("Concluído", { exact: true }).first()).toBeVisible();
});

test("the stat row comes from the server's own count, not from the page", async ({ page }) => {
  await page.goto("/");

  // Counted in the database across every job, not derived from the rows on
  // screen — a page of 25 would otherwise report the month as 25.
  const active = page.locator(".card", { hasText: "Em andamento" });
  await expect(active.locator(".stat-value")).toHaveText(String(JOB_HISTORY.counts.active));

  const month = page.locator(".card", { hasText: "Este mês" });
  await expect(month.locator(".stat-value")).toHaveText(String(JOB_HISTORY.counts.this_month));

  // Módulos is the account's grants, which the session already carries.
  const modules = page.locator(".card", { hasText: "Módulos" });
  await expect(modules.locator(".stat-value")).toHaveText(String(OPERATOR.allowed_modules.length));
});

test("an expired job keeps its parameters and says so", async ({ page }) => {
  await page.goto("/");

  const expired = page.locator(".hv-row[data-expired='true']");
  await expect(expired).toHaveCount(1);
  await expect(expired).toContainText("Arquivos removidos após 24 h");

  // The media is gone; the configuration is not, so the one action that still
  // works is offered rather than a dead download.
  await expired.getByRole("button", { name: "Reprocessar com o mesmo preset" }).click();
  await expect(page).toHaveURL(/\/process\/\?from=job-2b8d44/);
});

test("opening a row goes to that job", async ({ page }) => {
  await page.goto("/");

  await page.getByRole("button", { name: /campanha-verao-v3\.mp4/ }).click();

  await expect(page).toHaveURL(/\/job\/\?id=job-4c81f0/);
});

test("an account with no history is told how to start one", async ({ page, api }) => {
  await api.json("**/api/jobs*", { jobs: [], counts: { total: 0, active: 0, this_month: 0 } });

  await page.goto("/");

  await expect(page.getByText("Você ainda não processou nenhum arquivo.")).toBeVisible();
  await page.getByRole("button", { name: "Enviar o primeiro arquivo" }).click();
  await expect(page).toHaveURL("/upload/");
});

test("a history that will not load says so rather than looking empty", async ({ page, api }) => {
  await api.refuse("**/api/jobs*", 500, "Falha ao consultar os trabalhos.");

  await page.goto("/");

  await expect(page.getByText("Não foi possível carregar seus processamentos.")).toBeVisible();
});

test("a history longer than a page can be walked to the end", async ({ page, api }) => {
  const [first, second, third] = JOB_HISTORY.jobs;
  // Three rows over two pages, and a total that says so. The button has to read
  // the total from the server rather than guessing from the page it was handed.
  await api.json("**/api/jobs*", {
    jobs: [first, second],
    counts: { total: 3, active: 1, this_month: 2 },
  });

  await page.goto("/");
  await expect(page.locator(".hv-row")).toHaveCount(2);

  const more = page.getByRole("button", { name: /Carregar mais/ });
  await expect(more).toContainText("1 restantes");

  await api.json("**/api/jobs*", {
    jobs: [third],
    counts: { total: 3, active: 1, this_month: 2 },
  });
  await more.click();

  // Appended, not replaced: the first page is still there.
  await expect(page.locator(".hv-row")).toHaveCount(3);
  await expect(page.getByText(first!.filename)).toBeVisible();
  await expect(page.getByText(third!.filename)).toBeVisible();
  // Nothing left to ask for, so the button goes.
  await expect(more).toHaveCount(0);
});

test("a complete history is not offered a button that would do nothing", async ({ page }) => {
  await page.goto("/");

  // The fixture returns every job it counts.
  await expect(page.getByRole("button", { name: /Carregar mais/ })).toHaveCount(0);
});
