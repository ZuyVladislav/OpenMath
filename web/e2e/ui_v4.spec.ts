import { expect, test } from "@playwright/test";

test("UI v4: палитра, сортамент и результат проверки прочности на листе ГОСТ", async ({ page }) => {
  await page.goto("/");
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await expect(page.locator(".om-title-input")).toHaveValue(/стальной балки/i);

  const operators = page.locator(".om-palette summary").first();
  const fraction = page.locator(".om-op-grid button").first();
  await expect(fraction).toHaveCSS("border-top-width", "0px");
  await operators.click();
  await expect(fraction).toBeHidden();
  await operators.click();
  await expect(fraction).toBeVisible();

  await button("Сортамент ГОСТ").click();
  await expect(page.locator(".om-gost-catalog .om-gost-tab")).toHaveCount(4);
  await expect(page.locator(".om-gost-catalog .om-gost-item-btn").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".om-gost-catalog")).toBeHidden();

  await button("Файл").click();
  await page.getByLabel("Инженерные примеры").selectOption("rc_beam_sp63_design");
  const check = page.locator('[data-region-id="r_ok"]');
  await expect(check.locator(".om-mathfield")).toBeVisible();
  await expect(check.locator(".om-res-tex")).toContainText("true");
  await page.evaluate(() => document.fonts.ready);
  await expect.poll(() => check.evaluate((card) => {
    const field = card.querySelector("math-field")!.getBoundingClientRect();
    const result = card.querySelector(".om-res-tex")!.getBoundingClientRect();
    return result.left >= field.right && result.right <= card.getBoundingClientRect().right
      && Math.abs(field.top + field.height / 2 - result.top - result.height / 2) < 2;
  })).toBe(true);

  const plot = page.locator('[data-region-id="p_Mx"]');
  const toolbar = plot.locator(".om-plot-toolbar");
  await expect(toolbar).toHaveCSS("opacity", "0");
  await plot.hover();
  await expect(toolbar).toHaveCSS("opacity", "1");
  await expect(page.locator(".om-statusbar-select")).toHaveValue("2");
  const stamp = page.locator('[data-stamp-form="form2a"]').first();
  const bounds = await plot.boundingBox();
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual((await stamp.boundingBox())!.y);
});
