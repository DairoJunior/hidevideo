/**
 * Sending a file.
 *
 * The part worth driving in a real browser is the end of the wait. Completing a
 * direct upload only assembles the object — a worker opens it afterwards — so
 * the bytes are all sent while the file is still unusable, and the screen has to
 * say so. A bar sitting at 100% with no explanation is how somebody decides the
 * app is broken and reloads, which is exactly when the resume state matters and
 * exactly the moment no unit test can see.
 */

import {
  MULTIPART_AVAILABLE,
  MULTIPART_STARTED,
  RESUMABLE_DONE,
  READY,
  test,
  expect,
} from "./support/api";
import { alerts } from "./support/screen";

/** A file small enough to be one part, named so the extension check passes. */
const SAMPLE = { name: "amostra.mp4", mimeType: "video/mp4", buffer: Buffer.alloc(1024) };

test("a dropped file is taken by the drop zone", async ({ page }) => {
  await page.goto("/upload/");

  // A real `drop` event with a real DataTransfer, because that is the path a
  // person takes and it is wired separately from the file input: `setInputFiles`
  // below exercises the label and the input, and would pass with `onDrop`
  // deleted.
  const dropped = await page.evaluateHandle(() => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(1024)], "arrastado.mp4", { type: "video/mp4" }));
    return transfer;
  });
  await page.locator(".drop").dispatchEvent("drop", { dataTransfer: dropped });

  await expect(page.getByText("arrastado.mp4")).toBeVisible();
});

test("a file the pipeline cannot read is refused before any of it is sent", async ({
  page,
  api,
}) => {
  await page.goto("/upload/");

  await page.setInputFiles("#file", {
    name: "planilha.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("a,b\n1,2\n"),
  });

  await expect(alerts(page)).toContainText("Formato não suportado");
  // The refusal is only worth anything if it happened before the network did.
  expect(api.callsTo("/api/multipart")).toHaveLength(0);
});

test("the file is ready as soon as the bytes land, and the facts arrive later", async ({
  page,
  api,
}) => {
  /*
   * Not yet, not yet, then a verdict. The point of the two refusals is that
   * the screen must be fully usable across them: waiting for the verdict is
   * what used to make an upload depend on a worker pool, and with none
   * deployed every upload failed five minutes after succeeding.
   *
   * Declared against this upload's own id, not the wildcard for every multipart
   * path: that one also covers the request that opens the upload, and would
   * answer a status view to it.
   */
  await api.sequence(`**/api/multipart/${MULTIPART_STARTED.upload_id}`, [
    { ...MULTIPART_STARTED, state: "uploaded_unverified" },
    { ...MULTIPART_STARTED, state: "uploaded_unverified" },
    MULTIPART_AVAILABLE,
  ]);

  await page.goto("/upload/");
  await page.setInputFiles("#file", SAMPLE);
  await page.getByRole("button", { name: "Enviar", exact: true }).click();

  // Ready immediately, with no verdict in hand: the id is on screen and the
  // next step is reachable.
  await expect(page.getByRole("heading", { name: "Arquivo pronto" })).toBeVisible();
  await expect(page.getByText(MULTIPART_STARTED.upload_id)).toBeVisible();
  await expect(page.getByRole("button", { name: "Processar", exact: true })).toBeEnabled();
  await expect(page.getByText(/verificação do arquivo continua em segundo plano/)).toBeVisible();

  // The probe's facts appear when the verdict lands, without the user having
  // waited on them. Both of them: the duration row read `media_info.duration`
  // while every probe emits `duration_sec`, so it rendered for no file that has
  // ever existed — and this suite's own fixture carried the same wrong name, so
  // it agreed with the defect. `tests/test_media_fact_keys.py` now holds the
  // fixture and the screen against `get_video_info`; asserting the row here is
  // what makes the agreement visible in a browser.
  await expect(page.getByText("1920 × 1080")).toBeVisible();
  await expect(page.getByText("0:13", { exact: true })).toBeVisible();

  // The bytes went to the bucket rather than through the API: one PUT per part,
  // and none of the file in a request to the control plane.
  expect(api.callsTo("/e2e-bucket")).toHaveLength(1);
});

test("a file no worker ever opens stays finished, and is never deleted", async ({
  page,
  api,
}) => {
  /*
   * The production shape this whole change exists for: the `validate` pool
   * does not exist, so the verdict never comes. Nothing about that is the
   * user's problem — the bytes are in the bucket and the upload is done.
   *
   * The DELETE assertion is the regression guard on useBatchUpload, which
   * released the reservation on any failure and so destroyed a fully-uploaded
   * object the moment the wait timed out.
   */
  await api.json(`**/api/multipart/${MULTIPART_STARTED.upload_id}`, {
    ...MULTIPART_STARTED,
    state: "uploaded_unverified",
  });

  await page.goto("/upload/");
  await page.setInputFiles("#file", SAMPLE);
  await page.getByRole("button", { name: "Enviar", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Arquivo pronto" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Processar", exact: true })).toBeEnabled();

  // No error, ever. `p.error` and not `getByRole("alert")`: Next renders an
  // always-present, always-empty route announcer with that role, so the role
  // query is satisfied on every page and would assert nothing.
  await expect(page.locator("p.error")).toHaveCount(0);
  await expect(page.getByText(/demorou demais/)).toHaveCount(0);

  expect(api.callsTo("/api/multipart").filter((call) => call.method === "DELETE")).toHaveLength(0);
});

test("a ready file hands its id to the configure screen in the URL", async ({ page }) => {
  await page.goto("/upload/");
  await page.setInputFiles("#file", SAMPLE);
  await page.getByRole("button", { name: "Enviar", exact: true }).click();

  await page.getByRole("button", { name: "Processar", exact: true }).click();

  // In the URL and not in a variable, so the next screen survives a reload.
  await expect(page).toHaveURL(`/process/?upload=${MULTIPART_STARTED.upload_id}`);
});

test("with the direct upload switched off the file goes through the API instead", async ({
  page,
  api,
}) => {
  // The local shape: `engine/environment_policy.py` refuses to start a local
  // process with direct upload on, so this is not a hypothetical branch — it is
  // the one every development stack takes.
  await api.json("**/health/ready", { ...READY, direct_r2_upload: false });

  await page.goto("/upload/");
  await page.setInputFiles("#file", SAMPLE);
  await page.getByRole("button", { name: "Enviar", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Arquivo pronto" })).toBeVisible();
  await expect(page.getByText(RESUMABLE_DONE.upload_id)).toBeVisible();

  // Nothing reached the bucket, and the transport was asked for rather than
  // assumed: this is the whole reason `/health/ready` is consulted first.
  expect(api.callsTo("/e2e-bucket")).toHaveLength(0);
  expect(api.callsTo("/api/uploads/start")).toHaveLength(1);
});
