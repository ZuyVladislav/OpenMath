import { expect, test } from "@playwright/test";

test("Veha 31 PR3: interactive symbolic modifiers (→) and 2D/3D plot axis units", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".om-title-input")).toHaveValue(/стальной балки/i, { timeout: 15_000 });

  // 1. Verify 2D plot hover tooltip shows localized units (м, кН·м)
  const plotBox = page.locator(".om-plot-interactive").first();
  await plotBox.scrollIntoViewIfNeeded();
  const box = await plotBox.boundingBox();
  expect(box).not.toBeNull();
  if (box) {
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
    const tip = page.locator(".om-plot-tooltip");
    await expect(tip).toBeVisible();
    await expect(tip).toContainText("м");
    await expect(tip).toContainText("кН·м");
  }

  // 2. Insert formula and apply symbolic modifiers (expand -> factor -> solve) right on the sheet
  await page.getByRole("button", { name: "Математика", exact: true }).click();
  await page.getByRole("button", { name: "+ Формула" }).click();
  const card = page.locator(".om-region").last();
  await card.scrollIntoViewIfNeeded();
  await card.click();

  // Switch to raw code mode, type polynomial, apply `factor` from symbolic-modifiers-bar
  await card.getByRole("button", { name: "Код", exact: true }).click();
  const rawInput = card.locator(".om-raw-input");
  await rawInput.fill("x^2 - 5*x + 6");
  const symBar = card.getByTestId("symbolic-modifiers-bar");
  await expect(symBar).toBeVisible();
  await symBar.getByRole("button", { name: "factor", exact: true }).click();

  await expect(card.locator(".om-res-tex")).toContainText("factor", { timeout: 10_000 });
  await expect(card.locator(".om-res-tex")).toContainText("x - 3");
  await expect(card.locator(".om-res-tex")).toContainText("x - 2");

  // Apply `expand` to `(x + 1)^3`
  await rawInput.fill("(x + 1)^3");
  await symBar.getByRole("button", { name: "expand", exact: true }).click();
  await expect(card.locator(".om-res-tex")).toContainText("expand", { timeout: 10_000 });
  await expect(card.locator(".om-res-tex")).toContainText("3x");

  // 3. Check palette Symbolic (→) section in UI v4 flat palette
  const symPalette = page.getByTestId("palette-symbolic-section");
  await expect(symPalette).toBeVisible();
  await symPalette.locator("summary").click();
  await expect(symPalette.getByRole("button", { name: "simplify" })).toBeVisible();
});
