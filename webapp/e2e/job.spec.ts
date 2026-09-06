/**
 * Watching a job, and what is on screen once it stops.
 *
 * This screen is the one place the app has to be right about *waiting*. A job
 * runs for tens of minutes, the person watching has nothing to do, and every
 * decision here is about not lying to them: an indeterminate bar while nothing
 * has started, the transport named because polling really is slower, and a
 * result that only appears once there is one.
 *
 * Mostly the polling rung. `support/api.ts` takes `EventSource` and `WebSocket`
 * away before any page script runs, because route interception can answer a
 * request but cannot hold a response open — an intercepted event stream
 * arrives complete and closed, which is not what a stream is. So the demotion
 * path down to polling is what these tests drive.
 *
 * One test below puts a WebSocket back, as a stub that fails. That covers the
 * hand-over from the socket rung, which failing is all it takes to reach. A
 * socket or an event stream that *works* still needs a server that can keep a
 * connection open, which is an integration test against a real control plane
 * rather than anything this suite can be.
 */

import {
  MULTIPART_STARTED,
  QUEUED,
  failed,
  finished,
  jobResults,
  processing,
  test,
  expect,
} from "./support/api";
import { alerts } from "./support/screen";

const JOB = QUEUED.job_id;
const UPLOAD = MULTIPART_STARTED.upload_id;

/** Both ids in the URL, which is how the configure screen hands off. */
const WATCHING = `/job/?id=${JOB}&upload=${UPLOAD}`;

test("a running job shows a measured bar, and the transport carrying it", async ({
  page,
  api,
}) => {
  // The same frame three times, then the end. Repeated on purpose: the poll
  // ticks once a second, and a single frame would leave the assertions racing a
  // percentage that has already moved on.
  await api.sequence("**/api/status/*", [
    processing(JOB, 12, 36),
    processing(JOB, 12, 36),
    finished(JOB),
  ]);

  await page.goto(WATCHING);

  await expect(page.getByText("Processando", { exact: true })).toBeVisible();
  // Measured, unlike the queued state below: there is a real percentage, and an
  // indeterminate bar would be throwing away the one thing the worker reported.
  await expect(page.locator("progress.hv-bar")).toHaveAttribute("value", "12");
  await expect(page.getByText("Quadro 36 de 300")).toBeVisible();
  // Named because the three transports are not equivalent — polling updates
  // once a second and only after a round trip, so a bar that looks stuck here
  // may not be.
  await expect(page.getByText("consulta periódica")).toBeVisible();

  await expect(page.getByRole("heading", { name: "Comparação: humano vs. IA" })).toBeVisible();
});

/**
 * The rung above polling, driven for the first time.
 *
 * This file's header says the two stream transports are not covered, and that
 * stays true of the event stream — it needs a server that can hold a response
 * open. A WebSocket that *fails* is different: failing is all this rung has to
 * do to hand over, and a stub can fail exactly the way a real socket does,
 * `onerror` and then `onclose`, which the specification requires in that pair.
 *
 * What this pins is the hand-over: a job watched through a socket that never
 * connects still runs to completion on the rung below. What it does not pin is
 * the teardown that pair used to leave behind — both handlers ran, so the
 * ladder demoted twice and the first poll loop's timer was overwritten rather
 * than cleared. That orphan is invisible from here and the honest reason is
 * worth writing down: `stopped` is shared by every loop, so the leaked timer
 * ticks and returns without asking for anything. It was a wasted timer and one
 * duplicate request, not the runaway poll it first looked like.
 */
test("a job watched through a socket that fails still finishes on the rung below", async ({
  page,
  api,
}) => {
  await api.sequence("**/api/status/*", [
    processing(JOB, 12, 36),
    processing(JOB, 12, 36),
    finished(JOB),
  ]);

  // Put a WebSocket back over the fixture's `undefined`. EventSource stays
  // gone, so the ladder reaches this rung rather than starting below it.
  await page.addInitScript(() => {
    class FailingSocket {
      onerror: ((event: unknown) => void) | null = null;
      onclose: ((event: unknown) => void) | null = null;
      onmessage: ((event: unknown) => void) | null = null;
      constructor() {
        setTimeout(() => {
          this.onerror?.({});
          this.onclose?.({});
        }, 0);
      }
      close(): void {}
    }
    Object.defineProperty(window, "WebSocket", { value: FailingSocket, configurable: true });
  });

  await page.goto(WATCHING);

  await expect(page.getByText("Processando", { exact: true })).toBeVisible();
  // Named as polling, which is the assertion that the demotion happened rather
  // than the socket having quietly worked.
  await expect(page.getByText("consulta periódica")).toBeVisible();
  await expect(page.getByText("Concluído", { exact: true })).toBeVisible();
});

test("a job that has not started yet gets an indeterminate bar, not one at zero", async ({
  page,
  api,
}) => {
  await api.sequence("**/api/status/*", [
    { ...processing(JOB, 0, 0), status: "queued" },
    finished(JOB),
  ]);

  await page.goto(WATCHING);

  await expect(page.getByText("Na fila", { exact: true })).toBeVisible();
  // `value` absent is how a native <progress> says "no measurable length". A
  // bar at zero would say "stuck", which is a different and untrue thing.
  await expect(page.locator("progress.hv-bar")).not.toHaveAttribute("value");
});

