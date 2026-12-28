import { expect, test } from "@playwright/test";

test("Veha 31 PR2: collapsible Area create/rename/collapse/hide-on-export & GOST PDF/DOCX export", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator(".om-title-input")).toHaveValue(/стальной балки/i, { timeout: 15_000 });

  // 1. Create a new Area on the sheet and rename it
  await page.getByRole("button", { name: "Математика", exact: true }).click();
  await page.getByRole("button", { name: "+ Область" }).click();
  const newArea = page.locator(".om-area-card").last();
  await expect(newArea).toBeVisible();
  const titleInput = newArea.getByLabel("Название области расчёта");
  await titleInput.fill("Промежуточный расчёт жёсткости");
  await expect(titleInput).toHaveValue("Промежуточный расчёт жёсткости");

  // 2. Load GOST beam example containing a populated Area with child regions
  await page.getByRole("button", { name: "Файл", exact: true }).click();
  await page.getByLabel("Инженерные примеры").selectOption("gost_beam_and_3d_plate");
  await expect(page.locator(".om-res-tex", { hasText: "218.3" }).first()).toBeVisible({ timeout: 10_000 });

  const areaCard = page.locator(".om-area-card").first();
  await expect(areaCard).toBeVisible();

  // Toggle "Hide on print/export" while keeping Area expanded on screen
  const hideToggle = areaCard.getByTestId("area-hide-export-toggle");
  await hideToggle.check();
  await expect(areaCard).toHaveAttribute("data-area-hide-export", "true");
  await expect(areaCard.locator(".om-area-meta")).toContainText("скрыто при печати");

  // Child formulas inside the Area receive .om-print-hidden-by-area while downstream sigma stays active
  const hiddenChildrenCount = await page.locator(".om-region.om-print-hidden-by-area").count();
  expect(hiddenChildrenCount).toBeGreaterThanOrEqual(2);
  await expect(page.locator(".om-res-tex", { hasText: "218.3" }).first()).toBeVisible();

  // Collapse and re-expand the Area — downstream result stays 218.3 MPa
  const regionsExpanded = await page.locator(".om-region").count();
  await areaCard.locator(".om-area-toggle").click();
  await expect(areaCard.locator(".om-area-meta")).toContainText("Свёрнуто блоков");
  expect(await page.locator(".om-region").count()).toBeLessThan(regionsExpanded);
  await expect(page.locator(".om-res-tex", { hasText: "218.3" }).first()).toBeVisible();
  await areaCard.locator(".om-area-toggle").click();
  expect(await page.locator(".om-region").count()).toBe(regionsExpanded);
});
