import type { Region, Worksheet } from "./types";

// 1 mm = 3.779527559 px at 96 DPI (exact 1-to-1 match with Mathcad Prime DIP)
export const PX_PER_MM = 96 / 25.4;

// GOST 2.104-2006 geometry (mm)
export const GOST_BORDER_TOP_MM = 5;
export const GOST_BORDER_RIGHT_MM = 5;
export const GOST_BORDER_BOTTOM_MM = 5;
export const GOST_BORDER_LEFT_MM = 20;
export const GOST_STAMP_FORM2_MM = 55; // Sheet 1
export const GOST_STAMP_FORM2A_MM = 15; // Sheets 2+
export const GOST_STAMP_CLEARANCE_MM = 5;

export function getPageSizeMm(ps: Worksheet["page_settings"]): { width: number; height: number } {
  return ps.orientation === "landscape"
    ? { width: 297, height: 210 }
    : { width: 210, height: 297 };
}

export function getGostStampHeightMm(pageNum: number, gostFrame: boolean): number {
  if (!gostFrame) return 0;
  return pageNum <= 1 ? GOST_STAMP_FORM2_MM : GOST_STAMP_FORM2A_MM;
}

/**
 * Maximum safe Y coordinate (mm from top of page) for the bottom edge of any region.
 * Strictly accounts for GOST 2.104 Form 2 (55 mm on page 1) and Form 2a (15 mm on page 2+) + bottom border + clearance.
 */
export function getPageSafeBottomMm(ps: Worksheet["page_settings"], pageNum: number): number {
  const { height: pageH } = getPageSizeMm(ps);
  if (ps.gost_frame) {
    const stampH = getGostStampHeightMm(pageNum, true);
    const footerPad = ps.footer_text ? 4 : 0;
    return pageH - GOST_BORDER_BOTTOM_MM - stampH - GOST_STAMP_CLEARANCE_MM - footerPad;
  }
  return pageH - Math.max(15, ps.margin_bottom_mm || 15);
}

/**
 * Conservative height estimate (mm) matching real rendered card dimensions so plots, tables,
 * solve blocks and equations never collide with GOST 2.104 title blocks.
 */
export function estimateRegionHeightMm(r: Region): number {
  if (r.kind === "area") return 14;
  if (r.kind === "control") return 18;
  if (r.kind === "plot") {
    const ptype = r.plot_type || "xy";
    const aspect =
      ptype === "quiver" || ptype === "contour" || ptype === "surface3d"
        ? 340 / 560
        : 320 / 560;
    const svgMm = Math.max(70, (r.width || 165) * aspect);
    // Plot toolbar (~6 mm) + outer card padding (~5 mm)
    return Math.ceil(svgMm + 11);
  }
  if (r.kind === "table") {
    return 24 + Math.max(1, r.rows.length) * 9;
  }
  if (r.kind === "solve") {
    const lines =
      Object.keys(r.guesses || {}).length + Math.max(1, (r.constraints || []).length);
    return Math.max(46, 22 + lines * 9 + 12);
  }
  if (r.kind === "program") {
    return 26 + Math.max(2, (r.program_code || "").split("\n").length) * 6.5;
  }
  if (r.kind === "text") {
    const rawLines = (r.text || "").split("\n");
    const wrappedLines = rawLines.reduce(
      (acc, ln) => acc + Math.max(1, Math.ceil(ln.length / Math.max(24, Math.floor((r.width || 165) / 2.6)))),
      0
    );
    const lineH = r.text_style === "title" ? 7.5 : r.text_style === "heading" ? 6.5 : 5.5;
    return 10 + wrappedLines * lineH;
  }
  // Math region (account for multi-row 2D matrices and fractions)
  const val = r.result?.value;
  if (Array.isArray(val) && val.length >= 2) {
    return Math.ceil(10 + Math.min(24, val.length) * 6.5);
  }
  const expr = r.latex || r.expression || "";
  const hasFrac = expr.includes("/") || expr.includes("\\frac");
  return hasFrac ? 19 : 14;
}

/**
 * Returns true if any visible region's estimated bottom edge exceeds the GOST 2.104 safe boundary.
 */
