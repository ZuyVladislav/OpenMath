import { expect, test } from "@playwright/test";

test("Веха 34: Инженерный справочник ГОСТ (прокат, посадки ЕСДП, резьбы M3..M64, материалы) с поиском и вставкой", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".om-title-input")).toBeVisible();

  await page.getByRole("button", { name: "Сортамент ГОСТ", exact: true }).click();
  const dialog = page.locator(".om-gost-catalog");
  await expect(dialog).toBeVisible();
  await expect(dialog.locator(".om-gost-tab")).toHaveCount(4);

  // Switch to Fits tab, change nominal diameter to 50 mm, insert H7/g6
  await dialog.getByRole("tab", { name: "Посадки" }).click();
  const nomInput = dialog.locator("#om-gost-fit-nominal");
  await expect(nomInput).toBeVisible();
  await nomInput.fill("50");
  await expect(dialog.locator(".om-gost-item-btn").first()).toContainText("H7/g6");
  await dialog.locator(".om-gost-item-btn").first().click();
  await expect(dialog).toBeHidden();

  // Verify inserted fit formula evaluated on the A4 sheet (50 um)
  await expect(page.locator(".om-res-tex").last()).toContainText("50");

  // Reopen, search M64 thread, insert and check evaluation
  await page.getByRole("button", { name: "Сортамент ГОСТ", exact: true }).click();
  const search = page.locator(".om-gost-search-input");
  await search.fill("M64");
  await expect(page.locator(".om-gost-item-btn").first()).toContainText("M64");
  await page.locator(".om-gost-item-btn").first().click();
  await expect(page.locator(".om-res-tex").last()).toContainText("2676");

  // Reopen, switch to Materials, search Д16Т, insert batch
  await page.getByRole("button", { name: "Сортамент ГОСТ", exact: true }).click();
  await page.locator(".om-gost-search-input").fill("Д16Т");
  await expect(page.locator(".om-gost-item-btn").first()).toContainText("Д16Т");
  await page.locator(".om-gost-batch-btn").first().click();
  await expect(page.locator(".om-res-tex").last()).toContainText("2780");
});