test("the comparison shows both files, and falls back when one will not play", async ({
  page,
}) => {
  await page.goto(WATCHING);

  const comparison = page.locator(".panel-grid");
  await expect(comparison.getByText("O que foi enviado")).toBeVisible();
  await expect(comparison.getByText("O que a IA vai ver")).toBeVisible();

  /*
   * Both previews became <img>. The URL is a redirect to the bucket, so its
   * content type is not knowable until it has been followed and the job's own
   * record does not say whether it produced a still or a video — so the screen
   * starts with a <video> and falls back on its error event. The fixture serves
   * an SVG, which is exactly the case that has to fall back, and a <video> that
   * quietly holds an image is the failure this covers.
   */
  await expect(comparison.locator("img.preview")).toHaveCount(2);
  await expect(comparison.locator("img.preview").first()).toHaveAttribute(
    "src",
    `/api/video/original/${UPLOAD}`,
  );
});

test("the download is a link the browser follows, and nothing fetches it", async ({
  page,
  api,
}) => {
  await page.goto(WATCHING);

  const download = page.getByRole("link", { name: "Baixar", exact: true });
  await expect(download).toHaveAttribute("href", `/api/export/${JOB}`);

  /*
   * The invariant, and the reason it is a link at all: the download is a
   * navigation the browser follows to the bucket, and the filename rides inside
   * the signed URL because a redirect cannot set a header. A fetch would land
   * the bytes in this page instead — and would have been read here as a request
   * nobody made.
   */
  expect(api.callsTo("/api/export/")).toHaveLength(0);
});

test("a job watched without its upload shows the result alone, and says why", async ({
  page,
}) => {
  // The state somebody reaches by keeping a link to the job and losing the
  // upload it ran on. /api/status does not report which upload a job used, so
  // there is nothing for the screen to recover.
  await page.goto(`/job/?id=${JOB}`);

  await expect(page.getByRole("heading", { name: "Comparação: humano vs. IA" })).toBeVisible();
  await expect(page.locator(".panel-grid img.preview")).toHaveCount(1);
  await expect(page.getByText("O arquivo original não foi informado")).toBeVisible();
});

test("another resolution is prepared before it can be downloaded", async ({ page, api }) => {
  await page.goto(WATCHING);
  await expect(page.getByRole("heading", { name: "Outra resolução" })).toBeVisible();

  /*
   * Nothing has been asked for yet, and that is the assertion. Producing the
   * file starts a worker container, so the request that starts one is a POST
   * made on a click — a GET link that did it could be billed to the account by
   * a prefetch, a link preview or a browser retry.
   */
  expect(api.callsTo("/rescale")).toHaveLength(0);
  await expect(page.getByRole("link", { name: /^Baixar 1920x1080$/ })).toHaveCount(0);

  await page.getByRole("button", { name: "Preparar" }).click();

  const [asked] = api.callsTo("/rescale");
  expect(asked?.method).toBe("POST");
  expect(asked?.body).toEqual({ resolution: "1920x1080" });

  // Only now, and pointing at the ordinary export route — which by this point
  // has bytes to redirect to.
  await expect(page.getByRole("link", { name: "Baixar 1920x1080" })).toHaveAttribute(
    "href",
    `/api/export/${JOB}?resolution=1920x1080`,
  );
});

test("changing the size withdraws the link for the one that was prepared", async ({ page }) => {
  await page.goto(WATCHING);

  await page.getByRole("button", { name: "Preparar" }).click();
  await expect(page.getByRole("link", { name: "Baixar 1920x1080" })).toBeVisible();

  await page.getByText("1280x720").click();

  // The prepared file is for the size that was prepared; keeping the link
  // across a change would hand out the wrong one under the new label.
  await expect(page.getByRole("link", { name: /^Baixar / })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Preparar" })).toBeVisible();
});

test("an image result is not offered a resolution it cannot have", async ({ page, api }) => {
  // The API refuses a rescale for a still, so offering the control would be
  // offering a button that answers 4xx.
  await api.json("**/api/results/*", jobResults(JOB, true));

  await page.goto(WATCHING);

  await expect(page.getByRole("heading", { name: "Comparação: humano vs. IA" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Outra resolução" })).toHaveCount(0);
});

test("a failed job shows the worker's reason instead of a result", async ({ page, api }) => {
  const reason = "O vídeo não pôde ser decodificado até o fim.";
  await api.json("**/api/status/*", failed(JOB, reason));
  await api.json("**/api/results/*", { ...jobResults(JOB, false), status: "failed" });

  await page.goto(WATCHING);

  await expect(alerts(page)).toHaveText(reason);
  // No comparison and no download: there is nothing to compare or download,
  // and offering either would be a link to a 404.
  await expect(page.getByRole("heading", { name: "Resultado" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Baixar", exact: true })).toHaveCount(0);
});
