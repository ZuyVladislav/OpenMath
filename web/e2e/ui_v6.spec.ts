import { expect, test, type Locator, type Page } from "@playwright/test";

async function openExample(page: Page, name: string) {
  await page.getByRole("button", { name: "Файл", exact: true }).click();
  await page.getByLabel("Инженерные примеры").selectOption(name);
  await page.getByRole("button", { name: "Математика", exact: true }).click();
}

async function checkPlot(plot: Locator) {
  await expect(plot).toBeVisible();
  await plot.evaluate(() => document.fonts.ready);
  const outside = await plot.evaluate((svg) => {
    const box = svg.getBoundingClientRect();
    return [...svg.querySelectorAll("text, polygon")].filter((node) => {
      const r = node.getBoundingClientRect();
      return r.left < box.left - 1 || r.right > box.right + 1 ||
        r.top < box.top - 1 || r.bottom > box.bottom + 1;
    }).map((node) => node.textContent || node.tagName);
  });
  expect(outside).toEqual([]);
}

for (const [width, height] of [[1280, 800], [1440, 900], [1920, 1080]]) {
  for (const theme of ["light", "dark"]) {
    test(`UI v6 | ${width}x${height} | ${theme} | Палитра, диалоги, ГОСТ и графики`, async ({ page }) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      const button = (name: string) => page.getByRole("button", { name, exact: true });
      await page.setViewportSize({ width, height });
      await page.goto("/");
      await expect(page.locator("[data-region-id=r_sigma] .om-res-tex")).toBeVisible();
      if (theme === "dark") await button("Переключить тему интерфейса").click();
      await expect(page.locator(".om-app")).toHaveAttribute("data-theme", theme);
      const palette = page.locator(".om-palette");
      await expect(palette.locator(".om-op-grid .katex")).toHaveCount(10);
      await expect(palette.getByRole("button", { name: "[M]", exact: true })).toHaveAttribute("title", /Ctrl\+M/);
      const alpha = palette.getByRole("button", { name: "α", exact: true });
      await expect(alpha).toHaveAttribute("title", /a \+ Ctrl\+G/);
      await alpha.hover();
      await expect(alpha).toHaveCSS("border-radius", "5px");
      await expect(page.locator(".om-page").first()).toHaveCSS("background-color", "rgb(255, 255, 255)");
      if (theme === "dark") {
        await expect(page.locator(".om-canvas-scroll")).toHaveCSS("background-image", /radial-gradient/);
      }
      for (const [tab, action, selector] of [
        ["Файл", "Галерея инженерных примеров", ".om-gallery-modal"],
        ["Математика", "Граф связей", ".om-depgraph-modal"],
      ]) {
        await button(tab).click();
        await button(action).click();
        const modal = page.locator(selector);
        await expect(modal).toBeInViewport({ ratio: 1 });
        await expect(modal).toHaveCSS("background-color", theme === "dark" ? "rgb(45, 50, 59)" : "rgb(255, 255, 255)");
        expect(await modal.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
        await page.keyboard.press("Escape");
        await expect(modal).toBeHidden();
      }

      await openExample(page, "gost_beam_and_3d_plate");
      const cell = page.locator(".om-eng-table tbody .om-cell-input").first();
      await expect(cell).toHaveValue("12.5");
      await expect(cell).toHaveCSS("text-align", "right");
      await expect(page.locator(".om-eng-table td").first()).toHaveCSS("border-left-color", "rgb(107, 114, 128)");
      const toggle = page.locator(".om-area-export-check").first();
      expect(await toggle.evaluate((el) => el.closest(".om-page")!.querySelector(".om-gost-frame")!
        .getBoundingClientRect().right - el.getBoundingClientRect().right)).toBeGreaterThan(12);
      await button("Сортамент ГОСТ").click();
      const catalog = page.locator(".om-gost-catalog");
      await expect(catalog).toBeInViewport({ ratio: 1 });
      const row = catalog.locator(".om-gost-row").filter({ hasText: "Двутавр №10" }).first();
      await expect(row.locator(".om-gost-param")).toHaveCount(6);
      expect(await row.evaluate((el) => {
        const insert = el.querySelector(".om-gost-insert")!.getBoundingClientRect();
        const batch = el.querySelector(".om-gost-batch-btn")!.getBoundingClientRect();
        return insert.left === batch.left && insert.width === batch.width &&
          Math.abs(insert.bottom - batch.top) < 1 &&
          [...el.querySelectorAll(".om-gost-param")].every(p => p.getBoundingClientRect().right < insert.left);
      })).toBe(true);
      await page.keyboard.press("Escape");

      const surface = page.locator("[data-region-id=r_plot_3d] .om-plot-svg svg");
      await checkPlot(surface);
      await expect(surface.locator("[data-wall]")).toHaveCount(3);
      for (const axis of ["x", "y", "z"]) {
        expect(await surface.locator(`[data-axis=${axis}]`).count()).toBeGreaterThan(2);
      }
      await expect(surface.locator("[data-isoline]")).toHaveCount(8);
      await expect(surface.locator("text").filter({ hasText: "w, мм" })).toHaveCount(1);
      await expect(surface.locator("polygon[data-grid-x]")).toHaveCount(24 * 24);
      await openExample(page, "rc_beam_sp63_design");
      const beam = page.locator("[data-region-id=p_Mx] .om-plot-svg svg");
      await checkPlot(beam);
      await expect(beam.locator("[data-fill=baseline]")).toHaveCount(1);
      await expect(beam.locator("[data-extrema]")).toHaveCount(2);
      await expect(beam.locator("[data-minor-tick=x]").first()).toBeAttached();
      await expect(beam.locator("[data-minor-tick=y]").first()).toBeAttached();
      await beam.locator("rect[data-x-min]").hover({ force: true });
      await expect(page.locator(".om-plot-tooltip")).toContainText("x = 3.000");
      expect(errors).toEqual([]);
    });
  }
}

test("UI v6 | Переключатели изолиний и экстремумов меняют расчет", async ({ page }) => {
  await page.goto("/");
  for (const [example, id, name, marker] of [
    ["gost_beam_and_3d_plate", "r_plot_3d", "Проекция изолиний", "[data-isoline]"],
    ["rc_beam_sp63_design", "p_Mx", "Экстремумы", "[data-extrema]"],
  ]) {
    await openExample(page, example);
    const region = page.locator(`[data-region-id=${id}]`);
    const marks = region.locator(marker);
    await expect(marks.first()).toBeAttached();
    await region.locator(".om-plot-svg svg").click({ position: { x: 12, y: 12 } });
    const toggle = region.getByRole("checkbox", { name });
    await expect(toggle).toBeChecked();
    await toggle.uncheck();
    await expect(marks).toHaveCount(0);
    await toggle.check();
    await expect(marks.first()).toBeAttached();
  }
});
