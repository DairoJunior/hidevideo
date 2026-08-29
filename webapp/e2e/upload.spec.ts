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
  await page.locator(".dropzone").dispatchEvent("drop", { dataTransfer: dropped });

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

test("the validation wait is its own phase, and the file is only ready after it", async ({
  page,
  api,
}) => {
  /*
   * Not yet, not yet, then a verdict — two refusals so the wait is long enough
   * to assert on rather than a frame that may already be gone.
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

  // Indeterminate on purpose: the wait has no measurable length, and a bar at
  // 100% reads as stuck. `value` absent is how a native <progress> says so.
  await expect(page.getByText("Um worker está abrindo o arquivo.")).toBeVisible();
  await expect(page.locator("progress.bar")).not.toHaveAttribute("value");

  await expect(page.getByRole("heading", { name: "Arquivo pronto" })).toBeVisible();
  await expect(page.getByText(MULTIPART_STARTED.upload_id)).toBeVisible();
  // The probe's facts, which only exist because the verdict arrived. Both of
  // them: the duration row read `media_info.duration` while every probe emits
  // `duration_sec`, so it rendered for no file that has ever existed — and
  // this suite's own fixture carried the same wrong name, so it agreed with
  // the defect. `tests/test_media_fact_keys.py` now holds the fixture and the
  // screen against `get_video_info`; asserting the row here is what makes the
  // agreement visible in a browser.
  await expect(page.getByText("1920 × 1080")).toBeVisible();
  await expect(page.getByText("0:13", { exact: true })).toBeVisible();

  // The bytes went to the bucket rather than through the API: one PUT per part,
  // and none of the file in a request to the control plane.
  expect(api.callsTo("/e2e-bucket")).toHaveLength(1);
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
