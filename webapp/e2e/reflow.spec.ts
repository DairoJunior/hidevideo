/**
 * No screen scrolls sideways.
 *
 * The test is on the document, not on the element: the step rail and the
 * segmented control both run past the viewport on purpose, each inside its own
 * scroller. What must not happen is the page itself sliding — 1.4.10 calls
 * that reflow, and it is how the five tables in the admin panel became
 * unusable on a phone: six columns of identifiers pushing the body out to
 * 700px inside a 390px screen.
 *
 * The widths are the ones that break this design rather than a catalogue of
 * devices: 320 is the real floor (an iPhone SE), 390 the ordinary phone, 768
 * the tablet in portrait — where tables go back to being tables — and 1280 the
 * width the design was drawn at.
 */

import { test, expect } from "./support/api";

const PAGES = ["/", "/upload/", "/process/?upload=up_ready", "/job/?id=job_done", "/admin/"];

const WIDTHS: [label: string, width: number, height: number][] = [
  ["320", 320, 720],
  ["390", 390, 844],
  ["768", 768, 1024],
  ["1280", 1280, 900],
];

for (const [label, width, height] of WIDTHS) {
  test.describe(`${label}px`, () => {
    test.use({ viewport: { width, height } });

    for (const path of PAGES) {
      test(`${path} fits in ${label}px`, async ({ page }) => {
        await page.goto(path);
        await page.waitForTimeout(500);

        const reflow = await page.evaluate(() => {
          const root = document.documentElement;
          // Only worth naming culprits when something actually overflowed: an
          // element inside a scroller passes the viewport without the page
          // moving at all.
          const culprits =
            root.scrollWidth <= root.clientWidth
              ? []
              : Array.from(document.querySelectorAll("body *"))
                  .filter((el) => {
                    for (let p = el.parentElement; p !== null; p = p.parentElement) {
                      if (getComputedStyle(p).overflowX !== "visible") return false;
                    }
                    return el.getBoundingClientRect().right > root.clientWidth + 1;
                  })
                  .slice(0, 5)
                  .map((el) => `${el.tagName}.${(el.className || "").toString().split(" ")[0]}`);
          return { doc: root.scrollWidth, view: root.clientWidth, culprits };
        });

        // One string, so a failure shows what overflowed instead of two
        // numbers that do not say where to look.
        expect(`${reflow.doc} of ${reflow.view} ${JSON.stringify(reflow.culprits)}`).toBe(
          `${reflow.view} of ${reflow.view} []`,
        );
      });
    }
  });
}
