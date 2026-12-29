import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const { version } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));

const screens = [
  { width: 1280, height: 800 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];

function monitor(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

test("UI v5 | Семь вкладок, версия и сохранение темы на белом листе", async ({ page }) => {
  const errors = monitor(page);
  await page.goto("/");
  const shell = page.locator(".om-app");
  const theme = page.getByRole("button", { name: "Переключить тему интерфейса" });
  await expect(page.getByTestId("app-version-badge")).toHaveText("v" + version);
  await expect(shell).toHaveAttribute("data-theme", "light");
  await expect(theme).toHaveText("Светлая");
  await expect(page.locator(".om-res-tex").first()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);

  const tabs = page.locator(".om-tab-strip .om-tab");
  await expect(tabs).toHaveCount(7);
  for (const mode of ["light", "dark"]) {
    if (mode === "dark") await theme.click();
    await expect(shell).toHaveAttribute("data-theme", mode);
    for (const screen of screens) {
      await page.setViewportSize(screen);
      for (const tab of await tabs.all()) {
        await tab.click();
        await expect(tab).toHaveAttribute("aria-pressed", "true");
        const overflow = await page.evaluate(() => {
          const selectors = ["html", ".om-titlebar", ".om-ribbon", ".om-ribbon-tabs",
            ".om-ribbon-bar", ".om-statusbar"];
          return selectors.map((selector) => {
            const el = document.querySelector(selector)!;
            return { selector, extra: el.scrollWidth - el.clientWidth };
          }).filter(({ extra }) => extra !== 0);
        });
        expect(overflow, [mode, screen.width, await tab.innerText()].join(" ")).toEqual([]);
      }
    }
    await expect(page.locator(".om-page").first()).toHaveCSS("background-color", "rgb(255, 255, 255)");
  }
  await page.reload();
  await expect(theme).toHaveText("Темная");
  await expect(shell).toHaveAttribute("data-theme", "dark");
  await expect(page.locator(".om-canvas-scroll")).toHaveCSS("background-color", "rgb(30, 33, 38)");
  await expect(page.locator(".om-page").first()).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await theme.click();
  await expect(shell).toHaveAttribute("data-theme", "light");
  expect(await page.evaluate(() => localStorage.getItem("openmath_theme_v1"))).toBe("light");
  expect(errors).toEqual([]);
});

test("UI v5 | Справочник ГОСТ, область и значения узлов поверхности", async ({ page }) => {
  const errors = monitor(page);
  await page.goto("/");
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await button("Файл").click();
  await page.getByLabel("Инженерные примеры").selectOption("gost_beam_and_3d_plate");
  await expect(page.locator('[data-region-id="r_sigma"] .om-res-tex')).toContainText("218.3");
  await button("Математика").click();
  await button("Переключить тему интерфейса").click();
  const area = page.locator(".om-area-card").first();
  await expect(area).toBeVisible();
  await expect(area.locator(".om-area-toggle")).toHaveAttribute("aria-expanded", "true");
  await button("Сортамент ГОСТ").click();
  const catalog = page.locator(".om-gost-catalog");
  await expect(catalog.getByRole("tab")).toHaveCount(4);
  await expect(catalog).toHaveCSS("background-color", "rgb(45, 50, 59)");
  await expect(catalog.locator(".om-gost-item-btn").first()).toBeEnabled();
  await expect(catalog).toBeInViewport({ ratio: 1 });
  await catalog.getByRole("textbox").fill("M64");
  await expect(catalog.locator(".om-gost-item-btn").first()).toContainText("M64");
  await page.keyboard.press("Escape");
  await expect(button("Сортамент ГОСТ")).toBeFocused();

  const sigma = page.locator('[data-region-id="r_sigma"]');
  const initialTop = await sigma.evaluate((el) => el.offsetTop);
  await area.locator(".om-area-toggle").click();
  await expect(page.locator('[data-region-id="r_ry"]')).toHaveCount(0);
  await area.locator(".om-area-toggle").click();
  await expect(page.locator('[data-region-id="r_ry"]')).toBeVisible();
  await expect(page.locator('[data-region-id="r_dmat"] .om-res-tex')).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  expect(await sigma.evaluate((el) => el.offsetTop)).toBe(initialTop);
  const overlaps = await page.locator(".om-page").evaluateAll((pages) => pages.flatMap((paper) => {
    const stamp = paper.querySelector(".om-gost-stamp")!.getBoundingClientRect();
    const frame = paper.querySelector(".om-gost-frame")!.getBoundingClientRect();
    return Array.from(paper.querySelectorAll<HTMLElement>(".om-region")).filter((region) => {
      const box = region.getBoundingClientRect();
      return box.bottom > stamp.top || box.left < frame.left || box.right > frame.right || box.top < frame.top;
    }).map((region) => {
      const box = region.getBoundingClientRect();
      return { id: region.dataset.regionId, left: box.left - frame.left, right: frame.right - box.right,
        top: box.top - frame.top, stamp: stamp.top - box.bottom };
    });
  }));
  expect(overlaps).toEqual([]);
  const plot = page.locator('[data-region-id="r_plot_3d"]');
  const face = plot.locator("polygon[data-grid-x]").last();
  await face.scrollIntoViewIfNeeded();
  const point = await face.evaluate((polygon: SVGPolygonElement) => {
    const points = Array.from(polygon.points);
    const center = (axis: "x" | "y") => points.reduce((sum, p) => sum + p[axis], 0) / points.length;
    const p = new DOMPoint(center("x"), center("y")).matrixTransform(polygon.getScreenCTM()!);
    return { x: p.x, y: p.y };
  });
  await page.mouse.move(point.x, point.y);
  await expect(plot.locator(".om-plot-tooltip")).toContainText("мм");
  expect(errors).toEqual([]);
});
