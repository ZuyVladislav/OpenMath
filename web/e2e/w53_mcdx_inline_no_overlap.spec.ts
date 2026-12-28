import { expect, test } from "@playwright/test";

test("W53: math results stay inline on one line and dense imported regions do not overlap", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/", { waitUntil: "networkidle" });
  await page.waitForSelector(".om-page[data-page-num='1']");

  // Check that every rendered math result stays inline (never wraps underneath the mathfield)
  const layoutStats = await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll<HTMLElement>(".om-math-row"));
    let wrapped = 0;
    for (const row of rows) {
      const style = window.getComputedStyle(row);
      if (style.flexWrap !== "nowrap") wrapped++;
      const mf = row.querySelector<HTMLElement>(".om-mathfield");
      const rs = row.querySelector<HTMLElement>(".om-math-result");
      if (mf && rs) {
        const mr = mf.getBoundingClientRect();
        const rr = rs.getBoundingClientRect();
        if (rr.left < mr.right - 2 && rr.top >= mr.bottom - 2) wrapped++;
      }
    }
    return { rows: rows.length, wrapped };
  });
  expect(layoutStats.rows).toBeGreaterThan(0);
  expect(layoutStats.wrapped).toBe(0);

  // Confirm adjacent visible region bounding boxes on page 1 do not overlap
  const overlaps = await page.evaluate(() => {
    const p1 = document.querySelector(".om-page[data-page-num='1']");
    if (!p1) return -1;
    const boxes = Array.from(
      p1.querySelectorAll<HTMLElement>(".om-region[data-region-id]:not(.om-region-area)")
    )
      .map((el) => el.getBoundingClientRect())
      .filter((r) => r.width > 1 && r.height > 1);
    let cnt = 0;
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i];
        const b = boxes[j];
        if (a.left + 2 < b.right && b.left + 2 < a.right && a.top + 2 < b.bottom && b.top + 2 < a.bottom) {
          cnt++;
        }
      }
    }
    return cnt;
  });
  expect(overlaps).toBe(0);
});
