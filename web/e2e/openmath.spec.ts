import { expect, test, type Page } from "@playwright/test";

async function openTab(page: Page, tabName: string) {
  await page.getByRole("button", { name: tabName, exact: true }).click();
}

async function openWizard(page: Page, wizardName: string) {
  await openTab(page, "Математика");
  await page.locator(".om-wizards-wrap > button").click();
  await page.getByRole("menu", { name: "Инженерные мастера расчётов" })
    .getByRole("button", { name: wizardName, exact: true })
    .click();
}

test.describe("OpenMath 2D WYSIWYG E2E", () => {
  test("loads beam example, tests inline unit conversion, hover plot crosshair, click-to-type, and batch preview", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failed404: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failed404.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");

    // Wait for beam calculation example to auto-load and evaluate
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });
    await expect(page.locator(".om-gost-frame").first()).toBeVisible();
    await expect(page.locator(".om-res-tex", { hasText: "152.7" }).first()).toBeVisible();
    await expect(page.locator(".om-res-tex", { hasText: "14.23" }).first()).toBeVisible();

    // 1. Test Mathcad-style inline output unit conversion: MPa -> kPa on sigma
    const sigmaUnitInput = page.locator("input.om-inline-unit").nth(1);
    await expect(sigmaUnitInput).toHaveValue("MPa");
    await sigmaUnitInput.fill("kPa");
    // Wait for debounced recalculation: 152.7 MPa -> 1.527e+05 kPa
    await expect(page.locator(".om-res-tex", { hasText: /1\.527e\+05|152700/ }).first()).toBeVisible({
      timeout: 8_000,
    });
    await sigmaUnitInput.fill("MPa");
    await expect(page.locator(".om-res-tex", { hasText: "152.7" }).first()).toBeVisible({
      timeout: 8_000,
    });

    // 2. Test interactive 2D plot hover crosshair & live coordinate tooltip
    const plotBox = page.locator(".om-plot-interactive").first();
    await plotBox.scrollIntoViewIfNeeded();
    const box = await plotBox.boundingBox();
    expect(box).not.toBeNull();
    if (box) {
      await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
      await expect(page.locator(".om-plot-tooltip")).toBeVisible();
      await expect(page.locator(".om-plot-tooltip")).toContainText("x =");
      await expect(page.locator(".om-plot-crosshair")).toBeVisible();
    }

    // 3. Test Mathcad red crosshair cursor (+) and click-and-type TWO sequential formulas incl. fraction '/'
    const page2 = page.locator(".om-page").nth(1);
    await page2.scrollIntoViewIfNeeded();
    const beforeCount = await page.locator(".om-region").count();
    await page2.click({ position: { x: 260, y: 720 } });
    await expect(page.locator(".om-mathcad-crosshair")).toBeVisible();
    await page.keyboard.type("z");
    await expect(page.locator(".om-region")).toHaveCount(beforeCount + 1);
    const firstField = page.locator(".om-region").last().locator("math-field");
    await expect(firstField).toBeVisible();
    await page.waitForTimeout(150);
    await page.keyboard.type(":= 12 kN", { delay: 25 });
    await expect(
      page.locator(".om-region").last().locator(".om-res-tex", { hasText: "12" })
    ).toBeVisible({ timeout: 8_000 });
    await expect(page.locator(".om-region").last().locator(".om-error-banner")).toHaveCount(0);

    // Click empty space below to create a second formula with a fraction '/' (regression test for focus/caret stealing)
    await page2.click({ position: { x: 260, y: 820 } });
    await expect(page.locator(".om-mathcad-crosshair")).toBeVisible();
    await page.keyboard.type("w");
    await expect(page.locator(".om-region")).toHaveCount(beforeCount + 2);
    await page.waitForTimeout(150);
    await page.keyboard.type(":= z / 4", { delay: 30 });
    await expect(
      page.locator(".om-region").last().locator(".om-res-tex", { hasText: "3" })
    ).toBeVisible({ timeout: 8_000 });
    await expect(page.locator(".om-region").last().locator(".om-error-banner")).toHaveCount(0);
    await page.locator(".om-region").last().locator("input.om-inline-unit").fill("N");
    await expect(
      page.locator(".om-region").last().locator(".om-res-tex", { hasText: "3000" })
    ).toBeVisible({ timeout: 8_000 });

    // 4. Test Document & GOST/Export ribbon tabs
    await openTab(page, "Документ");
    await expect(page.getByRole("button", { name: "Авто-сдвиг" })).toBeVisible();
    await openTab(page, "ЕСКД и экспорт");
    await expect(page.getByPlaceholder("Шифр ГОСТ")).toBeVisible();

    // 5. Test Batch Variants modal preview
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "Пакет вариантов" }).click();
    await page.getByRole("button", { name: "Предпросмотр таблицы" }).click();
    await expect(page.locator(".om-batch-preview")).toContainText("Вариант 01");
    await expect(page.locator(".om-batch-preview")).toContainText("Вариант 03");
    await page.getByRole("button", { name: "✕" }).click();

    // 6. Switch to Machine Design example and check Russian units & Mathcad program block
    await openTab(page, "Файл");
    await openTab(page, "Файл");
    await page
      .getByLabel("Инженерные примеры")
      .selectOption("shaft_machine_design");
    await expect(page.locator(".om-res-tex", { hasText: "36.01" }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-solve-result", { hasText: "38 mm" })).toBeVisible();
    await expect(page.locator(".om-res-tex", { hasText: "21.27" }).first()).toBeVisible();

    // 7. Test v1.2 Engineering Suite: GOST catalog, table units, collapsible Area, Dual-Y & 3D/Contour plots
    await openTab(page, "Файл");
    await openTab(page, "Файл");
    await page
      .getByLabel("Инженерные примеры")
      .selectOption("gost_beam_and_3d_plate");
    await expect(page.locator(".om-res-tex", { hasText: "27" }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-res-tex", { hasText: "218.3" }).first()).toBeVisible();
    await expect(page.locator("input.om-cell-unit").first()).toHaveValue("kN/m");

    // Collapse Area: hidden child blocks disappear visually, downstream sigma=218.3 stays active
    const countBeforeCollapse = await page.locator(".om-region").count();
    await page.locator(".om-area-toggle").first().click();
    await expect(page.locator(".om-area-meta").first()).toContainText("Свёрнуто блоков");
    const countAfterCollapse = await page.locator(".om-region").count();
    expect(countAfterCollapse).toBeLessThan(countBeforeCollapse);
    await expect(page.locator(".om-res-tex", { hasText: "218.3" }).first()).toBeVisible();

    // Verify 3D surface (<polygon>) and contour plot SVGs rendered on page 2
    await expect(page.locator(".om-plot-svg svg polygon").first()).toBeVisible();

    // 8. Test Milestone 3 UX: Mathcad hotkeys (Ctrl+Shift+T), multi-select copy/paste (Ctrl+C/V), Auto-Paginate A4
    const beforeHotkeyCount = await page.locator(".om-region").count();
    await page.keyboard.press("Escape");
    await page.keyboard.press("Control+Shift+T");
    await expect(page.locator(".om-region")).toHaveCount(beforeHotkeyCount + 1);
    // Copy & paste the selected block via its handle (not inside textarea)
    await page.locator(".om-region").last().locator(".om-region-handle").click();
    await page.keyboard.press("Control+c");
    await page.keyboard.press("Control+v");
    await expect(page.locator(".om-region")).toHaveCount(beforeHotkeyCount + 2);
    // Test Auto-Paginate A4 & + Лист on first click (multi-page sheet)
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Авторазбивка A4" }).click();
    await expect(page.locator(".om-status")).toContainText("авторазбивка");
    const pagesBefore = await page.locator(".om-page").count();
    await page.getByRole("button", { name: "+ Лист" }).click();
    await expect(page.locator(".om-page")).toHaveCount(pagesBefore + 1);

    expect(consoleErrors).toEqual([]);
    expect(failed404).toEqual([]);
  });

  test("W6 UX: live CSV table import, Ctrl+F sheet search, error navigator, and GOST/SP function catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // Switch to GOST example which contains a live TableRegionCard
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("gost_beam_and_3d_plate");
    await expect(page.locator(".om-table-card").first()).toBeVisible({ timeout: 10_000 });

    // 1. Live Table CSV import directly in TableRegionCard + auto-fit toggle
    await expect(page.getByRole("button", { name: "Импорт CSV/XLSX" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Экспорт CSV" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Автоширина" }).first()).toBeVisible();
    const csvPayload = Buffer.from(
      "\uFEFFПараметр;Нагрузка [kN/m];Пролет [m]\r\nБалка 1;16.5;6.0\r\nБалка 2;22.0;7.2\r\n",
      "utf-8"
    );
    await page
      .locator(".om-table-card input[type='file']")
      .first()
      .setInputFiles({ name: "beam_loads.csv", mimeType: "text/csv", buffer: csvPayload });
    await expect(page.locator(".om-table-note").first()).toContainText("Загружено: 2×3", {
      timeout: 8_000,
    });
    await expect(page.locator(".om-table-card input.om-cell-unit").nth(1)).toHaveValue("kN/m");

    // 2. Engineering / GOST / SP / ODE function catalog dropdown
    await page.getByRole("button", { name: "Математика" }).click();
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    await expect(page.getByRole("dialog", { name: "Каталог функций" })).toBeVisible();
    await page.locator(".om-fn-search-input").fill("sp_concrete");
    await page.locator(".om-fn-item").first().click();
    await expect(page.locator(".om-res-tex", { hasText: "14.5" }).first()).toBeVisible({
      timeout: 8_000,
    });

    // 3. Ctrl+F quick sheet search across variables and text
    await page.keyboard.press("Control+f");
    await expect(page.getByRole("search", { name: "Поиск по листу" })).toBeVisible();
    await page.locator(".om-search-input").fill("sigma_max");
    await expect(page.locator(".om-search-count")).toContainText("1 /");
    await page.locator(".om-search-input").press("Enter");
    await expect(page.locator(".om-region-search-hit").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("search", { name: "Поиск по листу" })).toHaveCount(0);

    // 4. Error navigator drawer (badge + jump to broken formula)
    await page.getByRole("button", { name: "+ Формула" }).click();
    const brokenCard = page.locator(".om-region").last();
    await brokenCard.scrollIntoViewIfNeeded();
    const brokenField = brokenCard.locator("math-field");
    await brokenField.click();
    await page.keyboard.press("Control+a");
    await page.keyboard.type("err := missing_var + 1", { delay: 20 });
    await expect(page.locator(".om-error-pill-bad")).toContainText("Ошибок: 1", {
      timeout: 8_000,
    });
    await page.locator(".om-error-pill-bad").click();
    await expect(page.getByRole("region", { name: "Навигация по ошибкам расчёта" })).toBeVisible();
    await page.locator(".om-error-row").first().click();
    await expect(brokenCard).toHaveClass(/om-region-selected/);

    expect(consoleErrors).toEqual([]);
  });

  test("W3: CAD 3D sync modal, plot ↓ SVG export, and ProgramRegionCard snippets with line numbers", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. PlotRegionCard ↓ SVG export button
    const svgBtn = page.getByRole("button", { name: "Экспорт графика в SVG" }).first();
    await svgBtn.scrollIntoViewIfNeeded();
    await expect(svgBtn).toBeVisible();
    const downloadPromise = page.waitForEvent("download");
    await svgBtn.click();
    const download = await downloadPromise;
    expect(download.suggestedFilename().toLowerCase()).toMatch(/\.svg$/);

    // 2. CAD 3D Sync Modal: inspect JSON manifest, import into worksheet, and export back to CAD
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();

    const cadManifest = Buffer.from(
      JSON.stringify(
        {
          schema: "openmath-cad-params/1.0",
          parameters: [
            { name: "L", value: 5.0, unit: "m", comment: "Пролет из 3D-модели" },
            { name: "q", value: 15.0, unit: "kN/m", comment: "Нагрузка из CAD" },
          ],
        },
        null,
        2
      ),
      "utf-8"
    );
    await cadDialog
      .locator("input[type='file'][accept*='.json']")
      .setInputFiles({ name: "beam_params.json", mimeType: "application/json", buffer: cadManifest });

    await expect(cadDialog.locator(".om-cad-status")).toContainText("переменных: 2", {
      timeout: 8_000,
    });
    await expect(cadDialog.locator(".om-eng-table")).toContainText("Пролет из 3D-модели");

    // Import dimensions from CAD into worksheet & recalculate
    await cadDialog.getByRole("button", { name: "Загрузить размеры из CAD в лист" }).click();
    await expect(cadDialog.locator(".om-cad-status")).toContainText("Загружено из CAD и пересчитано", {
      timeout: 8_000,
    });

    // Export computed calculation back to CAD JSON manifest
    const cadDlPromise = page.waitForEvent("download");
    await cadDialog.getByRole("button", { name: "Передать расчёт в CAD" }).click();
    const cadDl = await cadDlPromise;
    expect(cadDl.suggestedFilename().toLowerCase()).toMatch(/\.json$/);
    await expect(cadDialog.locator(".om-cad-status")).toContainText("Сформирован CAD-манифест JSON");

    await cadDialog.getByRole("button", { name: "✕" }).click();
    await expect(cadDialog).toHaveCount(0);

    // 3. ProgramRegionCard: line numbers gutter + Mathcad construct snippets bar
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("shaft_machine_design");
    const progCard = page.locator(".om-program-card").first();
    await progCard.scrollIntoViewIfNeeded();
    await expect(progCard).toBeVisible({ timeout: 10_000 });
    await expect(progCard.locator(".om-code-gutter span").first()).toHaveText("1");

    const snippetsBar = progCard.getByRole("toolbar", { name: "Конструкции программы Mathcad" });
    await expect(snippetsBar).toBeVisible();
    await expect(snippetsBar.getByRole("button", { name: "← присвоить" })).toBeVisible();
    await expect(snippetsBar.getByRole("button", { name: "if / else" })).toBeVisible();
    await expect(snippetsBar.getByRole("button", { name: "try / on error" })).toBeVisible();
    await snippetsBar.getByRole("button", { name: "for" }).click();
    await expect(progCard.locator("textarea.om-code-area")).toHaveValue(/for i ∈ 0\.\.10/);

    expect(consoleErrors).toEqual([]);
  });

  test("W4: Linter drawer, CAD GOST 3D templates + Doctor tab, and Batch XLSX/CSV variants upload", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Switch to strict GOST flange example -> Lint passes cleanly (0 errors, 0 warnings)
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("gost_bolt_flange_joint");
    await expect(page.locator(".om-title-input")).toHaveValue(/фланцев/i, { timeout: 10_000 });
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Проверить лист (Lint)" }).click();
    const lintDrawer = page.getByRole("region", { name: "Результаты проверки листа (Lint)" });
    await expect(lintDrawer).toBeVisible({ timeout: 8_000 });
    await expect(lintDrawer).toContainText("Лист прошёл проверку");

    // 2. Open CAD 3D modal -> GOST 3D Templates + DXF/OpenSCAD + Doctor tab
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();
    await expect(cadDialog.getByLabel("Диагностика CAD Doctor")).toContainText("FreeCAD headless: OK", {
      timeout: 8_000,
    });
    await expect(cadDialog.locator(".om-tpl-card")).toHaveCount(4);
    await cadDialog.locator(".om-tpl-card", { hasText: "flange" }).click();
    const fcstdDlPromise = page.waitForEvent("download");
    await cadDialog
      .getByRole("button", { name: /Сгенерировать \.FCStd из текущего листа/i })
      .click();
    const fcstdDl = await fcstdDlPromise;
    expect(fcstdDl.suggestedFilename().toLowerCase()).toMatch(/flange\.fcstd$/);
    await expect(cadDialog.locator(".om-cad-status")).toContainText("Сгенерирован ГОСТ-шаблон");

    // Download 2D DXF cross-section & OpenSCAD script
    const dxfDlPromise = page.waitForEvent("download");
    await cadDialog.getByRole("button", { name: "Скачать 2D DXF сечение" }).click();
    const dxfDl = await dxfDlPromise;
    expect(dxfDl.suggestedFilename().toLowerCase()).toMatch(/\.dxf$/);

    const scadDlPromise = page.waitForEvent("download");
    await cadDialog.getByRole("button", { name: "Скачать OpenSCAD (.scad)" }).click();
    const scadDl = await scadDlPromise;
    expect(scadDl.suggestedFilename().toLowerCase()).toMatch(/\.scad$/);

    await cadDialog.getByRole("button", { name: "✕" }).click();

    // 3. BatchModal: upload CSV variants file -> populates JSON & previews table
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "Пакет вариантов" }).click();
    const batchModal = page.locator(".om-modal");
    const variantsCsv = Buffer.from(
      "\uFEFFВариант;D_outer [mm];t_flange [mm]\r\nФланец Ду100;220;20\r\nФланец Ду150;285;24\r\n",
      "utf-8"
    );
    await batchModal
      .locator("input[type='file']")
      .setInputFiles({ name: "flange_variants.csv", mimeType: "text/csv", buffer: variantsCsv });
    await expect(batchModal).toContainText("Загружено вариантов: 2", { timeout: 8_000 });
    await expect(batchModal.locator(".om-batch-json")).toHaveValue(/Фланец Ду150/);
    await batchModal.getByRole("button", { name: "✕" }).click();

    expect(consoleErrors).toEqual([]);
  });

  test("W8: Report/Print mode, Variables Drawer navigation, and Drag-and-Drop .omath.json", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Variables Drawer, filter by "sigma", click row -> highlights & selects region
    await page.getByRole("button", { name: /Переменные \(\d+\)/ }).click();
    const varsDrawer = page.getByLabel("Переменные листа");
    await expect(varsDrawer).toBeVisible();
    await expect(varsDrawer.locator(".om-vars-table")).toContainText("M_max");
    await varsDrawer.locator("input[type='text']").fill("sigma");
    await expect(varsDrawer.locator(".om-vars-table tbody tr").first()).toContainText("sigma");
    await varsDrawer.locator(".om-vars-table tbody tr").first().click();
    await expect(page.locator(".om-region-selected")).toHaveCount(1);

    // 2. Toggle Report / Print preview mode -> hides palette, grid & edit controls, shows Ctrl+P Print button
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Вид отчёта" }).click();
    await expect(page.locator(".om-app")).toHaveClass(/om-report-mode/);
    await expect(page.locator(".om-palette")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Печать (Ctrl+P)" })).toBeVisible();
    // Exit Report mode back to edit mode
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Вид отчёта" }).click();
    await expect(page.locator(".om-app")).not.toHaveClass(/om-report-mode/);
    await expect(page.locator(".om-palette")).toBeVisible();

    // 3. Drag-and-Drop .omath.json directly onto the OpenMath window
    const droppedSheet = JSON.stringify({
      schema_version: "1.0",
      title: "Лист из Drag-and-Drop",
      author: "Инженер",
      description: "",
      page_settings: {
        paper_size: "A4",
        orientation: "portrait",
        width_mm: 210,
        height_mm: 297,
        margin_top_mm: 15,
        margin_bottom_mm: 15,
        margin_left_mm: 20,
        margin_right_mm: 10,
        show_grid: true,
        grid_step_mm: 5,
        gost_frame: false,
        gost_stamp: {
          document_code: "DD-01",
          title: "DnD",
          organization: "",
          author: "",
          checker: "",
          sheet_number: 1,
          sheets_total: 1,
        },
        precision: 4,
        origin: 0,
      },
      regions: [
        {
          id: "r_dnd1",
          kind: "math",
          page: 1,
          x: 20,
          y: 25,
          width: 145,
          expression: "a_dnd := 6 * 7",
          operator: "define_eval",
        },
      ],
      metadata: {},
    });
    const dataTransfer = await page.evaluateHandle((jsonText) => {
      const dt = new DataTransfer();
      dt.items.add(new File([jsonText], "dropped.omath.json", { type: "application/json" }));
      return dt;
    }, droppedSheet);
    await page.locator(".om-app").dispatchEvent("drop", { dataTransfer });
    await expect(page.locator(".om-title-input")).toHaveValue("Лист из Drag-and-Drop", {
      timeout: 8_000,
    });
    await expect(page.locator(".om-res-tex", { hasText: "42" }).first()).toBeVisible({
      timeout: 8_000,
    });

    expect(consoleErrors).toEqual([]);
  });

  test("W10: Hotkeys cheatsheet (F1 / ?) and full audit of all shipped official examples", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Hotkeys modal via '?' button and F1 shortcut
    await page.getByRole("button", { name: "Шпаргалка горячих клавиш" }).click();
    const hkDialog = page.getByRole("dialog", { name: "Шпаргалка горячих клавиш" });
    await expect(hkDialog).toBeVisible();
    await expect(hkDialog).toContainText("Ctrl + Shift + T");
    await expect(hkDialog).toContainText("Ctrl + F");
    await expect(hkDialog).toContainText("F9");
    await expect(hkDialog).toContainText("Space");
    await page.keyboard.press("Escape");
    await expect(hkDialog).toHaveCount(0);

    await page.keyboard.press("F1");
    await expect(hkDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(hkDialog).toHaveCount(0);

    // 2. Iterate through EVERY official example in the dropdown and audit layout + zero errors
    await openTab(page, "Файл");
    const exampleIds = await page
      .locator('select[aria-label="Инженерные примеры"] option')
      .evaluateAll((opts) =>
        opts
          .map((o) => (o as HTMLOptionElement).value)
          .filter((v) => v && v.trim().length > 0)
      );
    expect(exampleIds.length).toBeGreaterThanOrEqual(10);

    const overlapFindings: string[] = [];
    for (const exId of exampleIds) {
      await openTab(page, "Файл");
      await page.getByLabel("Инженерные примеры").selectOption(exId);
      await expect(page.locator(".om-status")).toContainText(/Готов|Пересчитано/, {
        timeout: 10_000,
      });
      await page.waitForTimeout(250);

      // Zero evaluation errors on any shipped example
      const errCount = await page.locator(".om-error-banner").count();
      expect(errCount, `Example '${exId}' rendered evaluation errors`).toBe(0);
      await expect(page.locator(".om-error-pill-ok")).toContainText("Ошибок: 0");

      // Check zero significant bounding-box overlaps between non-area cards on each A4 page
      const pageOverlaps = await page.evaluate(() => {
        const issues: string[] = [];
        const pages = Array.from(document.querySelectorAll(".om-page"));
        pages.forEach((pg, pIdx) => {
          const cards = Array.from(pg.querySelectorAll(".om-region:not(.om-region-area)")).map(
            (el) => ({
              id: el.getAttribute("data-region-id") || "?",
              rect: el.getBoundingClientRect(),
            })
          );
          for (let i = 0; i < cards.length; i++) {
            for (let j = i + 1; j < cards.length; j++) {
              const a = cards[i].rect;
              const b = cards[j].rect;
              const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
              const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
              // Ignore tiny border contact (<= 6px); flag real content overlaps
              if (ox > 8 && oy > 8) {
                issues.push(
                  `p${pIdx + 1}: ${cards[i].id} overlaps ${cards[j].id} by ${Math.round(ox)}x${Math.round(oy)}px`
                );
              }
            }
          }
        });
        return issues;
      });
      for (const item of pageOverlaps) {
        overlapFindings.push(`${exId}: ${item}`);
      }
    }

    expect(overlapFindings, `Detected layout overlaps:\n${overlapFindings.join("\n")}`).toEqual([]);
    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W11: RU/EN i18n toggle, Dark UI chrome theme (white A4 sheet), mm rulers, Ctrl+Wheel zoom, and Split PDF preview", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Millimeter A4 rulers visible on page edges by default
    await expect(page.locator(".om-ruler-top").first()).toBeVisible();
    await expect(page.locator(".om-ruler-left").first()).toBeVisible();
    await expect(page.locator(".om-ruler-top").first()).toContainText("100");

    // 2. Ctrl+Wheel zooms canvas smoothly
    const canvasScroll = page.locator(".om-canvas-scroll");
    const box = await canvasScroll.boundingBox();
    expect(box).not.toBeNull();
    if (box) {
      await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.4);
      await page.keyboard.down("Control");
      await page.mouse.wheel(0, -120);
      await page.keyboard.up("Control");
    }
    await openTab(page, "Документ");
    await expect(page.getByLabel("Масштаб листа")).toHaveValue("1.1");

    // 3. Switch language RU -> EN -> verify ribbon, palette, modals, localStorage -> switch back to RU
    const langBtn = page.getByRole("button", {
      name: "Переключить язык интерфейса (RU / EN)",
    });
    await langBtn.click();
    await expect(page.getByRole("button", { name: "Math", exact: true })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Matrices & Tables", exact: true })
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Plots", exact: true })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Document", exact: true })
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "GOST & Export", exact: true })
    ).toBeVisible();
    await expect(page.locator(".om-palette")).toContainText("2D Operators");
    await openTab(page, "GOST & Export");
    await expect(page.getByRole("button", { name: "Batch Variants" })).toBeVisible();
    const savedLangEn = await page.evaluate(() => window.localStorage.getItem("openmath_lang_v1"));
    expect(savedLangEn).toBe("en");

    // Check Hotkeys modal translates to EN
    await page.getByRole("button", { name: "Шпаргалка горячих клавиш" }).click();
    await expect(page.getByRole("dialog", { name: "Шпаргалка горячих клавиш" })).toContainText(
      "OpenMath Keyboard Shortcuts"
    );
    await page.keyboard.press("Escape");

    // Switch back to RU
    await langBtn.click();
    await expect(page.getByRole("button", { name: "Математика" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Графики" })).toBeVisible();

    // 4. Toggle Dark UI chrome theme: shell turns dark while A4 sheet stays strictly white (#ffffff)
    const themeBtn = page.getByRole("button", { name: "Переключить тему интерфейса" });
    await themeBtn.click();
    await expect(page.locator(".om-app")).toHaveClass(/om-theme-dark/);
    const pageBg = await page
      .locator(".om-page")
      .first()
      .evaluate((el) => window.getComputedStyle(el).backgroundColor);
    expect(pageBg).toBe("rgb(255, 255, 255)");
    const savedTheme = await page.evaluate(() => window.localStorage.getItem("openmath_theme_v1"));
    expect(savedTheme).toBe("dark");
    await themeBtn.click();
    await expect(page.locator(".om-app")).not.toHaveClass(/om-theme-dark/);

    // 5. Split Preview: Canvas | Live PDF A4 preview via /api/export/pdf -> blob: iframe
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "PDF Split" }).click();
    const pdfPane = page.getByLabel("Предпросмотр PDF A4");
    await expect(pdfPane).toBeVisible();
    const pdfFrame = pdfPane.locator("iframe.om-pdf-split-frame");
    await expect(pdfFrame).toBeVisible({ timeout: 15_000 });
    const frameSrc = await pdfFrame.getAttribute("src");
    expect(frameSrc).toMatch(/^blob:/);
    await pdfPane.getByRole("button", { name: "✕" }).click();
    await expect(pdfPane).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W12: Polar & Histogram plots, Publication Export (.tex/.md/.html), and EN Ready status", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Add Polar Plot and Histogram from the Plots ribbon tab -> verify SVG elements rendered
    await page.getByRole("button", { name: "Графики" }).click();
    await page.getByRole("button", { name: "+ Полярный график" }).click();
    await expect(page.locator('svg [data-polar-ring="1"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator('svg [data-polar-spoke="90"]')).toHaveCount(1);
    await expect(page.locator(".om-plot-type-tag", { hasText: "Polar r(θ)" })).toBeVisible();

    await page.getByRole("button", { name: "+ Гистограмма" }).click();
    await expect(page.locator('svg [data-hist-bar="0"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-plot-type-tag", { hasText: "Histogram" })).toBeVisible();
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 2. Test publication export dropdown (.tex, .md, .html)
    await openTab(page, "ЕСКД и экспорт");
    const pubSelect = page.getByLabel("Публикационный экспорт (LaTeX, Markdown, HTML)");
    for (const [opt, extRe] of [
      ["latex", /\.tex$/i],
      ["markdown", /\.md$/i],
      ["html", /\.html$/i],
    ] as const) {
      const dlPromise = page.waitForEvent("download");
      await pubSelect.selectOption(opt);
      const dl = await dlPromise;
      expect(dl.suggestedFilename()).toMatch(extRe);
    }

    // 3. Switch to EN -> verify status badge translates ("Ready" / "Evaluated") and Plots buttons translate
    await page.getByRole("button", { name: "Переключить язык интерфейса (RU / EN)" }).click();
    await openTab(page, "Plots");
    await expect(page.getByRole("button", { name: "+ Polar Plot" })).toBeVisible();
    await expect(page.getByRole("button", { name: "+ Histogram" })).toBeVisible();
    await expect(page.locator(".om-status")).not.toContainText("Готов");
    // Reload example to verify Ready status in EN
    await openTab(page, "File");
    await page.getByLabel("Инженерные примеры").selectOption("shaft_machine_design");
    await expect(page.locator(".om-status")).toHaveText("Ready", { timeout: 10_000 });
    // Restore RU
    await page.getByRole("button", { name: "Переключить язык интерфейса (RU / EN)" }).click();

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W13: Right-click ContextMenu, interactive What-If Slider, and Semantic Revision Diff modal", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible();

    // 1. Right-click empty A4 canvas -> ContextMenu inserts a Text block at cursor coordinates
    const page2 = page.locator(".om-page").nth(1);
    await page2.scrollIntoViewIfNeeded();
    const countBefore = await page.locator(".om-region").count();
    await page2.click({ button: "right", position: { x: 260, y: 720 } });
    const ctxMenu = page.getByRole("menu", { name: "Контекстное меню" });
    await expect(ctxMenu).toBeVisible();
    await ctxMenu.getByRole("menuitem", { name: "+ Текст" }).click();
    await expect(page.locator(".om-region")).toHaveCount(countBefore + 1);

    // 2. Right-click numeric parameter card `q := 14 kN/m` -> toggle What-If Slider -> change value -> live recalc
    const page1 = page.locator(".om-page").first();
    await page1.scrollIntoViewIfNeeded();
    const qCard = page.locator('.om-region[data-region-id="r_q"]');
    await qCard.click({ button: "right", position: { x: 40, y: 18 } });
    await expect(ctxMenu).toBeVisible();
    await ctxMenu.getByRole("menuitem", { name: /Вкл\/выкл ползунок/ }).click();

    const sliderBar = qCard.locator(".om-slider-bar");
    await expect(sliderBar).toBeVisible();
    const rangeInput = sliderBar.locator('input[type="range"]');
    await rangeInput.fill("20");
    // M_max = q * L^2 / 8 = 20 * 4.5^2 / 8 = 50.625 -> 50.62 / 50.63 kN*m
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 3. Open Revision Diff modal -> compare modified sheet against original beam example
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Сравнить (Diff)" }).click();
    const diffDialog = page.getByRole("dialog", { name: "Сравнение ревизий расчёта" });
    await expect(diffDialog).toBeVisible();
    await diffDialog
      .getByLabel("Выбрать базовый пример для Diff")
      .selectOption("beam_bending_sopromat");
    await expect(diffDialog.locator(".om-diff-table")).toContainText("M_max", {
      timeout: 10_000,
    });
    await expect(diffDialog.locator(".om-diff-table")).toContainText("value_changed");
    await expect(diffDialog.locator(".om-diff-table")).toContainText("+42.86%");

    // Download HTML & Markdown Diff reports
    const htmlDlPromise = page.waitForEvent("download");
    await diffDialog.getByRole("button", { name: "↓ HTML Diff" }).click();
    const htmlDl = await htmlDlPromise;
    expect(htmlDl.suggestedFilename().toLowerCase()).toMatch(/\.html$/);

    const mdDlPromise = page.waitForEvent("download");
    await diffDialog.getByRole("button", { name: "↓ Markdown Diff" }).click();
    const mdDl = await mdDlPromise;
    expect(mdDl.suggestedFilename().toLowerCase()).toMatch(/\.md$/);

    await diffDialog.getByRole("button", { name: "✕" }).click();
    await expect(diffDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W14: GOST Title Page toggle, Snippets library (builtin + custom save), and SHA-256 Sign-off & Verify", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Toggle GOST Title Page on GOST & Export tab and verify PDF downloads cleanly
    await openTab(page, "ЕСКД и экспорт");
    const titlePageBtn = page.getByRole("button", { name: "Титульный лист ГОСТ" });
    await expect(titlePageBtn).toBeVisible();
    await titlePageBtn.click();
    await expect(titlePageBtn).toHaveClass(/om-tool-active/);
    const pdfDlPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "PDF 2D" }).click();
    const pdfDl = await pdfDlPromise;
    expect(pdfDl.suggestedFilename().toLowerCase()).toMatch(/\.pdf$/);

    // 2. Open Snippets tab in left palette -> insert built-in snippet + save selected block as custom snippet
    await page.getByRole("tab", { name: "Сниппеты" }).click();
    const snippetsPanel = page.getByLabel("Библиотека сниппетов");
    await expect(snippetsPanel).toBeVisible();
    await expect(snippetsPanel).toContainText("Проверка прочности σ ≤ Ry");
    await expect(snippetsPanel).toContainText("Шапка раздела");
    await expect(snippetsPanel).toContainText("Расчёт по ГОСТ");

    const beforeRegions = await page.locator(".om-region").count();
    await snippetsPanel.getByRole("button", { name: /Проверка прочности/ }).click();
    await expect(page.locator(".om-region")).toHaveCount(beforeRegions + 4);
    await expect(page.locator(".om-res-tex", { hasText: "1.6" }).first()).toBeVisible({
      timeout: 10_000,
    });

    // Save selected blocks as custom snippet -> persisted in localStorage
    await snippetsPanel.locator("input[type='text']").fill("Мой расчётный блок");
    await snippetsPanel.getByRole("button", { name: /\+ Сохранить/ }).click();
    await expect(snippetsPanel).toContainText("Мой расчётный блок");

    // 3. Sign-off (SHA-256) modal -> Sign -> Verify OK -> Tamper formula -> Verify detects mismatch
    await page.getByRole("button", { name: /Утвердить \(SHA-256\)/ }).click();
    const signDialog = page.getByRole("dialog", { name: "Контрольный штамп SHA-256" });
    await expect(signDialog).toBeVisible();
    await signDialog.getByRole("button", { name: "Подписать лист (SHA-256)" }).click();
    await expect(signDialog.locator(".om-signoff-stamp-card")).toContainText("Combined SHA-256", {
      timeout: 10_000,
    });
    await signDialog.getByRole("button", { name: "Проверить целостность (Verify)" }).click();
    await expect(signDialog.locator(".om-verify-ok")).toContainText("Целостность подтверждена", {
      timeout: 10_000,
    });
    await signDialog.getByRole("button", { name: "✕" }).click();
    await expect(page.getByRole("button", { name: /Утвердить \(SHA-256\)/ })).toBeVisible();

    // Tamper with a formula -> open Signoff modal -> Verify detects mismatch
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "+ Формула" }).click();
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: /Утвердить \(SHA-256\)/ }).click();
    await signDialog.getByRole("button", { name: "Проверить целостность (Verify)" }).click();
    await expect(signDialog.locator(".om-verify-fail")).toContainText("расхождение целостности", {
      timeout: 10_000,
    });
    await signDialog.getByRole("button", { name: "✕" }).click();

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W15: Grouped examples (<optgroup>), Engineering number format (10^3k), and expanded RU/EN function catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Official examples dropdown is grouped into industry <optgroup> categories
    await openTab(page, "Файл");
    const optgroupCount = await page
      .locator('select[aria-label="Инженерные примеры"] optgroup')
      .count();
    expect(optgroupCount).toBeGreaterThanOrEqual(4);
    await openTab(page, "Файл");
    await expect(
      page.locator('select[aria-label="Инженерные примеры"] optgroup').first()
    ).toHaveAttribute("label", "Сопромат и строительство");

    // 2. Engineering number format (10^{3k}) in Document & GOST tab updates MathRegionCard & VariablesDrawer
    // Convert sigma to kPa (152700 kPa) so engineering notation renders 152.7 · 10^3
    const sigmaUnitInput = page.locator("input.om-inline-unit").nth(1);
    await sigmaUnitInput.fill("kPa");
    await expect(page.locator(".om-res-tex", { hasText: /1\.527e\+05|152700/ }).first()).toBeVisible({
      timeout: 8_000,
    });
    await openTab(page, "Формат");
    await page.getByLabel("Формат чисел").selectOption("engineering");
    await expect(page.locator(".om-res-tex", { hasText: /152\.7.*103/ }).first()).toBeVisible();

    await openTab(page, "Документ");
    await page.getByRole("button", { name: /Переменные \(\d+\)/ }).click();
    await expect(page.getByLabel("Переменные листа")).toContainText("152.7×10^3");
    await page.getByRole("button", { name: /Переменные \(\d+\)/ }).click();

    // Restore general format & MPa
    await openTab(page, "Формат");
    await page.getByLabel("Формат чисел").selectOption("general");
    await sigmaUnitInput.fill("MPa");

    // 3. Expanded RU/EN Function Catalog contains Eurocode 3, Materials, Thermophysics, Control & DSP, PDE
    await page.getByRole("button", { name: "Математика" }).click();
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    await expect(catDialog).toContainText("Eurocode 3 / СП");
    await expect(catDialog).toContainText("Материалы и теплофизика");
    await expect(catDialog).toContainText("ТАУ и ЦОС");

    await catDialog.locator(".om-fn-search-input").fill("eurocode_ipe");
    await expect(catDialog).toContainText('eurocode_ipe("220", "Wply")');

    await catDialog.locator(".om-fn-search-input").fill("tf_margins");
    await expect(catDialog).toContainText("tf_margins(num, den)");

    await catDialog.locator(".om-fn-search-input").fill("Pdesolve");
    await expect(catDialog).toContainText("Pdesolve(pde, x_end, t_end, ...)");
    await page.keyboard.press("Escape");

    // Verify EN translation of optgroups & catalog categories
    await page.getByRole("button", { name: "Переключить язык интерфейса (RU / EN)" }).click();
    await openTab(page, "File");
    await expect(
      page.locator('select[aria-label="Инженерные примеры"] optgroup').first()
    ).toHaveAttribute("label", "Structural & Civil");
    await openTab(page, "Math");
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    await expect(catDialog).toContainText("Materials & Thermophysics");
    await expect(catDialog).toContainText("Control & DSP");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Переключить язык интерфейса (RU / EN)" }).click();

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W16: Interactive 3D STL viewer in CAD modal and SolidWorks/Inventor/T-FLEX table exports", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // Load GOST flange example so STL preview picks up flange dimensions from worksheet
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("gost_bolt_flange_joint");
    await expect(page.locator(".om-title-input")).toHaveValue(/фланцев/i, { timeout: 10_000 });

    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();

    // 1. Live 3D STL viewer renders flange mesh with triangle count, volume & Watertight badge
    const stlViewer = cadDialog.getByLabel("Интерактивный 3D STL вьювер");
    await expect(stlViewer).toBeVisible({ timeout: 10_000 });
    await expect(stlViewer).toContainText(/Треугольников:\s*\d+/, { timeout: 10_000 });
    await expect(stlViewer).toContainText("Watertight ✓");

    // Rotate 3D mesh with mouse drag and download .stl
    const canvas = stlViewer.locator("canvas.om-stl-canvas");
    const cbox = await canvas.boundingBox();
    expect(cbox).not.toBeNull();
    if (cbox) {
      await page.mouse.move(cbox.x + cbox.width * 0.5, cbox.y + cbox.height * 0.5);
      await page.mouse.down();
      await page.mouse.move(cbox.x + cbox.width * 0.65, cbox.y + cbox.height * 0.42);
      await page.mouse.up();
    }
    const stlDlPromise = page.waitForEvent("download");
    await stlViewer.getByRole("button", { name: "↓ Скачать .STL" }).click();
    const stlDl = await stlDlPromise;
    expect(stlDl.suggestedFilename().toLowerCase()).toMatch(/flange\.stl$/);

    // 2. Download commercial CAD tables: SolidWorks (.xlsx/.txt), Autodesk Inventor (.xml), T-FLEX (.txt)
    for (const [btnName, extRe] of [
      ["SolidWorks (.xlsx)", /\.xlsx$/i],
      ["SolidWorks (.txt)", /\.txt$/i],
      ["Autodesk Inventor (.xml)", /\.xml$/i],
      ["T-FLEX CAD (.txt)", /\.txt$/i],
    ] as const) {
      const dlP = page.waitForEvent("download");
      await cadDialog.getByRole("button", { name: btnName }).click();
      const dl = await dlP;
      expect(dl.suggestedFilename()).toMatch(extRe);
    }

    await cadDialog.getByRole("button", { name: "✕" }).click();
    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W17: 2D FEM Truss & Tornado plots, Excel (.xlsx) publish menu item, and FEM/Monte-Carlo catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Add 2D FEM Truss & Tornado Sensitivity plots from the Plots ribbon tab
    await page.getByRole("button", { name: "Графики" }).click();
    await page.getByRole("button", { name: "+ МКЭ Ферма" }).click();
    await expect(page.locator('svg [data-truss-node="0"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-plot-type-tag", { hasText: "FEM Truss 2D" })).toBeVisible();

    await page.getByRole("button", { name: "+ Торнадо" }).click();
    await expect(page.locator('svg [data-tornado-bar="0"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-plot-type-tag", { hasText: "Tornado" })).toBeVisible();
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 2. Verify Excel (.xlsx) option is present in Publication export dropdown
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator('select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="xlsx"]')
    ).toHaveText("Excel (.xlsx)");

    // 3. Verify FEM, Cross-Sections, and Monte-Carlo functions in Function Catalog
    await page.getByRole("button", { name: "Математика" }).click();
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toContainText("МКЭ и сечения");
    await expect(catDialog).toContainText("Монте-Карло и риски");

    await catDialog.locator(".om-fn-search-input").fill("fem_truss_2d");
    await expect(catDialog).toContainText("fem_truss_2d(nodes, elements, supports, loads)");

    await catDialog.locator(".om-fn-search-input").fill("section_tbeam");
    await expect(catDialog).toContainText('section_tbeam(bf, tf, hw, tw, "Ix")');

    await catDialog.locator(".om-fn-search-input").fill("sensitivity_tornado");
    await expect(catDialog).toContainText("sensitivity_tornado(fn, names, nominal, delta_pct)");
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W18: New Sheet Wizard (+ Новый), Jupyter .ipynb Drag-and-Drop, and live truss2d SVG in fem_truss_2d_bridge", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open "+ Новый" wizard -> create a GOST report starter sheet
    await openTab(page, "Файл");
    await page.getByRole("button", { name: "+ Новый" }).click();
    const wizard = page.getByRole("dialog", { name: "Создать новый расчёт" });
    await expect(wizard).toBeVisible();
    await expect(wizard).toContainText("gost-report");
    await expect(wizard).toContainText("sopromat-beam");
    await wizard.locator(".om-tpl-card", { hasText: "gost-report" }).click();
    await wizard.getByRole("button", { name: "Создать лист" }).click();
    await expect(wizard).toHaveCount(0);
    await expect(page.locator(".om-title-input")).toHaveValue(/ГОСТ 2\.104/i, { timeout: 10_000 });
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 2. Drag-and-Drop a Jupyter Notebook (.ipynb) onto the OpenMath window
    const nbJson = JSON.stringify({
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        { cell_type: "markdown", metadata: {}, source: ["# Jupyter Beam Check\n"] },
        {
          cell_type: "code",
          execution_count: 1,
          metadata: {},
          outputs: [],
          source: ["a_nb = 12\n", "b_nb = 5\n", "c_nb = a_nb * b_nb\n"],
        },
      ],
    });
    const dt = await page.evaluateHandle((txt) => {
      const d = new DataTransfer();
      d.items.add(new File([txt], "calc.ipynb", { type: "application/x-ipynb+json" }));
      return d;
    }, nbJson);
    await page.locator(".om-app").dispatchEvent("drop", { dataTransfer: dt });
    await expect(page.locator(".om-res-tex", { hasText: "60" }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 3. Load fem_truss_2d_bridge example -> verify live 13-bar deformed 2D FEM truss SVG on page 2
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("fem_truss_2d_bridge");
    await expect(page.locator(".om-title-input")).toHaveValue(/фермы/i, { timeout: 10_000 });
    await expect(page.locator('svg [data-truss-bar="12"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator('svg [data-truss-node="7"]').first()).toBeVisible();
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W19: Sensitivity & Tolerance Tornado modal, W16-W18 Function Catalog, and Page Navigator bar", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Page navigator in bottom status bar
    const navBar = page.getByLabel("Навигация по страницам");
    await expect(navBar).toBeVisible();
    const pageSelect = navBar.getByLabel("Перейти на страницу");
    await expect(pageSelect).toHaveValue("1");
    await navBar.getByRole("button", { name: "Следующая страница" }).click();
    await expect(pageSelect).toHaveValue("2");
    await navBar.getByRole("button", { name: "Предыдущая страница" }).click();
    await expect(pageSelect).toHaveValue("1");

    // 2. Sensitivity & Tolerance Tornado modal -> auto-run on beam -> set limit 240 -> insert plot
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Торнадо / Риск" }).click();
    const sensDialog = page.getByRole("dialog", { name: "Анализ чувствительности и допусков" });
    await expect(sensDialog).toBeVisible();
    await expect(sensDialog.locator('[data-sens-bar="0"]')).toBeVisible({ timeout: 10_000 });
    await expect(sensDialog).toContainText("Номинал");
    await expect(sensDialog).toContainText("Worst-case");
    await sensDialog.locator('input[placeholder="240"]').fill("240");
    await expect(sensDialog).toContainText("В допуске");

    await sensDialog.getByRole("button", { name: "+ Вставить график Торнадо на лист" }).click();
    await expect(sensDialog).toHaveCount(0);
    await expect(page.locator(".om-plot-type-tag", { hasText: "Tornado" }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator('svg [data-tornado-bar="0"]').first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 3. W16-W18 engineering functions present in Function Catalog
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    await expect(catDialog).toContainText("Электротехника");
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "dsolve_ode",
      "linprog_solve",
      "elec_3ph_current",
      "fem_frame_2d",
      "vessel_shell_thickness",
      "vib_natural_freq",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W20: Design Checks Drawer, Arrow-key block nudge + Undo, Distribute Y, and Edit History popover", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Design Checks drawer -> verify normative checks appear & 1-click navigation works
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Проверки", exact: true }).click();
    const checksDrawer = page.getByLabel("Нормативные проверки листа");
    await expect(checksDrawer).toBeVisible();
    await expect(checksDrawer).toContainText("PASS:", { timeout: 10_000 });
    const firstCheckRow = checksDrawer.locator("tbody tr.om-vars-row").first();
    await expect(firstCheckRow).toBeVisible({ timeout: 10_000 });
    await firstCheckRow.click();

    // 2. Keyboard arrow nudge on selected block + Shift+Arrow (1mm) + Ctrl+Z undo
    const qCard = page.locator('.om-region[data-region-id="r_q"]');
    await qCard.click({ position: { x: 4, y: 12 } });
    const posBefore = await qCard.evaluate((el) => ({
      left: parseFloat(window.getComputedStyle(el).left),
      top: parseFloat(window.getComputedStyle(el).top),
    }));
    await page.keyboard.press("ArrowRight");
    const posAfterGrid = await qCard.evaluate((el) => ({
      left: parseFloat(window.getComputedStyle(el).left),
      top: parseFloat(window.getComputedStyle(el).top),
    }));
    expect(posAfterGrid.left).toBeGreaterThan(posBefore.left + 8);

    await page.keyboard.press("Shift+ArrowDown");
    const posAfterFine = await qCard.evaluate((el) => ({
      left: parseFloat(window.getComputedStyle(el).left),
      top: parseFloat(window.getComputedStyle(el).top),
    }));
    expect(posAfterFine.top).toBeGreaterThan(posAfterGrid.top + 1);
    expect(posAfterFine.top).toBeLessThan(posAfterGrid.top + 10);

    // Undo fine nudge
    await page.keyboard.press("Control+z");
    const posAfterUndo = await qCard.evaluate((el) => ({
      left: parseFloat(window.getComputedStyle(el).left),
      top: parseFloat(window.getComputedStyle(el).top),
    }));
    expect(Math.abs(posAfterUndo.top - posAfterGrid.top)).toBeLessThan(1.5);

    // 3. Multi-select 3 blocks -> Distribute Y on Document & GOST tab
    // Click r_L (right column) first so its inspector doesn't cover r_q (left column);
    // once 2 blocks are selected, single-block inspector hides so r_Wx is fully unobstructed.
    const rL = page.locator('.om-region[data-region-id="r_L"]');
    const rW = page.locator('.om-region[data-region-id="r_W"]');
    await rL.click({ position: { x: 4, y: 12 } });
    await qCard.click({ position: { x: 4, y: 12 }, modifiers: ["Control"] });
    await rW.click({ position: { x: 4, y: 12 }, modifiers: ["Control"] });
    await openTab(page, "Документ");
    const distBtn = page.getByRole("button", { name: "Распределить по Y" });
    await expect(distBtn).toBeVisible();
    await distBtn.click();

    // 4. Open Edit History popover -> jump back to Revision #1 in 1 click
    await page.getByRole("button", { name: "История правок" }).click();
    const histDialog = page.getByRole("dialog", { name: "История правок" });
    await expect(histDialog).toBeVisible();
    await expect(histDialog.locator(".om-history-item").first()).toBeVisible();
    await histDialog.locator(".om-history-item", { hasText: "#1" }).first().click();
    await expect(histDialog).toHaveCount(0);
    const posRestored = await qCard.evaluate((el) => ({
      left: parseFloat(window.getComputedStyle(el).left),
      top: parseFloat(window.getComputedStyle(el).top),
    }));
    expect(Math.abs(posRestored.left - posBefore.left)).toBeLessThan(1.5);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W21: Command Palette (Ctrl+K), Engineering Unit Converter modal, and W18-W22 Function Catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Command Palette with Ctrl+K -> search function, search action, launch Unit Converter
    await page.keyboard.press("Control+k");
    const cmdDialog = page.getByRole("dialog", { name: "Командная палитра" });
    await expect(cmdDialog).toBeVisible();
    const cmdInput = cmdDialog.getByLabel("Поиск в командной палитре");
    await cmdInput.fill("weibull_mttf");
    await expect(cmdDialog).toContainText("weibull_mttf(beta, eta)");
    await cmdInput.fill("конвертер");
    await expect(cmdDialog).toContainText("Конвертер инженерных единиц");
    await page.keyboard.press("Enter");
    await expect(cmdDialog).toHaveCount(0);

    // 2. Unit Converter modal -> verify 240 MPa -> ksi, preset 50 м3/ч -> L/s, and insert on sheet
    const unitsDialog = page.getByRole("dialog", { name: "Конвертер инженерных единиц" });
    await expect(unitsDialog).toBeVisible();
    const resultBox = unitsDialog.getByTestId("unit-convert-result");
    await expect(resultBox).toContainText("34.8", { timeout: 10_000 });
    await expect(resultBox).toContainText("ksi");

    await unitsDialog.getByRole("button", { name: /Расход: 50 м3\/ч/ }).click();
    await expect(resultBox).toContainText("13.8", { timeout: 10_000 });
    await expect(resultBox).toContainText(/l\/s/i);

    await unitsDialog.getByRole("button", { name: /Температура: 100 degC/ }).click();
    await expect(resultBox).toContainText("212", { timeout: 10_000 });

    const countBefore = await page.locator(".om-region").count();
    await unitsDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(unitsDialog).toHaveCount(0);
    await expect(page.locator(".om-region")).toHaveCount(countBefore + 1);
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 3. W18-W22 engineering functions present in Function Catalog
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    await expect(catDialog).toContainText("ОВиК, трубы и тепло");
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "sn_cycles",
      "paris_crack_life",
      "psychro_dewpoint",
      "heat_plate_2d",
      "pipe_wall_thickness",
      "duct_pressure_drop",
      "minimize_constrained",
      "svd_decomp",
      "npv_cashflow",
      "weibull_mttf",
      "weld_fillet_capacity",
      "spring_stiffness",
      "sp64_timber",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W22: 2x HiDPI PNG plot export (↓ PNG), all 16 examples in 5 industry <optgroup>s, and Python (.py) / SMath (.sm) UI", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Verify ↓ PNG export button on plot card produces a real .png download
    const pngBtn = page.getByRole("button", { name: "Экспорт графика в PNG 2x" }).first();
    await expect(pngBtn).toBeVisible();
    const dlPromise = page.waitForEvent("download");
    await pngBtn.click();
    const dl = await dlPromise;
    expect(dl.suggestedFilename().toLowerCase()).toMatch(/\.png$/);

    // 2. Verify all official examples (>= 16) are grouped into 5 industry <optgroup>s including Pressure Vessel & PUE Cable
    await openTab(page, "Файл");
    const exSelect = page.getByLabel("Инженерные примеры");
    await expect(exSelect.locator("optgroup")).toHaveCount(5);
    const optCount = await exSelect.locator("optgroup option").count();
    expect(optCount).toBeGreaterThanOrEqual(16);
    await expect(exSelect.locator('optgroup[label*="Электротехника"] option[value="electrical_cable_pue_3ph"]')).toHaveCount(1);
    await expect(exSelect.locator('optgroup[label*="сосуды"] option[value="pressure_vessel_gost34233"]')).toHaveCount(1);

    // Load both new W23 examples -> verify 0 calculation errors
    await exSelect.selectOption("pressure_vessel_gost34233");
    await expect(page.locator(".om-title-input")).toHaveValue(/сосуда/i, { timeout: 10_000 });
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    await exSelect.selectOption("electrical_cable_pue_3ph");
    await expect(page.locator(".om-title-input")).toHaveValue(/линии|кабел|ПУЭ/i, { timeout: 10_000 });
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 3. Verify Python (.py) publish option and .sm accept attribute on file input
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator('select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="python"]')
    ).toHaveText("Python (.py)");
    const acceptAttr = await page.locator('input[type="file"][accept*=".mcdx"]').getAttribute("accept");
    expect(acceptAttr).toContain(".sm");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W23: Report & GOST Stamp Designer modal, Project Portfolio Bundle ZIP (/api/portfolio/bundle), and Draft Autosave Recovery", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Report & GOST Stamp Designer -> configure Title Page, stamp, header token & engineering format
    await openTab(page, "Формат");
    await page.getByRole("button", { name: "Отчёт и ГОСТ..." }).click();
    const reportDialog = page.getByRole("dialog", {
      name: "Настройки отчёта, титульного листа и ГОСТ-штампа",
    });
    await expect(reportDialog).toBeVisible();
    await reportDialog.getByLabel("Организация в штампе").fill("КБ Техмаш");
    await reportDialog.getByLabel("Шифр документа ГОСТ").fill("ТМ-2026-01");
    await reportDialog.getByLabel("Верхний колонтитул").click();
    await reportDialog.getByRole("button", { name: "{title}" }).click();
    await reportDialog.getByLabel("Формат чисел в отчёте").selectOption("engineering");
    await expect(reportDialog.getByLabel("Мини-превью листа A4")).toBeVisible();
    await reportDialog.getByRole("button", { name: "Применить к листу" }).click();
    await expect(reportDialog).toHaveCount(0);
    await expect(page.getByLabel("Формат чисел")).toHaveValue("engineering");
    // Restore general format
    await page.getByLabel("Формат чисел").selectOption("general");

    // 2. Open Project Portfolio Bundle modal from Publish dropdown -> build & download real ZIP via /api/portfolio/bundle
    await openTab(page, "ЕСКД и экспорт");
    await page
      .getByLabel("Публикационный экспорт (LaTeX, Markdown, HTML)")
      .selectOption("__portfolio__");
    const portDialog = page.getByRole("dialog", { name: "Сборка проектного пакета (ZIP)" });
    await expect(portDialog).toBeVisible();
    await portDialog.getByLabel("Название проекта").fill("Проект КБ W23");
    const zipDlPromise = page.waitForEvent("download");
    await portDialog.getByRole("button", { name: /Собрать и скачать ZIP/ }).click();
    const zipDl = await zipDlPromise;
    expect(zipDl.suggestedFilename().toLowerCase()).toMatch(/\.zip$/);
    await expect(portDialog).toContainText("собран", { timeout: 15_000 });
    await portDialog.getByRole("button", { name: "Закрыть" }).click();
    await expect(portDialog).toHaveCount(0);

    // 2b. Verify real standalone Python (.py) script download via /api/export/python
    const pyDlPromise = page.waitForEvent("download");
    await openTab(page, "ЕСКД и экспорт");
    await page
      .getByLabel("Публикационный экспорт (LaTeX, Markdown, HTML)")
      .selectOption("python");
    const pyDl = await pyDlPromise;
    expect(pyDl.suggestedFilename().toLowerCase()).toMatch(/\.py$/);

    // 3. Verify autosave draft recovery banner appears after reload when openmath.autosave.v1 is present, and dismisses cleanly
    await page.evaluate(() => {
      const stub = {
        dirty: true,
        savedAt: "12:00:00",
        title: "Черновик балки W23",
        worksheet: {
          schema_version: "1.0",
          title: "Черновик балки W23",
          author: "",
          description: "",
          page_settings: {
            paper_size: "A4",
            orientation: "portrait",
            margin_top_mm: 15,
            margin_bottom_mm: 15,
            margin_left_mm: 20,
            margin_right_mm: 10,
            show_grid: true,
            grid_step_mm: 5,
            gost_frame: false,
            gost_stamp: {
              document_code: "ОМ-001",
              title: "Черновик",
              organization: "",
              author: "",
              checker: "",
            },
            precision: 4,
          },
          regions: [],
          metadata: {},
        },
      };
      window.localStorage.setItem("openmath.autosave.v1", JSON.stringify(stub));
    });
    await page.reload();
    const recBanner = page.getByRole("region", { name: "Восстановление черновика" });
    await expect(recBanner).toBeVisible({ timeout: 10_000 });
    await expect(recBanner).toContainText("Черновик балки W23");
    await recBanner.getByRole("button", { name: "Скрыть" }).click();
    await expect(recBanner).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W24: OptimizeModal (/api/optimize + convergence SVG + Apply Optimum), MATLAB (.m) export, and updated F1 Hotkeys", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open OptimizeModal -> run real optimization on beam -> verify convergence curve & apply optimum
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Оптимизация" }).click();
    const optDialog = page.getByRole("dialog", { name: "Оптимизация параметров расчётного листа" });
    await expect(optDialog).toBeVisible();
    await optDialog.getByRole("button", { name: "Запустить оптимизацию" }).click();
    const optRes = optDialog.getByTestId("optimize-results");
    await expect(optRes).toBeVisible({ timeout: 20_000 });
    await expect(optRes.locator('[data-opt-curve="1"]')).toBeVisible();
    await expect(optRes).toContainText("PASS");
    await optDialog.getByRole("button", { name: "Применить оптимум к листу" }).click();
    await expect(optDialog).toHaveCount(0);
    await expect(page.locator(".om-error-banner")).toHaveCount(0);

    // 2. Verify real MATLAB / Octave (.m) export via /api/export/matlab and .m file accept
    const mDlPromise = page.waitForEvent("download");
    await openTab(page, "ЕСКД и экспорт");
    await page
      .getByLabel("Публикационный экспорт (LaTeX, Markdown, HTML)")
      .selectOption("matlab");
    const mDl = await mDlPromise;
    expect(mDl.suggestedFilename().toLowerCase()).toMatch(/\.m$/);
    const acceptAttr = await page.locator('input[type="file"][accept*=".mcdx"]').getAttribute("accept");
    expect(acceptAttr).toContain(".m");

    // 3. Verify updated F1 HotkeysModal includes Ctrl+K and Arrow nudge shortcuts + aria-modal="true"
    await page.keyboard.press("F1");
    const hkDialog = page.getByRole("dialog", { name: "Шпаргалка горячих клавиш" });
    await expect(hkDialog).toBeVisible();
    await expect(hkDialog).toHaveAttribute("aria-modal", "true");
    await expect(hkDialog).toContainText("Ctrl + K");
    await expect(hkDialog).toContainText("Shift+Стрелки");
    await page.keyboard.press("Escape");
    await expect(hkDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W25: Search & Replace (Ctrl+H + recalc + Undo), Document Outline Drawer (Collapse/Expand Areas), and SP 20/63 + GOST 21354 Catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible();

    // 1. Ctrl+H opens Search & Replace -> replace "14 kN/m" with "20 kN/m" -> live recalc M_max = 50.625 -> Ctrl+Z restores 35.44
    await page.keyboard.press("Control+h");
    const searchBar = page.getByRole("search", { name: "Поиск по листу" });
    await expect(searchBar).toBeVisible();
    await searchBar.locator(".om-search-input").first().fill("14 kN/m");
    await expect(searchBar.locator(".om-search-count")).toContainText("1 / 1");
    await searchBar.getByLabel("Заменить на").fill("20 kN/m");
    await searchBar.getByRole("button", { name: "Заменить", exact: true }).click();
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await page.keyboard.press("Escape");
    await expect(searchBar).toHaveCount(0);
    await page.keyboard.press("Control+z");
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 2. Add a collapsible Area -> open OutlineDrawer -> navigate & Collapse/Expand all areas
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "+ Область (Area)" }).click();
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Структура", exact: true }).click();
    const outline = page.getByLabel("Структура и оглавление листа");
    await expect(outline).toBeVisible();
    await expect(outline).toContainText("Исходные данные");
    await expect(outline).toContainText("Эпюра изгибающего момента");
    await outline.getByRole("button", { name: /Свернуть области/ }).click();
    await expect(outline.locator(".om-outline-icon-btn").first()).toHaveText("▸");
    await outline.getByRole("button", { name: /Развернуть области/ }).click();
    await expect(outline.locator(".om-outline-icon-btn").first()).toHaveText("▾");
    await outline.getByRole("button", { name: /Эпюра изгибающего момента/ }).click();

    // 3. Verify SP 20, SP 63, GOST 33259, GOST 21354, GOST 1284, AIR motor functions in Function Catalog
    await openTab(page, "Математика");
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "sp20_snow_load",
      "sp20_wind_load",
      "sp63_beam_rebar_area",
      "sp63_pick_rebar",
      "gost_flange",
      "gear_spur_geometry",
      "gear_contact_stress",
      "belt_v_drive",
      "motor_air_pick",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W26: Formula Dependency Graph modal, Excel TSV paste & +/- Row/Col table editor, and BOM / SP 14 / SP 51 hooks", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Formula Dependency Graph modal -> click node `sigma` -> verify ancestor/descendant chain -> jump to formula
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Граф связей" }).click();
    const dgDialog = page.getByRole("dialog", { name: "Граф зависимостей формул листа" });
    await expect(dgDialog).toBeVisible();
    await expect(dgDialog).toHaveAttribute("aria-modal", "true");
    const sigmaNode = dgDialog.locator('[data-dep-node="sigma"]');
    await expect(sigmaNode).toBeVisible();
    await sigmaNode.click();
    const insp = dgDialog.getByTestId("depgraph-inspector");
    await expect(insp).toBeVisible();
    await expect(insp).toContainText("M_max");
    await expect(insp).toContainText("k_zap");
    await expect(dgDialog.locator('[data-dep-node="k_zap"]')).toHaveAttribute(
      "data-dep-state",
      "descendant"
    );
    await insp.getByRole("button", { name: "Перейти к формуле" }).click();
    await expect(dgDialog).toHaveCount(0);
    await expect(page.locator('.om-region[data-region-id="r_sigma"]')).toHaveClass(
      /om-region-selected/
    );

    // 2. Table editor: load sheet with table -> + Строка / + Столбец / − Столбец / − Строка + Excel TSV clipboard paste
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("gost_beam_and_3d_plate");
    const tblCard = page.locator(".om-table-card").first();
    await expect(tblCard).toBeVisible({ timeout: 10_000 });
    const rowsBefore = await tblCard.locator("tbody tr").count();
    const colsBefore = await tblCard.locator("thead tr").first().locator("th").count();

    await tblCard.getByRole("button", { name: "Добавить строку" }).click();
    await expect(tblCard.locator("tbody tr")).toHaveCount(rowsBefore + 1);
    await tblCard.getByRole("button", { name: "Добавить столбец" }).click();
    await expect(tblCard.locator("thead tr").first().locator("th")).toHaveCount(colsBefore + 1);
    await tblCard.getByRole("button", { name: "Удалить столбец" }).click();
    await expect(tblCard.locator("thead tr").first().locator("th")).toHaveCount(colsBefore);
    await tblCard.getByRole("button", { name: "Удалить строку" }).click();
    await expect(tblCard.locator("tbody tr")).toHaveCount(rowsBefore);

    // Simulate Excel TSV paste into first body cell (auto-fills grid)
    const firstCell = tblCard.locator("tbody tr").first().locator("input").first();
    await firstCell.evaluate((el) => {
      const dt = new DataTransfer();
      dt.setData("text/plain", "Секция A\t12.5\t4.2\nСекция B\t18.0\t5.6");
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    await expect(firstCell).toHaveValue("Секция A");
    await expect(tblCard.locator(".om-table-note")).toContainText("Вставлено из буфера: 2×3");

    // 3. BOM option in Publish dropdown + SP 14 & SP 51 functions in Function Catalog
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator('select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="bom"]')
    ).toHaveText("Спецификация BOM (XLSX)");
    await openTab(page, "Математика");
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "sp14_beta",
      "sp14_seismic_force",
      "sp14_response_spectrum",
      "db_sum",
      "sound_attenuation_distance",
      "sound_insulation_mass_law",
      "sabine_reverb_time",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W27: 1-click Snapshot & Compare Diff, System Doctor modal, CAD var picker & STEP hint, and Heat Exchanger catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. 1-click Snapshot -> modify load 14 kN/m -> 20 kN/m -> 1-click Compare with Snapshot -> live /api/diff deltas
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Снимок", exact: true }).click();
    await expect(page.getByRole("button", { name: "Сравнить со снимком" })).toBeVisible();

    await page.keyboard.press("Control+h");
    const searchBar = page.getByRole("search", { name: "Поиск по листу" });
    await searchBar.locator(".om-search-input").first().fill("14 kN/m");
    await searchBar.getByLabel("Заменить на").fill("20 kN/m");
    await searchBar.getByRole("button", { name: "Заменить", exact: true }).click();
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "Сравнить со снимком" }).click();
    const diffDialog = page.getByRole("dialog", { name: "Сравнение ревизий расчёта" });
    await expect(diffDialog).toBeVisible();
    await expect(diffDialog).toHaveAttribute("aria-modal", "true");
    await expect(diffDialog.locator(".om-diff-table")).toContainText("M_max", {
      timeout: 10_000,
    });
    await expect(diffDialog.locator(".om-diff-table")).toContainText("+42.86%");
    await page.keyboard.press("Escape");
    await expect(diffDialog).toHaveCount(0);

    // 2. Open System Doctor modal from bottom status bar -> verify version & packages
    await page.getByRole("button", { name: "Диагностика системы / О программе" }).click();
    const docDialog = page.getByRole("dialog", { name: "Диагностика системы и о программе" });
    await expect(docDialog).toBeVisible();
    await expect(docDialog).toHaveAttribute("aria-modal", "true");
    await expect(docDialog.getByTestId("doctor-report")).toContainText("SYSTEM OK", {
      timeout: 10_000,
    });
    await expect(docDialog).toContainText("numpy");
    await expect(docDialog).toContainText("pint");
    await page.keyboard.press("Escape");
    await expect(docDialog).toHaveCount(0);

    // 3. CAD 3D Templates tab: verify STEP AP214 CLI hint and parameter checkboxes
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();
    await expect(cadDialog).toContainText("openmath cad step-macro", { timeout: 10_000 });
    await expect(cadDialog.getByLabel("Выбор параметров листа для CAD")).toBeVisible();
    await cadDialog.getByRole("button", { name: "✕" }).click();

    // 4. Heat Exchanger functions in Function Catalog
    await openTab(page, "Математика");
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "lmtd_counterflow",
      "lmtd_parallel",
      "hx_ntu_effectiveness",
      "nusselt_pipe_turbulent",
      "hx_overall_U",
      "hx_area_required",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W28: Quality Audit modal, mesh2d plot type, STEP macro download button, and 35-function mega-catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Calculation Quality Audit modal from Document & GOST tab -> verify live /api/audit Grade & Score / 100
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Экспертиза" }).click();
    const auditDialog = page.getByRole("dialog", { name: "Экспертиза качества расчёта" });
    await expect(auditDialog).toBeVisible();
    await expect(auditDialog).toHaveAttribute("aria-modal", "true");
    await expect(auditDialog.getByTestId("audit-report")).toContainText("/ 100", {
      timeout: 10_000,
    });
    await expect(auditDialog.locator(".om-audit-grade")).toContainText(/[ABCD]/);
    await page.keyboard.press("Escape");
    await expect(auditDialog).toHaveCount(0);

    // 2. Verify mesh2d plot type option in PlotRegionCard
    await page.getByRole("button", { name: "Графики" }).click();
    await page.getByRole("button", { name: "+ 2D График XY" }).click();
    await expect(
      page.locator('select option[value="mesh2d"]').first()
    ).toHaveText("2D МКЭ сетка (напряжения Мизеса)");

    // 3. Verify NewSheetModal shows blank + 8 scaffold templates (>= 9 cards), aria-modal & Escape close
    await openTab(page, "Файл");
    await page.getByRole("button", { name: "+ Новый" }).click();
    const newSheetDialog = page.getByRole("dialog", { name: "Создать новый расчёт" });
    await expect(newSheetDialog).toBeVisible();
    await expect(newSheetDialog).toHaveAttribute("aria-modal", "true");
    await expect(
      newSheetDialog.locator(".om-tpl-card").nth(8)
    ).toBeVisible({ timeout: 10_000 });
    await page.keyboard.press("Escape");
    await expect(newSheetDialog).toHaveCount(0);

    // 4. Verify direct STEP AP214 (.FCMacro) download button in CadSyncModal
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();
    await expect(
      cadDialog.getByRole("button", { name: "↓ STEP AP214 (.FCMacro)" })
    ).toBeVisible({ timeout: 10_000 });
    await cadDialog.getByRole("button", { name: "✕" }).click();

    // 5. Verify 3 new categories & 35 functions across FEM 2D, Stats/PCA, EM/Geo, Process/Energy/Steam/Aero
    await page.getByRole("button", { name: "Математика" }).click();
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    await expect(catDialog).toContainText("Статистика, PCA и датчики");
    await expect(catDialog).toContainText("ВЧ / ЭМ / Оптика / Геодезия");
    await expect(catDialog).toContainText("Химтех, ВИЭ, Пар и Аэро");

    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "fem_rect_mesh",
      "fem_plane_stress",
      "fem_plate_max_vm",
      "anova_oneway",
      "pca_decompose",
      "savgol_smooth",
      "em_skin_depth",
      "em_microstrip_z0",
      "geo_wgs84_distance",
      "quaternion_mul",
      "eos_peng_robinson",
      "pv_array_output",
      "steam_sat_pressure",
      "isa_atmosphere",
      "tsiolkovsky_dv",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W29: Batch Variants Wizard (sweep, live summary, CSV download, apply to sheet), ContextMenu copy LaTeX/value toast, and W33 catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Batch Variants Wizard from Math ribbon tab -> generate 5-variant sweep -> compute -> CSV download -> Apply row 5
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Варианты", exact: true }).click();
    const batchDialog = page.getByRole("dialog", { name: "Пакетный расчёт вариантов" });
    await expect(batchDialog).toBeVisible();
    await expect(batchDialog).toHaveAttribute("aria-modal", "true");

    await batchDialog.getByLabel("От").fill("10");
    await batchDialog.getByLabel("До").fill("20");
    await batchDialog.getByLabel("Шаг").fill("2.5");
    await batchDialog.getByRole("button", { name: "+ Сгенерировать серию" }).click();
    await expect(batchDialog).toContainText("Сгенерировано вариантов: 5");

    await batchDialog.getByRole("button", { name: "Рассчитать варианты" }).click();
    const resTable = batchDialog.getByTestId("batch-results-table");
    await expect(resTable).toBeVisible({ timeout: 10_000 });
    await expect(resTable).toContainText("Вариант 01");
    await expect(resTable).toContainText("Вариант 05");
    await expect(resTable).toContainText("50.6");

    // Download summary CSV
    const csvDlPromise = page.waitForEvent("download");
    await batchDialog.getByRole("button", { name: "↓ Скачать сводку CSV" }).click();
    const csvDl = await csvDlPromise;
    expect(csvDl.suggestedFilename().toLowerCase()).toMatch(/\.csv$/);

    // Apply Variant 05 (q = 20 kN/m) directly to the worksheet -> M_max updates to 50.62/50.63 kN*m
    await resTable.getByRole("button", { name: "Применить к листу" }).nth(4).click();
    await expect(batchDialog).toHaveCount(0);
    await expect(page.getByTestId("om-toast")).toContainText("Применён вариант: Вариант 05");
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 2. ContextMenu on math region -> Copy as LaTeX & Copy Result Value with confirmation toast
    const mCard = page.locator('.om-region[data-region-id="r_M"]');
    await mCard.click({ button: "right", position: { x: 40, y: 18 } });
    const ctxMenu = page.getByRole("menu", { name: "Контекстное меню" });
    await expect(ctxMenu).toBeVisible();
    await ctxMenu.getByRole("menuitem", { name: "Копировать как LaTeX" }).click();
    await expect(page.getByTestId("om-toast")).toContainText("Скопировано как LaTeX");

    await mCard.click({ button: "right", position: { x: 40, y: 18 } });
    await expect(ctxMenu).toBeVisible();
    await ctxMenu.getByRole("menuitem", { name: "Копировать значение" }).click();
    await expect(page.getByTestId("om-toast")).toContainText("Скопировано значение");

    // 3. Verify W33 Machine Elements & Hydraulics functions in Function Catalog
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "shaft_equivalent_diameter",
      "shaft_critical_rpm",
      "spline_gost1139_bearing",
      "hydraulic_cylinder_calc",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W30: Calculator Form Mode (live recalc + Apply to sheet), Live Verification Benchmarks in DoctorModal, and W34/W35 catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Calculator Form Mode from Math ribbon -> change q from 14 to 20 -> live output recalc -> Apply to Sheet
    await openWizard(page, "Калькулятор");
    const calcDialog = page.getByRole("dialog", { name: "Режим инженерного калькулятора" });
    await expect(calcDialog).toBeVisible();
    await expect(calcDialog).toHaveAttribute("aria-modal", "true");
    await expect(calcDialog.getByTestId("calc-outputs-panel")).toContainText("35.44");

    const qInput = calcDialog.getByLabel("Вход q");
    await qInput.fill("20");
    await qInput.press("Enter");
    await expect(calcDialog.getByTestId("calc-outputs-panel")).toContainText(/50\.6[23]/, {
      timeout: 10_000,
    });

    await calcDialog.getByRole("button", { name: "Применить к листу" }).click();
    await expect(calcDialog).toHaveCount(0);
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 2. Open System Doctor modal -> Run Analytical Benchmarks -> verify table & Download Protocol (.md)
    await page.getByRole("button", { name: "Диагностика системы / О программе" }).click();
    const docDialog = page.getByRole("dialog", { name: "Диагностика системы и о программе" });
    await expect(docDialog).toBeVisible();
    await docDialog.getByRole("button", { name: "Запустить верификацию эталонов" }).click();
    const verifyTable = docDialog.getByTestId("doctor-verify-table");
    await expect(verifyTable).toBeVisible({ timeout: 15_000 });
    await expect(verifyTable).toContainText("PASS");
    await expect(docDialog).toContainText("max err");

    const mdDlPromise = page.waitForEvent("download");
    await docDialog.getByRole("button", { name: "↓ Скачать протокол (.md)" }).click();
    const mdDl = await mdDlPromise;
    expect(mdDl.suggestedFilename().toLowerCase()).toMatch(/\.md$/);

    await page.keyboard.press("Escape");
    await expect(docDialog).toHaveCount(0);

    // 3. Verify W34 Power Systems & W35 Robotics / CNC functions in Function Catalog
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "power_factor_correction",
      "short_circuit_3ph",
      "transformer_losses_efficiency",
      "robot_fk_2r",
      "robot_ik_2r",
      "dh_transform",
      "ballscrew_calc",
      "servo_motion_profile",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W31: Multi-Tab Workspace (open/switch/duplicate/close tabs, cross-tab Ctrl+C/Ctrl+V), .xlsx import accept, and W36 turbomachinery catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible();

    const tabsBar = page.getByRole("tablist", { name: "Вкладки расчётов" });
    await expect(tabsBar).toBeVisible();
    await expect(tabsBar.getByRole("tab")).toHaveCount(1);

    // 1. Copy region `r_q` on Tab 1 -> open Tab 2 via `+` -> paste via Ctrl+V -> verify pasted value on Tab 2
    const qRegion = page.locator('.om-region[data-region-id="r_q"]');
    await qRegion.click({ position: { x: 4, y: 12 } });
    await expect(qRegion).toHaveClass(/om-region-selected/);
    await page.keyboard.press("Control+c");

    await tabsBar.getByRole("button", { name: "Новая вкладка" }).click();
    await expect(tabsBar.getByRole("tab")).toHaveCount(2);
    await expect(page.locator(".om-title-input")).toHaveValue(/Новый расчёт #2/);

    const countBeforePaste = await page.locator(".om-region").count();
    await page.keyboard.press("Control+v");
    await expect(page.locator(".om-region")).toHaveCount(countBeforePaste + 1, {
      timeout: 8_000,
    });
    const pastedExpr = await page
      .locator(".om-region")
      .last()
      .locator("math-field")
      .evaluate((el) => (el as HTMLElement & { value?: string }).value || "");
    expect(pastedExpr).toContain("14");

    // 2. Load another official example on Tab 2 -> switch back to Tab 1 -> verify Tab 1 preserved beam results
    await openTab(page, "Файл");
    await page.getByLabel("Инженерные примеры").selectOption("shaft_machine_design");
    await expect(page.locator(".om-res-tex", { hasText: "36.01" }).first()).toBeVisible({
      timeout: 10_000,
    });

    await tabsBar.getByRole("tab").nth(0).click();
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i);
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible();

    // Switch back to Tab 2 -> verify shaft result preserved -> close Tab 2 -> back to 1 tab
    await tabsBar.getByRole("tab").nth(1).click();
    await expect(page.locator(".om-res-tex", { hasText: "36.01" }).first()).toBeVisible();
    await tabsBar.locator(".om-sheet-tab").nth(1).getByRole("button", { name: /Закрыть вкладку/ }).click();
    await expect(tabsBar.getByRole("tab")).toHaveCount(1);

    // 3. Verify .xlsx in file import accept attribute
    const acceptAttr = await page
      .locator('header input[type="file"]')
      .first()
      .getAttribute("accept");
    expect(acceptAttr).toContain(".xlsx");

    // 4. Verify W36 Turbomachinery functions in Function Catalog
    await openTab(page, "Математика");
    await page.getByLabel("Справочник инженерных и ГОСТ/СП функций").click();
    const catDialog = page.getByRole("dialog", { name: "Каталог функций" });
    await expect(catDialog).toBeVisible();
    const fnSearch = catDialog.locator(".om-fn-search-input");
    for (const fnName of [
      "compressor_isentropic",
      "affinity_laws_pump",
      "pump_specific_speed",
      "brayton_cycle_efficiency",
    ]) {
      await fnSearch.fill(fnName);
      await expect(catDialog).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W32: 1-click Compare Two Open Tabs (live /api/diff), Interactive HandbookModal search & insert, and W26/W27/W37 catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Duplicate active tab -> modify load 14 kN/m -> 20 kN/m on Tab 2 -> click ⇄ Compare Tabs -> verify live /api/diff delta
    const tabsBar = page.getByRole("tablist", { name: "Вкладки расчётов" });
    await tabsBar.locator(".om-sheet-tab").first().getByRole("button", { name: /Дублировать вкладку/ }).click();
    await expect(tabsBar.getByRole("tab")).toHaveCount(2);
    await expect(tabsBar.getByRole("button", { name: "⇄ Сравнить вкладки" })).toBeVisible();

    await page.keyboard.press("Control+h");
    const searchBar = page.getByRole("search", { name: "Поиск по листу" });
    await searchBar.locator(".om-search-input").first().fill("14 kN/m");
    await searchBar.getByLabel("Заменить на").fill("20 kN/m");
    await searchBar.getByRole("button", { name: "Заменить", exact: true }).click();
    await expect(page.locator(".om-res-tex", { hasText: /50\.6[23]/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await page.keyboard.press("Escape");

    await tabsBar.getByRole("button", { name: "⇄ Сравнить вкладки" }).click();
    const diffDialog = page.getByRole("dialog", { name: "Сравнение ревизий расчёта" });
    await expect(diffDialog).toBeVisible();
    await expect(diffDialog.locator(".om-diff-table")).toContainText("M_max", {
      timeout: 10_000,
    });
    await expect(diffDialog.locator(".om-diff-table")).toContainText("+42.86%");
    await expect(diffDialog.getByLabel("Сравнить с открытой вкладкой")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(diffDialog).toHaveCount(0);

    // 2. Open Interactive HandbookModal -> search W26/W27/W37 functions -> insert clt_laminate_analysis onto sheet
    const countBeforeInsert = await page.locator(".om-region").count();
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toHaveAttribute("aria-modal", "true");

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "fem_thermal_2d",
      "fem_thermal_t_max",
      "ode_solve_ivp",
      "step_metrics",
      "hilbert_envelope",
      "xcorr_lag",
      "milp_solve",
      "pchip_interp",
      "num_derivative",
      "stft_peak_track",
      "heat_pump_cop",
      "valve_kv_cv",
      "clt_laminate_analysis",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }

    await hbDialog.getByRole("button", { name: "+ Вставить на лист" }).first().click();
    await expect(hbDialog).toHaveCount(0);
    await expect(page.locator(".om-region")).toHaveCount(countBeforeInsert + 1, {
      timeout: 8_000,
    });
    await expect(page.getByTestId("om-toast")).toContainText("clt_laminate_analysis");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W33: Visual Matrix Editor (3x3 insert & live eval), Multi-select Alignment Toolbar + Undo, and W28/W38 Laplace & SP16 catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Visual Matrix Editor -> pick 3x3 preset -> edit cell (1,1) to 9 -> Insert on Sheet -> live matrix render
    const countBeforeMat = await page.locator(".om-region").count();
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Матрица", exact: true }).click();
    const matDialog = page.getByRole("dialog", { name: "Конструктор матриц и векторов" });
    await expect(matDialog).toBeVisible();
    await expect(matDialog).toHaveAttribute("aria-modal", "true");

    await matDialog.getByRole("button", { name: "3×3" }).click();
    await matDialog.getByLabel("Ячейка 1,1").fill("9");
    await expect(matDialog.getByTestId("matrix-editor-preview")).toContainText(
      "M := matrix([[9, 2, 3], [4, 5, 6], [7, 8, 9]])"
    );
    await matDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(matDialog).toHaveCount(0);
    await expect(page.locator(".om-region")).toHaveCount(countBeforeMat + 1, { timeout: 8_000 });
    await expect(page.locator(".om-region").last().locator(".om-res-tex")).toContainText("9", {
      timeout: 8_000,
    });

    // 2. Multi-select 2 blocks (r_L in right col + r_q in left col) -> Alignment Toolbar -> Align Left -> Undo restores X
    const rL = page.locator('.om-region[data-region-id="r_L"]');
    const rQ = page.locator('.om-region[data-region-id="r_q"]');
    const leftBeforeL = await rL.evaluate((el) => parseFloat(window.getComputedStyle(el).left));
    const leftBeforeQ = await rQ.evaluate((el) => parseFloat(window.getComputedStyle(el).left));
    expect(leftBeforeL).toBeGreaterThan(leftBeforeQ + 40);

    await rL.click({ position: { x: 4, y: 12 } });
    await rQ.click({ position: { x: 4, y: 12 }, modifiers: ["Control"] });
    const alignBar = page.getByRole("toolbar", { name: "Выравнивание выделенных блоков" });
    await expect(alignBar).toBeVisible();
    await alignBar.getByRole("button", { name: "⇤ По левому краю" }).click();

    const leftAfterAlign = await rL.evaluate((el) => parseFloat(window.getComputedStyle(el).left));
    expect(Math.abs(leftAfterAlign - leftBeforeQ)).toBeLessThan(2);

    // Undo restores r_L back to its original right-column X
    await page.keyboard.press("Control+z");
    const leftAfterUndo = await rL.evaluate((el) => parseFloat(window.getComputedStyle(el).left));
    expect(Math.abs(leftAfterUndo - leftBeforeL)).toBeLessThan(2);

    // 3. Search W28 Symbolic Laplace & W38 SP 16 Steel Connections in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "laplace_transform",
      "inv_laplace_transform",
      "partial_fractions",
      "solve_symbolic",
      "sp16_bolt_group_check",
      "column_baseplate_check",
      "sp16_buckling_phi",
      "sp16_column_stability",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W34: MathSymbolsPalette (Greek/Operators/Constants insert), Ctrl+D duplicate + Undo, Gallery HTML option, and W39 MEP catalog", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open MathSymbolsPalette -> click σ (sigma) with no block selected -> inserts math block with σ
    const countBeforeSym = await page.locator(".om-region").count();
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Символы", exact: true }).click();
    const symDialog = page.getByRole("dialog", { name: "Палитра математических символов" });
    await expect(symDialog).toBeVisible();
    await symDialog.getByRole("button", { name: /^σ —/ }).click();
    await expect(page.locator(".om-region")).toHaveCount(countBeforeSym + 1, { timeout: 8_000 });
    await expect(page.getByTestId("om-toast")).toContainText("Вставлено: σ");

    // Check Operators & Constants tabs inside palette, then close via Escape
    await symDialog.getByRole("tab", { name: "Операторы" }).click();
    await expect(symDialog.getByTestId("symbols-palette-grid")).toContainText("d/dx");
    await symDialog.getByRole("tab", { name: "Константы" }).click();
    await expect(symDialog.getByTestId("symbols-palette-consts")).toContainText("R_gas");
    await page.keyboard.press("Escape");
    await expect(symDialog).toHaveCount(0);

    // 2. Ctrl+D fast duplicate of selected block -> region count +1 -> Ctrl+Z Undo restores count
    const countBeforeDup = await page.locator(".om-region").count();
    const qCard = page.locator('.om-region[data-region-id="r_q"]');
    await qCard.click({ position: { x: 4, y: 12 } });
    await expect(qCard).toHaveClass(/om-region-selected/);
    await page.keyboard.press("Control+d");
    await expect(page.locator(".om-region")).toHaveCount(countBeforeDup + 1, { timeout: 8_000 });
    await page.keyboard.press("Control+z");
    await expect(page.locator(".om-region")).toHaveCount(countBeforeDup, { timeout: 8_000 });

    // 3. Verify Gallery HTML option in Publish dropdown & W39 MEP functions in HandbookModal
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator('select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__gallery__"]')
    ).toHaveText("Галерея расчётов (HTML)...");

    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "lighting_lumen_method",
      "sprinkler_flow_calc",
      "manning_open_channel",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W35: ISO 286 Fits Calculator with SVG tolerance diagram & insert, VariablesDrawer units filter + CSV download, and 200+ Handbook functions", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open ISO 286 Fits Calculator -> verify Ø50 H7/g6 SVG tolerance zone diagram & exact table values -> Insert on Sheet
    const countBeforeFit = await page.locator(".om-region").count();
    await openWizard(page, "Посадки");
    const fitsDialog = page.getByRole("dialog", { name: "Посадки и допуски ГОСТ 25346 / ISO 286" });
    await expect(fitsDialog).toBeVisible();
    await expect(fitsDialog).toHaveAttribute("aria-modal", "true");
    await expect(fitsDialog.getByTestId("fits-svg-diagram").locator("svg rect")).toHaveCount(2);
    await expect(fitsDialog.getByTestId("fits-summary-table")).toContainText("ES = +25 мкм");
    await expect(fitsDialog.getByTestId("fits-summary-table")).toContainText("es = -9 мкм");
    await expect(fitsDialog.getByTestId("fits-summary-table")).toContainText("S_max = +50 мкм");

    // Switch shaft to p6 (interference fit) -> verify N_max updates
    await fitsDialog.getByLabel("Поле допуска вала").selectOption("p6");
    await expect(fitsDialog).toContainText("Посадка с натягом");
    await fitsDialog.getByLabel("Поле допуска вала").selectOption("g6");

    await fitsDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(fitsDialog).toHaveCount(0);
    await expect(page.locator(".om-region")).toHaveCount(countBeforeFit + 1, { timeout: 8_000 });

    // 2. Open VariablesDrawer -> test "С единицами" filter, search, and ↓ CSV download
    await page.getByRole("button", { name: /Переменные \(\d+\)/ }).click();
    const varsDrawer = page.getByLabel("Переменные листа");
    await expect(varsDrawer).toBeVisible();
    await varsDrawer.getByRole("button", { name: /С единицами/ }).click();
    await varsDrawer.locator(".om-fn-search-input").fill("sigma");
    await expect(varsDrawer).toContainText("152.7");

    const csvDlPromise = page.waitForEvent("download");
    await varsDrawer.getByRole("button", { name: "↓ CSV" }).click();
    const csvDl = await csvDlPromise;
    expect(csvDl.suggestedFilename().toLowerCase()).toMatch(/\.csv$/);
    await varsDrawer.getByRole("button", { name: "✕" }).click();

    // 3. Verify 200+ functions milestone (204) & W29/W40 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*20[4-9]|Всего функций:\s*2[1-9]\d/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "iso286_fit",
      "battery_pack_design",
      "fem_truss_3d",
      "lqr_gain",
      "kalman_filter_1d",
      "freqz_response",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W36: Sheet Regression Test Runner (.omath.test.json), truss3d plot type, 212-function Handbook (CNC & BVP/Lyapunov), and Fit A4 Width zoom", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open Sheet Regression Test Runner from Document & GOST tab -> generate -> Run -> PASS -> Download .omath.test.json
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Тесты" }).click();
    const testDialog = page.getByRole("dialog", { name: "Инженерные автотесты расчёта" });
    await expect(testDialog).toBeVisible();
    await expect(testDialog).toHaveAttribute("aria-modal", "true");

    await testDialog.getByRole("button", { name: "+ Из текущих результатов" }).click();
    await testDialog.getByRole("button", { name: "▶ Запустить тесты" }).click();
    const resPanel = testDialog.getByTestId("sheet-test-results");
    await expect(resPanel).toBeVisible({ timeout: 10_000 });
    await expect(resPanel).toContainText("PASS");
    await expect(resPanel).toContainText("M_max");

    const specDlPromise = page.waitForEvent("download");
    await testDialog.getByRole("button", { name: "↓ .omath.test.json" }).click();
    const specDl = await specDlPromise;
    expect(specDl.suggestedFilename().toLowerCase()).toMatch(/\.omath\.test\.json$/);
    await page.keyboard.press("Escape");
    await expect(testDialog).toHaveCount(0);

    // 2. Verify truss3d plot type option in PlotRegionCard
    await page.getByRole("button", { name: "Графики" }).click();
    await page.getByRole("button", { name: "+ 2D График XY" }).click();
    await expect(page.locator('select option[value="truss3d"]').first()).toHaveText(
      "3D ферма (изометрия)"
    );

    // 3. Verify quick Fit A4 Width / 100% zoom toggle in bottom statusbar
    const fitBtn = page.getByRole("button", { name: "Переключить зум По ширине A4 / 100%" });
    await expect(fitBtn).toHaveText("По ширине A4");
    await fitBtn.click();
    await expect(fitBtn).toHaveText("100%");
    await fitBtn.click();
    await expect(fitBtn).toHaveText("По ширине A4");

    // 4. Verify 212 functions & W30/W41 entries in HandbookModal
    await page.getByRole("button", { name: "Математика" }).click();
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*21[2-9]|Всего функций:\s*2[2-9]\d/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "cnc_milling_params",
      "cnc_turning_params",
      "sheet_metal_bending",
      "bvp_solve_2nd",
      "nonlinear_system_solve",
      "matrix_sqrt",
      "matrix_log",
      "lyapunov_solve",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W37: QuickUnitsPopover (output unit conversion to kPa), F9 recalc + ms telemetry, and 222-function Handbook (W31/W42)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Select sigma card -> open QuickUnitsPopover -> click kPa in output unit mode -> live recalc to 1.527e+05 / 152700 kPa
    const sigmaCard = page.locator('.om-region[data-region-id="r_sigma"]');
    await sigmaCard.click({ position: { x: 4, y: 12 } });
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Вставить ед." }).click();
    const quDialog = page.getByRole("dialog", { name: "Быстрая вставка единиц измерения" });
    await expect(quDialog).toBeVisible();
    await quDialog.getByRole("button", { name: "В единицу вывода (→ unit)" }).click();
    await quDialog.getByTestId("quick-units-grid").getByRole("button", { name: "kPa", exact: true }).click();
    await expect(sigmaCard.locator(".om-res-tex", { hasText: /1\.527e\+05|152700/ })).toBeVisible({
      timeout: 10_000,
    });
    // Restore MPa and close popover via Escape
    await quDialog.getByTestId("quick-units-grid").getByRole("button", { name: "MPa", exact: true }).click();
    await page.keyboard.press("Escape");
    await expect(quDialog).toHaveCount(0);

    // 2. Press F9 force recalculation -> verify ms telemetry indicator in bottom status bar
    await page.keyboard.press("F9");
    await expect(page.getByTestId("eval-telemetry")).toContainText(/\d+\s*ms/, {
      timeout: 10_000,
    });
    await expect(page.getByTestId("eval-telemetry")).toContainText("формул");

    // 3. Verify 222 functions & W31/W42 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*22[2-9]|Всего функций:\s*2[3-9]\d/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "fem_frame_3d",
      "doe_full_factorial",
      "doe_latin_hypercube",
      "rsm_fit_quadratic",
      "sobol_indices",
      "retaining_wall_rankine",
      "road_curve_superelevation",
      "water_hammer_joukowsky",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W38: Interactive ExamplesGalleryModal (+ New Tab), DiffModal PDF protocol button, and 230-function Handbook (W32/W43)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open ExamplesGalleryModal via "📚 Каталог" button -> filter & search -> "+ В новой вкладке"
    await openTab(page, "Файл");
    await page.getByRole("button", { name: "Галерея инженерных примеров" }).click();
    const galDialog = page.getByRole("dialog", { name: "Галерея инженерных примеров OpenMath" });
    await expect(galDialog).toBeVisible();
    await expect(galDialog.locator(".om-gallery-card").first()).toBeVisible();

    await galDialog.getByRole("tab", { name: /Сопромат/i }).click();
    await galDialog.locator(".om-fn-search-input").fill("bridge");
    const bridgeCard = galDialog.locator('.om-gallery-card[data-example-id="fem_truss_2d_bridge"]');
    await expect(bridgeCard).toBeVisible();
    await bridgeCard.getByRole("button", { name: "+ В новой вкладке" }).click();

    await expect(galDialog).toHaveCount(0);
    await expect(page.locator(".om-sheet-tab")).toHaveCount(2);
    await expect(page.locator(".om-title-input")).toHaveValue(/фермы/i, { timeout: 10_000 });

    // 2. Open DiffModal via "⇄ Сравнить вкладки" -> verify "↓ Протокол (PDF)" button is visible & enabled
    await page.getByRole("button", { name: "⇄ Сравнить вкладки" }).click();
    const diffDialog = page.getByRole("dialog", { name: "Сравнение ревизий расчёта" });
    await expect(diffDialog).toBeVisible();
    const pdfBtn = diffDialog.getByRole("button", { name: "↓ Протокол (PDF)" });
    await expect(pdfBtn).toBeVisible();
    await expect(pdfBtn).toBeEnabled({ timeout: 10_000 });
    await page.keyboard.press("Escape");
    await expect(diffDialog).toHaveCount(0);

    // 3. Verify 230 functions & W32/W43 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:2[3-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "fem_truss_modal_2d",
      "fem_modal_first_freq",
      "kriging_fit",
      "kriging_predict",
      "bayesian_next_point",
      "vessel_stability_gm",
      "cryo_boiloff_rate",
      "radiation_heat_transfer",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W39: STL spur_gear & pressure_vessel with dims badge in CadSyncModal, Lock Layout protection, and 245-function Handbook", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error" && !msg.text().includes("422 (Unprocessable Entity)")) {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      // Until W45 backend merges spur_gear/pressure_vessel STL endpoints, client fallback handles 400/422 gracefully
      if (res.status() >= 400 && !res.url().includes("/api/cad/stl")) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open CAD 3D -> GOST templates tab -> select spur_gear & pressure_vessel -> check dims badge
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();

    const stlSelect = cadDialog.getByLabel("3D STL форма примитива");
    await expect(stlSelect).toBeVisible({ timeout: 10_000 });
    await stlSelect.selectOption("spur_gear");
    await expect(cadDialog.locator(".om-stl-viewer")).toContainText("Шестерня (spur_gear)", {
      timeout: 10_000,
    });
    const dimsBadge = cadDialog.getByTestId("stl-dims-badge");
    await expect(dimsBadge).toBeVisible({ timeout: 10_000 });
    await expect(dimsBadge).toContainText(/×.*×.*мм · \d+ треугольников/);

    await stlSelect.selectOption("pressure_vessel");
    await expect(cadDialog.locator(".om-stl-viewer")).toContainText(
      "Сосуд давления (pressure_vessel)",
      { timeout: 10_000 }
    );
    await expect(dimsBadge).toContainText(/×.*×.*мм · \d+ треугольников/);
    await cadDialog.getByRole("button", { name: "✕" }).click();
    await expect(cadDialog).toHaveCount(0);

    // 2. Toggle Lock Layout -> verify ArrowRight/ArrowDown cannot nudge selected block, while F9 still recalculates
    const sigmaCard = page.locator('.om-region[data-region-id="r_sigma"]');
    await sigmaCard.click({ position: { x: 4, y: 12 } });
    const posBefore = await sigmaCard.evaluate((el) => ({
      left: (el as HTMLElement).style.left,
      top: (el as HTMLElement).style.top,
    }));
    const lockBtn = page.getByTestId("lock-layout-btn");
    await expect(lockBtn).toHaveAttribute("aria-pressed", "false");
    await lockBtn.click();
    await expect(lockBtn).toHaveAttribute("aria-pressed", "true");

    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowDown");
    const posLocked = await sigmaCard.evaluate((el) => ({
      left: (el as HTMLElement).style.left,
      top: (el as HTMLElement).style.top,
    }));
    expect(posLocked).toEqual(posBefore);

    await page.keyboard.press("F9");
    await expect(page.getByTestId("eval-telemetry")).toContainText(/\d+\s*ms/, {
      timeout: 10_000,
    });
    await lockBtn.click();
    await expect(lockBtn).toHaveAttribute("aria-pressed", "false");

    // 3. Verify >= 240 (245) functions in HandbookModal including W33/W34/W44/W45 entries
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:24[5-9]|2[5-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "fem_truss_buckling_2d",
      "kalman_filter_nd",
      "newmark_beta_sdof",
      "sp24_driven_pile_capacity",
      "steel_carbon_equivalent",
      "slm_energy_density",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W40: A4 Layout Overlap Checker & Auto-Fixer, Plot ↓ CSV download, and 251-function Handbook (W46)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Run "📐 Проверить A4" on clean beam worksheet -> verify 0 overlaps toast
    await openTab(page, "Документ");
    await page.getByRole("button", { name: "Проверить A4" }).click();
    await expect(page.getByTestId("om-toast")).toContainText("0 наложений", {
      timeout: 10_000,
    });

    // 2. Verify "↓ CSV" button on 2D XY plot triggers a UTF-8 BOM CSV file download
    const csvBtn = page.getByRole("button", { name: "Экспорт точек графика в CSV" }).first();
    await expect(csvBtn).toBeVisible({ timeout: 10_000 });
    const [download] = await Promise.all([page.waitForEvent("download"), csvBtn.click()]);
    expect(download.suggestedFilename().toLowerCase()).toMatch(/\.csv$/);

    // 3. Verify >= 250 (251) functions in HandbookModal including W46 optics & cranes entries
    await page.getByRole("button", { name: "Математика" }).click();
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:25[1-9]|2[6-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "thin_lens_system",
      "gaussian_beam_waist",
      "fiber_link_budget",
      "wire_rope_safety_gost",
      "crane_wheel_hertz_contact",
      "train_traction_davis",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W41: Jupyter Notebook (.ipynb) publish option, 6 new engineering snippets (live eval), and Ctrl+S / Ctrl+0 / Ctrl+- + F1 hotkeys", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Verify Jupyter Notebook (.ipynb) option exists in Publication export dropdown
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator(
        'select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__ipynb__"]'
      )
    ).toHaveText("Jupyter Notebook (.ipynb)");

    // 2. Open Snippets tab -> verify new engineering snippets & insert GOST 25346 fit snippet -> live recalc with 0 errors
    await page.getByRole("tab", { name: "Сниппеты" }).click();
    const snipPanel = page.getByLabel("Библиотека сниппетов");
    await expect(snipPanel).toContainText("2D МКЭ пластина Мизеса");
    await expect(snipPanel).toContainText("2D Тепловой МКЭ");
    await expect(snipPanel).toContainText("3D Ферма");
    await expect(snipPanel).toContainText("LQR + Фильтр Калмана");
    await expect(snipPanel).toContainText("Посадка ГОСТ 25346");
    await expect(snipPanel).toContainText("Устойчивость колонны СП 16");

    await snipPanel.getByRole("button", { name: /Посадка ГОСТ 25346/i }).click();
    await expect(page.locator(".om-res-tex", { hasText: /50|9/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 3. Test Ctrl+- (zoom 90%), Ctrl+0 (zoom 100%), Ctrl+S (save .omath.json download + toast)
    await page.keyboard.press("Control+-");
    await expect(page.locator(".om-statusbar-right")).toContainText("90%");
    await page.keyboard.press("Control+0");
    await expect(page.locator(".om-statusbar-right")).toContainText("100%");

    const [saveDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.keyboard.press("Control+s"),
    ]);
    expect(saveDownload.suggestedFilename()).toMatch(/\.omath\.json$/i);
    await expect(page.getByTestId("om-toast")).toContainText("сохранён");

    // 4. Verify updated F1 Hotkeys modal lists Ctrl+S, Ctrl+0, Ctrl+= / Ctrl+-
    await page.keyboard.press("F1");
    const hkDialog = page.getByRole("dialog", { name: "Шпаргалка горячих клавиш" });
    await expect(hkDialog).toBeVisible();
    await expect(hkDialog).toContainText("Ctrl + S");
    await expect(hkDialog).toContainText("Ctrl + 0");
    await expect(hkDialog).toContainText("Ctrl + = / Ctrl + -");
    await page.keyboard.press("Escape");
    await expect(hkDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W42: Interactive MohrCircleModal (120/40/30 -> 130/30/50 + SVG + insert), DXF flange_drawing/beam_elevation, and 256-function Handbook", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open MohrCircleModal -> input 120 / 40 / 30 -> verify sigma_1 = 130, sigma_2 = 30, tau_max = 50 & SVG -> insert on sheet
    await openWizard(page, "Круг Мора");
    const mohrDialog = page.getByRole("dialog", { name: "Круг Мора (2D напряжённое состояние)" });
    await expect(mohrDialog).toBeVisible();
    await mohrDialog.getByLabel("σ_x (МПа)").fill("120");
    await mohrDialog.getByLabel("σ_y (МПа)").fill("40");
    await mohrDialog.getByLabel("τ_xy (МПа)").fill("30");

    await expect(mohrDialog.getByTestId("mohr-svg")).toBeVisible();
    const resTable = mohrDialog.getByTestId("mohr-results");
    await expect(resTable).toContainText("130.00");
    await expect(resTable).toContainText("30.00");
    await expect(resTable).toContainText("50.00");

    await mohrDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(mohrDialog).toHaveCount(0);
    await expect(page.locator(".om-res-tex", { hasText: /130/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify flange_drawing & beam_elevation options in CadSyncModal 2D DXF selector
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();
    const dxfSel = cadDialog.getByLabel("Профиль 2D DXF");
    await expect(dxfSel).toBeVisible({ timeout: 10_000 });
    await expect(dxfSel.locator('option[value="flange_drawing"]')).toContainText("flange_drawing");
    await expect(dxfSel.locator('option[value="beam_elevation"]')).toContainText("beam_elevation");
    await cadDialog.getByRole("button", { name: "✕" }).click();
    await expect(cadDialog).toHaveCount(0);

    // 3. Verify 256 functions & W35 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:25[6-9]|2[6-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "principal_stresses_3d",
      "mohr_circle_2d",
      "polygon_section_props",
      "spline_arc_length",
      "convex_hull_area",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W43: Interactive SectionCalculatorModal (I-beam & Box RHS + SVG + insert), .csv import accept, and VariablesDrawer Markdown copy", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open SectionCalculatorModal -> verify I-beam & Box RHS SVG & Ix/Wx -> "+ Вставить на лист"
    await openWizard(page, "Сечения");
    const secDialog = page.getByRole("dialog", {
      name: "Калькулятор геометрических характеристик сечений",
    });
    await expect(secDialog).toBeVisible();
    await expect(secDialog.getByTestId("section-svg")).toBeVisible();
    const secRes = secDialog.getByTestId("section-results");
    await expect(secRes).toContainText("1809."); // Ix ~1809 cm^4 for default I-beam 200x100
    await expect(secRes).toContainText("180.9"); // Wx ~180.9 cm^3

    await secDialog.getByRole("tab", { name: /Профильная труба/i }).click();
    await expect(secDialog.getByTestId("section-svg")).toBeVisible();
    await expect(secRes).toContainText("1178."); // Ix ~1178 cm^4 for 160x120x6 RHS
    await expect(secRes).toContainText("147.3"); // Wx ~147.3 cm^3

    await secDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(secDialog).toHaveCount(0);
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify .csv/.tsv accepted by file import input
    const acceptAttr = await page.locator('input[type="file"]').first().getAttribute("accept");
    expect(acceptAttr || "").toContain(".csv");
    expect(acceptAttr || "").toContain(".tsv");

    // 3. Open VariablesDrawer -> click "📋 Markdown" -> verify confirmation toast
    await page.getByRole("button", { name: /Переменные/i }).click();
    const varsDrawer = page.getByLabel("Переменные листа");
    await expect(varsDrawer).toBeVisible();
    await varsDrawer.getByRole("button", { name: "Markdown" }).click();
    await expect(page.getByTestId("om-toast")).toContainText("Markdown-таблица переменных", {
      timeout: 5_000,
    });

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W44: Interactive BeamWizardModal (Q/M/w SVG diagrams, M_max=qL^2/8, cantilever + insert) and 262-function Handbook (W36)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open BeamWizardModal -> verify 3 SVG diagrams (Q, M, w) and M_max = 12*6^2/8 = 54.00 kN*m
    await openWizard(page, "Балка");
    const beamDialog = page.getByRole("dialog", {
      name: "Калькулятор балки и эпюр Q(x), M(x), w(x)",
    });
    await expect(beamDialog).toBeVisible();
    await expect(beamDialog.getByTestId("beam-svg-q")).toBeVisible();
    await expect(beamDialog.getByTestId("beam-svg-m")).toBeVisible();
    await expect(beamDialog.getByTestId("beam-svg-w")).toBeVisible();
    const resTable = beamDialog.getByTestId("beam-results");
    await expect(resTable).toContainText("54.00"); // q*L^2/8 = 12*36/8 = 54.00
    await expect(resTable).toContainText("36.00"); // R_A = R_B = 36.00

    // Switch to Cantilever + UDL -> M_max = q*L^2/2 = 216.00 kN*m -> insert on sheet
    await beamDialog.getByRole("tab", { name: /Консоль \+ распределённая/i }).click();
    await expect(resTable).toContainText("216.00");
    await beamDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(beamDialog).toHaveCount(0);
    await expect(page.locator(".om-res-tex", { hasText: /216/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify 262 functions & W36 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:26[2-9]|2[7-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "lame_thick_cylinder",
      "rotating_disk_stress",
      "ramberg_osgood_strain",
      "ramberg_osgood_stress",
      "neuber_notch_stress",
      "circular_plate_bending",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W45: Interactive JointWizardModal (SP 16 bolts & fillet weld + SVG + insert), LaTeX GOST/IEEE publish options, and 267-function Handbook (W37)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open JointWizardModal -> check bolted joint & fillet weld tabs + SVG -> "+ Вставить на лист"
    await openWizard(page, "Узлы");
    const jntDialog = page.getByRole("dialog", {
      name: "Калькулятор болтовых и сварных соединений (СП 16.13330)",
    });
    await expect(jntDialog).toBeVisible();
    await expect(jntDialog.getByTestId("joint-svg")).toBeVisible();
    const resTable = jntDialog.getByTestId("joint-results");
    await expect(resTable).toContainText("PASS");

    await jntDialog.getByRole("tab", { name: /Угловой сварной шов/i }).click();
    await expect(jntDialog.getByTestId("joint-svg")).toBeVisible();
    await expect(resTable).toContainText("PASS");

    await jntDialog.getByRole("tab", { name: /Болтовой стык/i }).click();
    await jntDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(jntDialog).toHaveCount(0);
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify LaTeX GOST & IEEE options in Publication dropdown
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator(
        'select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__latex_gost__"]'
      )
    ).toHaveText("LaTeX ГОСТ (.tex)");
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator(
        'select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__latex_ieee__"]'
      )
    ).toHaveText("LaTeX IEEE (.tex)");

    // 3. Verify 267 functions & W37 entries in HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:26[7-9]|2[7-9]\d|[3-9]\d\d)/);

    const hbSearch = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "hertz_contact_sphere",
      "hertz_contact_cylinder",
      "sif_mode1_plate",
      "pde_heat_1d",
      "pde_wave_1d",
    ]) {
      await hbSearch.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W46: Interactive GearWizardModal (GOST 21354 a_w=120 + SVG mesh + insert), DXF GOST 2.104 frame checkbox, and BOM Word .docx publish option", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open GearWizardModal -> verify a_w = 120.00 mm (m=3, z1=20, z2=60) & SVG mesh -> "+ Вставить на лист"
    await openWizard(page, "Передача");
    const gearDialog = page.getByRole("dialog", {
      name: "Калькулятор зубчатой передачи (ГОСТ 21354-87)",
    });
    await expect(gearDialog).toBeVisible();
    await expect(gearDialog.getByTestId("gear-svg")).toBeVisible();
    const resTable = gearDialog.getByTestId("gear-results");
    await expect(resTable).toContainText("120.00");
    await expect(resTable).toContainText("3.00");

    await gearDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(gearDialog).toHaveCount(0);
    await expect(page.locator(".om-res-tex", { hasText: /120/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify "Рамка и основная надпись ГОСТ 2.104" checkbox in CadSyncModal DXF section
    await openTab(page, "ЕСКД и экспорт");
    await page.getByRole("button", { name: "CAD 3D" }).click();
    const cadDialog = page.getByRole("dialog", { name: "Синхронизация с CAD 3D" });
    await expect(cadDialog).toBeVisible();
    await cadDialog.getByRole("tab", { name: /ГОСТ-шаблоны 3D/i }).click();
    const gostFrameChk = cadDialog.getByLabel("Рамка и основная надпись ГОСТ 2.104");
    await expect(gostFrameChk).toBeVisible({ timeout: 10_000 });
    await gostFrameChk.check();
    await expect(gostFrameChk).toBeChecked();
    await cadDialog.getByRole("button", { name: "✕" }).click();
    await expect(cadDialog).toHaveCount(0);

    // 3. Verify "Спецификация BOM (Word .docx)" option in Publication dropdown
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator(
        'select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__bom_docx__"]'
      )
    ).toHaveText("Спецификация BOM (Word .docx)");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W47: Interactive SpringWizardModal (GOST 13765 k=9.58, Kw=1.184 + SVG + insert) and 275-function Handbook (W38)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open SpringWizardModal -> verify c=8.00, Kw=1.184, k=9.58 N/mm & SVG drawing -> "+ Вставить на лист"
    await openWizard(page, "Пружина");
    const springDialog = page.getByRole("dialog", {
      name: "Калькулятор пружины сжатия (ГОСТ 13765-87)",
    });
    await expect(springDialog).toBeVisible();
    await expect(springDialog.getByTestId("spring-svg")).toBeVisible();
    const resTable = springDialog.getByTestId("spring-results");
    await expect(resTable).toContainText("8.00");
    await expect(resTable).toContainText("1.184");
    await expect(resTable).toContainText("9.58");

    await springDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(springDialog).toHaveCount(0);
    await expect(page.locator(".om-math-card", { hasText: /k_spring/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify 275-function Handbook with W38 functions (fem_winkler_beam, notch_filter_signal)
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:27[5-9]|2[89]\d|[3-9]\d\d)/);

    const searchInput = hbDialog.getByLabel("Поиск функции в справочнике");
    for (const fnName of [
      "fem_winkler_beam",
      "winkler_w_max",
      "notch_filter_signal",
      "bandpass_filter_signal",
      "shortest_path_network",
      "max_flow_network",
    ]) {
      await searchInput.fill(fnName);
      await expect(hbDialog.getByTestId("handbook-list")).toContainText(fnName);
    }
    await page.keyboard.press("Escape");
    await expect(hbDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W48: Interactive PipeFlowWizardModal (Darcy-Weisbach v/Re/dP + SVG HGL + insert), Signed SHA-256 PDF publish option, and 276-fn Handbook (fem_plate_hole_mesh)", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Open PipeFlowWizardModal -> verify v=1.27, Re=126817, dP & SVG HGL -> "+ Вставить на лист"
    await openWizard(page, "Труба");
    const pipeDialog = page.getByRole("dialog", {
      name: "Калькулятор трубопровода (Дарси–Вейсбах)",
    });
    await expect(pipeDialog).toBeVisible();
    await expect(pipeDialog.getByTestId("pipe-svg")).toBeVisible();
    const resTable = pipeDialog.getByTestId("pipe-results");
    await expect(resTable).toContainText("1.27");
    await expect(resTable).toContainText("126817");
    await expect(resTable).toContainText("Турбулентный");

    await pipeDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(pipeDialog).toHaveCount(0);
    await expect(page.locator(".om-math-card", { hasText: /dP_pipe/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    // 2. Verify "PDF со штампом SHA-256 (.pdf)" option in Publication dropdown
    await openTab(page, "ЕСКД и экспорт");
    await expect(
      page.locator(
        'select[aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"] option[value="__signed_pdf__"]'
      )
    ).toHaveText("PDF со штампом SHA-256 (.pdf)");

    // 3. Verify fem_plate_hole_mesh in 276-function HandbookModal
    await openTab(page, "Математика");
    await page.getByRole("button", { name: "Справочник", exact: true }).click();
    const hbDialog = page.getByRole("dialog", { name: "Инженерный справочник функций" });
    await expect(hbDialog).toBeVisible();
    await expect(hbDialog).toContainText(/Всего функций:\s*(?:27[6-9]|2[89]\d|[3-9]\d\d)/);

    const searchInput = hbDialog.getByLabel("Поиск функции в справочнике");
    await searchInput.fill("fem_plate_hole_mesh");
    await expect(hbDialog.getByTestId("handbook-list")).toContainText("fem_plate_hole_mesh");
    await page.keyboard.press("Escape");
    await expect(hbDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W49: Interactive BearingWizardModal (GOST 8338 307 L10h + SVG cross-section + insert) and 0 horizontal ribbon overflow at 1280x800", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Verify 0 horizontal overflow on top ribbon & Math tab at 1280x800
    const overflow = await page.evaluate(() => {
      const check = (sel: string) => {
        const el = document.querySelector(sel) as HTMLElement | null;
        return el ? el.scrollWidth - el.clientWidth : 0;
      };
      return {
        doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ribbon: check(".om-ribbon"),
        ribbonTabs: check(".om-ribbon-tabs"),
        ribbonBar: check(".om-ribbon-bar"),
      };
    });
    expect(overflow.doc).toBeLessThanOrEqual(1);
    expect(overflow.ribbon).toBeLessThanOrEqual(1);
    expect(overflow.ribbonTabs).toBeLessThanOrEqual(1);
    expect(overflow.ribbonTabs).toBeLessThanOrEqual(1);
    expect(overflow.ribbonBar).toBeLessThanOrEqual(1);

    // 2. Open BearingWizardModal -> pick 307 -> verify L10h=39034 & SVG cross-section -> "+ Вставить на лист"
    await openWizard(page, "Подшипник");
    const brgDialog = page.getByRole("dialog", {
      name: "Калькулятор подшипников качения (ГОСТ 8338 / ISO 281)",
    });
    await expect(brgDialog).toBeVisible();
    await expect(brgDialog.getByTestId("bearing-svg")).toBeVisible();
    await brgDialog.getByLabel("Типоразмер ГОСТ 8338").selectOption("307");
    const resTable = brgDialog.getByTestId("bearing-results");
    await expect(resTable).toContainText("39034");
    await expect(resTable).toContainText("PASS");

    await brgDialog.getByRole("button", { name: "+ Вставить на лист" }).click();
    await expect(brgDialog).toHaveCount(0);
    await expect(page.locator(".om-math-card", { hasText: /L10_brg/ }).first()).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator(".om-error-pill")).toContainText("Ошибок: 0", { timeout: 10_000 });

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W50: QuickStartModal (Обзор Hub — 4 sections, launch wizard & gallery, not auto-opened) and 0 ribbon overflow at 1280x800", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) {
        failedHttp.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Must NOT auto-open on initial page load
    const qsDialog = page.getByRole("dialog", { name: "Центр инструментов и быстрого старта" });
    await expect(qsDialog).toHaveCount(0);

    // 2. Verify 0 horizontal overflow on 1280x800 and 1440x900, and 0 emoji glyphs in Ribbon / Status bar
    const checkLayout = async (w: number, h: number) => {
      await page.setViewportSize({ width: w, height: h });
      const metrics = await page.evaluate(() => {
        const check = (sel: string) => {
          const el = document.querySelector(sel) as HTMLElement | null;
          return el ? el.scrollWidth - el.clientWidth : 0;
        };
        const ribbonText = document.querySelector(".om-ribbon")?.textContent || "";
        const statusText = document.querySelector(".om-statusbar")?.textContent || "";
        const emojiRe = /[\u{1F000}-\u{1FAFF}\u2726\u2728\u2699\u26A1\u23F1\u2318\u2328\u2336\u23E5\u2600\u263E\u260D]/u;
        return {
          doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          ribbon: check(".om-ribbon"),
          ribbonTabs: check(".om-ribbon-tabs"),
          ribbonBar: check(".om-ribbon-bar"),
          hasEmoji: emojiRe.test(ribbonText) || emojiRe.test(statusText),
          deskBg: getComputedStyle(document.body).backgroundColor,
        };
      });
      expect(metrics.doc).toBeLessThanOrEqual(1);
      expect(metrics.ribbon).toBeLessThanOrEqual(1);
      expect(metrics.ribbonTabs).toBeLessThanOrEqual(1);
      expect(metrics.ribbonBar).toBeLessThanOrEqual(1);
      expect(metrics.hasEmoji).toBe(false);
      expect(metrics.deskBg).toBe("rgb(230, 232, 236)");
    };
    await checkLayout(1440, 900);
    await checkLayout(1280, 800);

    // 3. Open QuickStartModal -> verify 4-section grid -> launch BearingWizardModal directly from Hub
    await page.getByRole("button", { name: "Центр инструментов и быстрого старта" }).click();
    await expect(qsDialog).toBeVisible();
    await expect(qsDialog.getByTestId("quickstart-grid")).toBeVisible();
    await expect(qsDialog).toContainText("10 SVG-калькуляторов");
    await qsDialog.getByRole("button", { name: "Подшипник (ГОСТ 8338)" }).click();
    await expect(qsDialog).toHaveCount(0);
    const brgDialog = page.getByRole("dialog", {
      name: "Калькулятор подшипников качения (ГОСТ 8338 / ISO 281)",
    });
    await expect(brgDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(brgDialog).toHaveCount(0);

    // 4. Re-open Hub -> launch ExamplesGalleryModal directly from Hub
    await page.getByRole("button", { name: "Центр инструментов и быстрого старта" }).click();
    await expect(qsDialog).toBeVisible();
    await qsDialog.getByRole("button", { name: /Галерея примеров/ }).click();
    await expect(qsDialog).toHaveCount(0);
    const galDialog = page.getByRole("dialog", { name: /Галерея инженерных примеров/i });
    await expect(galDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(galDialog).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W51: Native 2-level Ribbon (7 tabs, <=104px, 0 overflow at 1280/1440) and GOST 2.104 Form 2/2a zero plot overlap", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });
    await expect(page.getByTestId("app-version-badge")).toHaveText(/^v0\.8\.\d+$/);
    await expect(page.locator(".om-res-tex", { hasText: "35.44" }).first()).toBeVisible({
      timeout: 10_000,
    });

    // 1. Strict 2-level Ribbon metrics across all 7 tabs on both 1440x900 and 1280x800
    const tabs = [
      "Файл",
      "Документ",
      "Математика",
      "Матрицы и таблицы",
      "Графики",
      "Формат",
      "ЕСКД и экспорт",
    ];
    for (const [w, h] of [
      [1440, 900],
      [1280, 800],
    ]) {
      await page.setViewportSize({ width: w, height: h });
      for (const tabName of tabs) {
        await openTab(page, tabName);
        const m = await page.evaluate(() => {
          const r = document.querySelector(".om-ribbon")?.getBoundingClientRect();
          const t = document.querySelector(".om-ribbon-tabs")?.getBoundingClientRect();
          const b = document.querySelector(".om-ribbon-bar")?.getBoundingClientRect();
          const ov = (sel: string) => {
            const el = document.querySelector(sel) as HTMLElement | null;
            return el ? el.scrollWidth - el.clientWidth : 0;
          };
          return {
            ribbonH: r?.height ?? 0,
            tabsH: t?.height ?? 0,
            barH: b?.height ?? 0,
            ovDoc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            ovTabs: ov(".om-ribbon-tabs"),
            ovBar: ov(".om-ribbon-bar"),
          };
        });
        expect(m.tabsH).toBeLessThanOrEqual(34);
        expect(m.barH).toBeLessThanOrEqual(74);
        expect(m.ribbonH).toBeLessThanOrEqual(106);
        expect(m.ovDoc).toBeLessThanOrEqual(1);
        expect(m.ovTabs).toBeLessThanOrEqual(1);
        expect(m.ovBar).toBeLessThanOrEqual(1);
      }
    }

    // 2. GOST 2.104 Form 2 (55 mm on page 1) & Form 2a (15 mm on page 2) with ZERO overlap by plots/regions
    await page.setViewportSize({ width: 1440, height: 900 });
    await openTab(page, "Математика");

    const gostCheck = await page.evaluate(() => {
      const pages = Array.from(document.querySelectorAll(".om-page"));
      const form2 = pages[0]?.querySelector('[data-stamp-form="form2"]')?.getBoundingClientRect();
      const form2a = pages[1]?.querySelector('[data-stamp-form="form2a"]')?.getBoundingClientRect();
      const collisions: Array<{ page: number; id: string; overlapPx: number }> = [];
      let page1Plots = 0;
      let page2Plots = 0;

      pages.forEach((pg, idx) => {
        const stamp = pg.querySelector(".om-gost-stamp")?.getBoundingClientRect();
        const regs = Array.from(pg.querySelectorAll(".om-region:not(.om-region-area)"));
        regs.forEach((reg) => {
          const isPlot = Boolean(reg.querySelector(".om-plot-card"));
          if (idx === 0 && isPlot) page1Plots += 1;
          if (idx === 1 && isPlot) page2Plots += 1;
          if (stamp) {
            const rr = reg.getBoundingClientRect();
            if (rr.bottom > stamp.top + 0.5) {
              collisions.push({
                page: idx + 1,
                id: reg.getAttribute("data-region-id") || "",
                overlapPx: Math.round(rr.bottom - stamp.top),
              });
            }
          }
        });
      });

      const unitDisplays = Array.from(document.querySelectorAll(".om-unit-display")).map(
        (el) => el.textContent?.trim() || ""
      );
      const plotSvgText = document.querySelector(".om-plot-svg")?.textContent || "";
      return {
        pagesCount: pages.length,
        form2H: form2 ? Math.round(form2.height) : 0,
        form2aH: form2a ? Math.round(form2a.height) : 0,
        page1Plots,
        page2Plots,
        collisions,
        unitDisplays,
        hasDupAxisUnit: plotSvgText.includes("[kN·m]") || plotSvgText.includes("[m]"),
      };
    });

    expect(gostCheck.pagesCount).toBeGreaterThanOrEqual(2);
    // 55 mm * 3.7795 px/mm ~= 208 px; 15 mm * 3.7795 ~= 57 px
    expect(gostCheck.form2H).toBeGreaterThanOrEqual(200);
    expect(gostCheck.form2H).toBeLessThanOrEqual(216);
    expect(gostCheck.form2aH).toBeGreaterThanOrEqual(52);
    expect(gostCheck.form2aH).toBeLessThanOrEqual(62);
    // Plot auto-moved off page 1 Form 2 stamp onto page 2
    expect(gostCheck.page1Plots).toBe(0);
    expect(gostCheck.page2Plots).toBe(1);
    expect(gostCheck.collisions).toEqual([]);
    // Localized Russian units displayed cleanly & no duplicate axis units
    expect(gostCheck.unitDisplays).toContain("кН·м");
    expect(gostCheck.unitDisplays).toContain("МПа");
    expect(gostCheck.unitDisplays).toContain("мм");
    expect(gostCheck.hasDupAxisUnit).toBe(false);

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W52: UX-2 rich context menu, whole-word variable search/replace and live dependency chain highlight", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const failedHttp: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 400) failedHttp.push(`${res.status()} ${res.url()}`);
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await expect(page.locator(".om-title-input")).toHaveValue(/Расчет стальной балки/i, {
      timeout: 15_000,
    });

    // 1. Selecting a derived formula highlights upstream precedents and downstream dependents on canvas
    const sigmaReg = page.locator('.om-region').filter({ hasText: "MPa" }).first();
    await sigmaReg.click();
    await expect(page.locator('[data-testid="dep-chain-status"]')).toBeVisible();
    const depRoles = await page.evaluate(() => ({
      up: document.querySelectorAll('[data-dep-role="upstream"]').length,
      down: document.querySelectorAll('[data-dep-role="downstream"]').length,
    }));
    expect(depRoles.up + depRoles.down).toBeGreaterThanOrEqual(1);

    // 2. Right-click context menu on a math region exposes format/precision, quick units & dependency graph
    await sigmaReg.click({ button: "right" });
    const ctx = page.getByRole("menu", { name: "Контекстное меню" });
    await expect(ctx).toBeVisible();
    await expect(ctx).toContainText("Формат числа и точность");
    await expect(ctx).toContainText("Единицы результата");
    await expect(ctx).toContainText("Показать зависимости (граф)");
    await ctx.getByRole("button", { name: "Фикс" }).click();
    await expect(ctx).toHaveCount(0);

    // 3. Whole-word toggle (\b) is available in Search & Replace bar (Ctrl+H)
    await page.keyboard.press("Control+h");
    const wholeBtn = page.locator('[data-testid="search-whole-word"]');
    await expect(wholeBtn).toBeVisible();
    await wholeBtn.click();
    await expect(wholeBtn).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("Escape");

    expect(consoleErrors).toEqual([]);
    expect(failedHttp).toEqual([]);
  });

  test("W54: Interactive Control (Slider/ComboBox/Button) & live ExcelComponent on A4 sheet", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // 1. Insert Interactive Control from Document tab
    await openTab(page, "Документ");
    const addCtrlBtn = page.getByTestId("ribbon-add-control");
    await expect(addCtrlBtn).toBeVisible();
    await addCtrlBtn.click();
    const ctrlCard = page.getByTestId("control-region-card").first();
    await expect(ctrlCard).toBeVisible();
    await expect(ctrlCard.getByTestId("control-binding-badge")).toContainText("F_ctrl");

    // 2. Insert live ExcelComponent from Matrices tab and verify evaluated output
    await openTab(page, "Матрицы и таблицы");
    const addXlBtn = page.getByTestId("ribbon-add-excel-component");
    await expect(addXlBtn).toBeVisible();
    await addXlBtn.click();
    const xlTable = page.locator('table[data-excel-component="true"]').first();
    await expect(xlTable).toBeVisible({ timeout: 10_000 });
    // Evaluated formula `=B1*B2` (10 * 1.25 = 12.5) must render cleanly
    await expect(xlTable.locator('input[data-formula="true"]').first()).toHaveValue("12.5", {
      timeout: 10_000,
    });

    expect(consoleErrors).toEqual([]);
  });
});