export function hasGostStampOverflow(
  regions: Region[],
  ps: Worksheet["page_settings"]
): boolean {
  if (!ps.gost_frame) return false;
  const collapsedAreas = regions.filter((r) => r.kind === "area" && r.area_collapsed);
  for (const r of regions) {
    const p = r.page || 1;
    const hidden =
      r.kind !== "area" &&
      collapsedAreas.some(
        (a) => (a.page || 1) === p && r.y > a.y && r.y < a.y + (a.area_height_mm ?? 70)
      );
    if (hidden) continue;
    const safeBottom = getPageSafeBottomMm(ps, p);
    if (r.y + estimateRegionHeightMm(r) > safeBottom + 0.5) {
      return true;
    }
  }
  return false;
}

/**
 * Automatic A4 + GOST 2.104 paginator.
 * Preserves horizontal multi-column pairs (same Y) and moves any overflowing plot, table,
 * solve block or equation intact to the next page while pushing down colliding blocks on the target page.
 */
export function paginateRegionsGost(
  regions: Region[],
  ps: Worksheet["page_settings"]
): Region[] {
  if (regions.length === 0) return regions;
  const topStart = ps.gost_frame ? 14 : Math.max(15, ps.margin_top_mm || 15);
  const step = Math.max(1, ps.grid_step_mm || 5);
  const snap = (v: number) => Math.round(v / step) * step;

  // Group regions by original page so authored intra-page rows (e.g. 2-column inputs) stay aligned,
  // while overflowing regions cleanly move to the next page and push down colliding blocks there.
  const sorted = [...regions].sort(
    (a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x
  );
  const placed: Region[] = [];

  // Track occupied boxes per page from spilled regions (to push down blocks on target page only when needed)
  const spilledBoxesByPage = new Map<
    number,
    Array<{ x0: number; x1: number; y0: number; y1: number }>
  >();
  const addSpilledBox = (pg: number, r: Region, h: number) => {
    const list = spilledBoxesByPage.get(pg) ?? [];
    list.push({ x0: r.x, x1: r.x + r.width, y0: r.y, y1: r.y + h });
    spilledBoxesByPage.set(pg, list);
  };
  const pushPastSpilled = (pg: number, x: number, w: number, y: number, h: number): number => {
    const list = spilledBoxesByPage.get(pg) ?? [];
    if (list.length === 0) return y;
    let curY = y;
    let changed = true;
    let guard = 0;
    while (changed && guard < 30) {
      changed = false;
      guard += 1;
      for (const b of list) {
        const horizOverlap = x < b.x1 - 2 && x + w - 2 > b.x0;
        const vertOverlap = curY < b.y1 + 4 && curY + h > b.y0 - 1;
        if (horizOverlap && vertOverlap) {
          curY = Math.ceil((b.y1 + 6) / step) * step;
          changed = true;
        }
      }
    }
    return curY;
  };

  let lastOrigPage = 1;
  let curPage = 1;
  let spillShift = 0;

  for (const r of sorted) {
    const origPage = r.page || 1;
    const h = estimateRegionHeightMm(r);

    if (origPage > lastOrigPage) {
      curPage = Math.max(curPage, origPage);
      spillShift = 0;
      lastOrigPage = origPage;
    }

    const didSpillFromPrev = curPage > origPage;
    const baseY = didSpillFromPrev ? Math.max(topStart, snap(r.y - spillShift)) : r.y;
    let targetY = pushPastSpilled(curPage, r.x, r.width, baseY, h);
    const wasPushed = targetY !== baseY;

    let safeBottom = getPageSafeBottomMm(ps, curPage);
    let spilledNow = didSpillFromPrev || wasPushed;
    if (targetY + h > safeBottom && targetY > topStart + 2) {
      curPage += 1;
      spilledNow = true;
      spillShift = Math.max(0, r.y - topStart);
      targetY = pushPastSpilled(curPage, r.x, r.width, topStart, h);
      safeBottom = getPageSafeBottomMm(ps, curPage);
      if (targetY + h > safeBottom && targetY > topStart + 2) {
        curPage += 1;
        targetY = topStart;
      }
    }

    const placedRegion: Region = { ...r, page: curPage, y: targetY };
    placed.push(placedRegion);
    if (spilledNow) {
      addSpilledBox(curPage, placedRegion, h);
    }
  }

  return placed;
}
