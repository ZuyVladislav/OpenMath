import { expect, test } from "@playwright/test";

test("Veha 57 PR2: Keyboard-only MathLive UX (:=, fractions, powers, Ctrl+M matrix, Tab/arrows, Undo/Redo)", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("pageerror", (err) => consoleErrors.push(err.message));

  await page.goto("/");
  await expect(page.locator(".om-title-input")).toHaveValue(/стальной балки/i, { timeout: 15_000 });

  const initialRegionCount = await page.locator(".om-region").count();

  // 1. Insert a new math matrix block via Ctrl+Shift+M without clicking toolbar buttons
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+Shift+M");
  await expect(page.locator(".om-region")).toHaveCount(initialRegionCount + 1, { timeout: 8_000 });

  // Undo via Ctrl+Z and Redo via Ctrl+Y purely from keyboard
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+z");
  await expect(page.locator(".om-region")).toHaveCount(initialRegionCount, { timeout: 8_000 });

  await page.keyboard.press("Control+y");
  await expect(page.locator(".om-region")).toHaveCount(initialRegionCount + 1, { timeout: 8_000 });

  // 2. Keyboard editing inside <math-field>: :=, fraction (/), power (^), Ctrl+M matrix, Tab & Arrow navigation
  const mf = page.locator(".om-region").last().locator("math-field.om-mathfield");
  await expect(mf).toBeVisible();
  await mf.focus();
  await mf.evaluate((el: HTMLElement & { value: string }) => {
    el.value = "";
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });

  // Type `k` + `:` (auto-inserts `:=`) + `3^2` + ArrowRight + `/` + `4`
  await page.keyboard.type("k");
  await page.keyboard.press(":");
  await page.keyboard.type("3");
  await page.keyboard.press("^");
  await page.keyboard.type("2");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("/");
  await page.keyboard.type("4");

  const fracLatex = await mf.evaluate((el: HTMLElement & { value: string }) => el.value);
  expect(fracLatex).toContain(":=");
  expect(fracLatex).toContain("\\frac");
  expect(fracLatex).toContain("^2");

  // Clear and insert 2x2 matrix inside math-field with Ctrl+M, then fill via Tab + Arrows
  await mf.evaluate((el: HTMLElement & { value: string }) => {
    el.value = "";
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await page.keyboard.type("A");
  await page.keyboard.press(":");
  await page.keyboard.press("Control+m");

  const afterMatrix = await mf.evaluate((el: HTMLElement & { value: string }) => el.value);
  expect(afterMatrix).toContain("\\begin{pmatrix}");

  // Navigate placeholders with Tab and Arrows without losing focus from math-field
  await page.keyboard.type("5");
  await page.keyboard.press("Tab");
  await page.keyboard.type("6");
  await page.keyboard.press("Tab");
  await page.keyboard.type("7");
  await page.keyboard.press("Tab");
  await page.keyboard.type("8");
  await page.keyboard.press("ArrowLeft");

  const filledMatrix = await mf.evaluate((el: HTMLElement & { value: string }) => el.value);
  expect(filledMatrix).toContain("5");
  expect(filledMatrix).toContain("6");
  expect(filledMatrix).toContain("7");
  expect(filledMatrix).toContain("8");

  // Escape blurs math-field so keyboard Ctrl+Z works on the worksheet immediately
  await page.keyboard.press("Escape");
  const activeTag = await page.evaluate(() => document.activeElement?.tagName.toLowerCase() ?? "");
  expect(activeTag).not.toBe("math-field");

  expect(consoleErrors).toEqual([]);
});
