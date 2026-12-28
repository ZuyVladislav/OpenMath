import { expect, test } from "@playwright/test";

test("Veha 31 PR1: Ctrl+M keyboard matrix editor (Tab/Arrows/Enter, Excel paste with units) & table keyboard navigation", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator(".om-title-input")).toHaveValue(/стальной балки/i, { timeout: 15_000 });

  // 1. Open keyboard Matrix Editor via Ctrl+M on canvas
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+m");
  const matDialog = page.getByRole("dialog", { name: "Конструктор матриц и векторов" });
  await expect(matDialog).toBeVisible();

  // Cell (1,1) auto-focused; navigate with ArrowRight, ArrowDown, Tab, Enter
  const c11 = matDialog.locator('input[data-row="0"][data-col="0"]');
  const c12 = matDialog.locator('input[data-row="0"][data-col="1"]');
  const c22 = matDialog.locator('input[data-row="1"][data-col="1"]');
  await expect(c11).toBeFocused();
  await c11.fill("10");
  await page.keyboard.press("Tab");
  await expect(c12).toBeFocused();
  await c12.fill("20");
  await page.keyboard.press("ArrowDown");
  await expect(c22).toBeFocused();
  await c22.fill("50");

  // Direct Excel TSV paste with header unit [kN] into cell (0,0) expands/populates matrix & extracts unit
  await c11.focus();
  await c11.evaluate((el) => {
    const dt = new DataTransfer();
    dt.setData("text/plain", "Force [kN]\tMoment\n12\t24\n36\t48");
    const ev = new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true });
    el.dispatchEvent(ev);
  });
  await expect(matDialog.getByTestId("matrix-editor-notice")).toContainText("2×2");
  await expect(matDialog.getByLabel("Единица матрицы")).toHaveValue("kN");
  await expect(matDialog.locator('input[data-row="0"][data-col="0"]')).toHaveValue("12");
  await expect(matDialog.locator('input[data-row="1"][data-col="1"]')).toHaveValue("48");

  // Add row and column, then remove column
  await matDialog.getByRole("button", { name: "+ Строка" }).click();
  await expect(matDialog.locator('input[data-row="3"][data-col="0"]')).toBeVisible();
  await matDialog.getByRole("button", { name: "− Строка" }).click();

  // Ctrl+Enter inserts matrix directly onto the worksheet
  await matDialog.locator('input[data-row="0"][data-col="0"]').focus();
  await page.keyboard.press("Control+Enter");
  await expect(matDialog).toBeHidden();
  await expect(page.locator(".om-res-tex", { hasText: "12" }).first()).toBeVisible({ timeout: 10_000 });

  // 2. Table keyboard navigation (Enter adds row on last row, Arrow keys move focus) + Excel paste with units
  await page.getByRole("button", { name: "Матрицы и таблицы", exact: true }).click();
  await page.getByRole("button", { name: "+ Таблица" }).click();
  const tbl = page.locator(".om-table-card").last();
  await tbl.scrollIntoViewIfNeeded();

  const tCell00 = tbl.locator('input[data-table-row="0"][data-table-col="0"]');
  await tCell00.focus();
  await tCell00.evaluate((el) => {
    const dt = new DataTransfer();
    dt.setData("text/plain", "q [kN/m]\tL [m]\n14\t4.5\n18\t6.0");
    const ev = new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true });
    el.dispatchEvent(ev);
  });
  await expect(tbl.locator(".om-table-note")).toContainText("с единицами");
  await expect(tbl.locator("input.om-cell-unit").nth(0)).toHaveValue("kN/m");
  await expect(tbl.locator("input.om-cell-unit").nth(1)).toHaveValue("m");

  const rowsBefore = await tbl.locator("tbody tr").count();
  const lastRowCell = tbl.locator(`input[data-table-row="${rowsBefore - 1}"][data-table-col="0"]`);
  await lastRowCell.focus();
  await page.keyboard.press("Enter");
  await expect(tbl.locator("tbody tr")).toHaveCount(rowsBefore + 1);
  await expect(tbl.locator(`input[data-table-row="${rowsBefore}"][data-table-col="0"]`)).toBeFocused();
});
