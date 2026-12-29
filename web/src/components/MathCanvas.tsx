import React, { useEffect, useMemo, useRef, useState } from "react";
import { Copy, GripVertical, Lock } from "lucide-react";
import type { MathfieldElement } from "mathlive";
import {
  estimateRegionHeightMm,
  getGostStampHeightMm,
  getPageSafeBottomMm,
  GOST_BORDER_BOTTOM_MM,
  GOST_BORDER_LEFT_MM,
  GOST_BORDER_RIGHT_MM,
  GOST_BORDER_TOP_MM,
  PX_PER_MM,
} from "../gostLayout";
import type { Region, Worksheet } from "../types";
import { MathRegionCard, parseNumericDefinition } from "./MathRegionCard";
import type { ContextMenuState } from "./ContextMenu";
import {
  AreaRegionCard,
  ControlRegionCard,
  PlotRegionCard,
  ProgramRegionCard,
  SolveRegionCard,
  TableRegionCard,
  TextRegionCard,
} from "./OtherRegionCards";

export interface CanvasCursor {
  page: number;
  x: number;
  y: number;
}

interface MarqueeBox {
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

interface MathCanvasProps {
  worksheet: Worksheet;
  selectedIds: string[];
  searchMatchIds?: string[];
  overlapIds?: string[];
  upstreamIds?: string[];
  downstreamIds?: string[];
  autoFocusId: string | null;
  cursor: CanvasCursor | null;
  zoom: number;
  minPages: number;
  showRulers?: boolean;
  lockLayout?: boolean;
  sliderRegionIds?: Set<string>;
  onToggleSlider?: (id: string) => void;
  onOpenContextMenu?: (menu: ContextMenuState) => void;
  onVisiblePageChange: (page: number) => void;
  onZoomChange?: (nextZoom: number) => void;
  onSelect: (id: string | null, additive?: boolean) => void;
  onSelectMany: (ids: string[]) => void;
  onSetCursor: (pos: CanvasCursor | null) => void;
  onCreateAt: (page: number, x: number, y: number, kind?: "math" | "text", initialExpr?: string) => void;
  onUpdateRegion: (updated: Region, commitHistory?: boolean) => void;
  onMoveRegions: (updates: Array<{ id: string; x: number; y: number }>, commitHistory?: boolean) => void;
  onDuplicateRegion: (id: string) => void;
  onDeleteRegion: (id: string) => void;
  onFocusMathField: (mf: MathfieldElement | null) => void;
  onToggleAreaLock?: (areaId: string, password: string, lock: boolean) => Promise<void>;
  onTriggerControl?: (regionId: string, action: "change" | "click" | "reset", value?: string | number | boolean) => void;
}

function estHeightPx(r: Region): number {
  return Math.round(estimateRegionHeightMm(r) * PX_PER_MM);
}

export const MathCanvas: React.FC<MathCanvasProps> = ({
  worksheet,
  selectedIds,
  searchMatchIds = [],
  overlapIds = [],
  upstreamIds = [],
  downstreamIds = [],
  autoFocusId,
  cursor,
  zoom,
  minPages,
  showRulers = true,
  lockLayout = false,
  sliderRegionIds,
  onToggleSlider,
  onOpenContextMenu,
  onVisiblePageChange,
  onZoomChange,
  onSelect,
  onSelectMany,
  onSetCursor,
  onCreateAt,
  onUpdateRegion,
  onMoveRegions,
  onDuplicateRegion,
  onDeleteRegion,
  onFocusMathField,
  onToggleAreaLock,
  onTriggerControl,
}) => {
  const ps = worksheet.page_settings;
  const pageWmm = ps.orientation === "landscape" ? 297 : 210;
  const pageHmm = ps.orientation === "landscape" ? 210 : 297;
  const pageWpx = Math.round(pageWmm * PX_PER_MM);
  const pageHpx = Math.round(pageHmm * PX_PER_MM);
  const gridPx = Math.max(8, Math.round((ps.grid_step_mm || 5) * PX_PER_MM));

  const maxPage = Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1));
  const pages = Array.from({ length: maxPage }, (_, i) => i + 1);
  const selectedSet = new Set(selectedIds);
  const searchHitSet = new Set(searchMatchIds);
  const overlapSet = new Set(overlapIds);
  const upstreamSet = new Set(upstreamIds);
  const downstreamSet = new Set(downstreamIds);

  const [marquee, setMarquee] = useState<MarqueeBox | null>(null);
  const [snapGuides, setSnapGuides] = useState<{ page: number; xs: number[]; ys: number[] } | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // Ctrl + Mouse Wheel smooth zooming on canvas
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || !onZoomChange) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.1 : -0.1;
      const next = Math.max(0.5, Math.min(1.6, Math.round((zoom + delta) * 100) / 100));
      if (next !== zoom) {
        onZoomChange(next);
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoom, onZoomChange]);

  const topRulerMarks = useMemo(() => {
    const marks: number[] = [];
    for (let m = 0; m <= pageWmm; m += 5) marks.push(m);
    return marks;
  }, [pageWmm]);

  const leftRulerMarks = useMemo(() => {
    const marks: number[] = [];
    for (let m = 0; m <= pageHmm; m += 5) marks.push(m);
    return marks;
  }, [pageHmm]);

  const dragRef = useRef<{
    id: string;
    startX: number;
    startY: number;
    mode: "move" | "resize";
    origW: number;
    group: Array<{ id: string; origX: number; origY: number }>;
    latestSingle: Region;
    latestGroup: Array<{ id: string; x: number; y: number }>;
  } | null>(null);

  const startDrag = (
    e: React.MouseEvent,
    region: Region,
    mode: "move" | "resize"
  ) => {
    e.stopPropagation();
    e.preventDefault();
    if (lockLayout) {
      onSelect(region.id);
      return;
    }
    const isInGroup = selectedSet.has(region.id) && selectedIds.length > 1;
    if (!isInGroup) {
      onSelect(region.id);
    }
    const groupRegions =
      mode === "move" && isInGroup
        ? worksheet.regions.filter((r) => selectedSet.has(r.id) && (r.page || 1) === (region.page || 1))
        : [region];

    dragRef.current = {
      id: region.id,
      startX: e.clientX,
      startY: e.clientY,
      mode,
      origW: region.width,
      group: groupRegions.map((r) => ({ id: r.id, origX: r.x, origY: r.y })),
      latestSingle: region,
      latestGroup: groupRegions.map((r) => ({ id: r.id, x: r.x, y: r.y })),
    };

    const step = ps.show_grid ? ps.grid_step_mm || 5 : 1;
    const regionPage = region.page || 1;
    const maxYForRegion = (rItem: Region) => {
      const safeBot = getPageSafeBottomMm(ps, rItem.page || 1);
      const estH = estimateRegionHeightMm(rItem);
      return Math.max(12, safeBot - Math.min(estH, safeBot - 14));
    };
    const onMove = (ev: MouseEvent) => {
      const d = dragRef.current;
      if (!d) return;
      const dxMm = (ev.clientX - d.startX) / (PX_PER_MM * zoom);
      const dyMm = (ev.clientY - d.startY) / (PX_PER_MM * zoom);
      const minX = ps.gost_frame ? GOST_BORDER_LEFT_MM + 2 : 5;
      const maxRight = ps.gost_frame ? pageWmm - GOST_BORDER_RIGHT_MM - 2 : pageWmm - 5;
      if (d.mode === "move") {
        if (d.group.length > 1) {
          const maxGrpY = Math.max(12, getPageSafeBottomMm(ps, regionPage) - 16);
          d.latestGroup = d.group.map((g) => ({
            id: g.id,
            x: Math.max(minX, Math.min(maxRight - 30, Math.round((g.origX + dxMm) / step) * step)),
            y: Math.max(10, Math.min(maxGrpY, Math.round((g.origY + dyMm) / step) * step)),
          }));
          onMoveRegions(d.latestGroup, false);
        } else {
          const g = d.group[0];
          let nx = Math.max(
            minX,
            Math.min(maxRight - Math.min(region.width, 30), Math.round((g.origX + dxMm) / step) * step)
          );
          let ny = Math.max(
            10,
            Math.min(maxYForRegion(region), Math.round((g.origY + dyMm) / step) * step)
          );
          // Smart alignment snap guides against sibling regions on the same page
          const snapTol = 2.0;
          const rawX = g.origX + dxMm;
          const rawY = g.origY + dyMm;
          const gXs: number[] = [];
          const gYs: number[] = [];
          const siblings = worksheet.regions.filter(
            (r) => r.id !== region.id && (r.page || 1) === regionPage
          );
          let snappedX = false;
          let snappedY = false;
          for (const sib of siblings) {
            if (!snappedX && Math.abs(rawX - sib.x) <= snapTol) {
              nx = sib.x;
              gXs.push(sib.x);
              snappedX = true;
            } else if (!snappedX && Math.abs(rawX + region.width / 2 - (sib.x + sib.width / 2)) <= snapTol) {
              nx = Math.max(minX, Math.round((sib.x + sib.width / 2 - region.width / 2) * 10) / 10);
              gXs.push(sib.x + sib.width / 2);
              snappedX = true;
            } else if (!snappedX && Math.abs(rawX + region.width - (sib.x + sib.width)) <= snapTol) {
              nx = Math.max(minX, Math.round((sib.x + sib.width - region.width) * 10) / 10);
              gXs.push(sib.x + sib.width);
              snappedX = true;
            }
            if (!snappedY && Math.abs(rawY - sib.y) <= snapTol) {
              ny = sib.y;
              gYs.push(sib.y);
              snappedY = true;
            }
          }
          setSnapGuides(gXs.length > 0 || gYs.length > 0 ? { page: regionPage, xs: gXs, ys: gYs } : null);
          d.latestSingle = { ...region, x: nx, y: ny };
          onUpdateRegion(d.latestSingle, false);
        }
      } else {
        const nw = Math.max(40, Math.min(maxRight - region.x, Math.round((d.origW + dxMm) / step) * step));
        d.latestSingle = { ...region, width: nw };
        onUpdateRegion(d.latestSingle, false);
      }
    };

    const onUp = () => {
      const d = dragRef.current;
      dragRef.current = null;
      setSnapGuides(null);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (d) {
        if (d.mode === "move" && d.group.length > 1) {
          onMoveRegions(d.latestGroup, true);
        } else {
          onUpdateRegion(d.latestSingle, true);
        }
      }
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const pagePointFromEvent = (e: React.MouseEvent<HTMLDivElement>, pageNum: number): CanvasCursor => {
    const rect = e.currentTarget.getBoundingClientRect();
    const step = ps.show_grid ? ps.grid_step_mm || 5 : 1;
    const rawX = (e.clientX - rect.left) / (PX_PER_MM * zoom);
    const rawY = (e.clientY - rect.top) / (PX_PER_MM * zoom);
    const minX = ps.gost_frame ? 25 : 10;
    const maxY = Math.max(20, getPageSafeBottomMm(ps, pageNum) - 14);
    const x = Math.max(minX, Math.min(pageWmm - 45, Math.round(rawX / step) * step));
    const y = Math.max(10, Math.min(maxY, Math.round(rawY / step) * step));
    return { page: pageNum, x, y };
  };

  const startPageMarqueeOrCursor = (
    e: React.MouseEvent<HTMLDivElement>,
    pageNum: number,
    pageRegions: Region[]
  ) => {
    if (e.target !== e.currentTarget) return;
    e.stopPropagation();
    const active = document.activeElement as HTMLElement | null;
    if (active && active !== document.body && typeof active.blur === "function") {
      active.blur();
    }
    const pageEl = e.currentTarget;
    const rect = pageEl.getBoundingClientRect();
    const startPxX = (e.clientX - rect.left) / zoom;
    const startPxY = (e.clientY - rect.top) / zoom;
    const clickCursor = pagePointFromEvent(e, pageNum);
    let dragging = false;
    let curBox: MarqueeBox = { page: pageNum, x0: startPxX, y0: startPxY, x1: startPxX, y1: startPxY };

    const onMove = (ev: MouseEvent) => {
      const cx = (ev.clientX - rect.left) / zoom;
      const cy = (ev.clientY - rect.top) / zoom;
      if (!dragging && (Math.abs(cx - startPxX) > 6 || Math.abs(cy - startPxY) > 6)) {
        dragging = true;
        onSetCursor(null);
      }
      if (dragging) {
        curBox = { page: pageNum, x0: startPxX, y0: startPxY, x1: cx, y1: cy };
        setMarquee(curBox);
      }
    };

    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (dragging) {
        setMarquee(null);
        const minX = Math.min(curBox.x0, curBox.x1);
        const maxX = Math.max(curBox.x0, curBox.x1);
        const minY = Math.min(curBox.y0, curBox.y1);
        const maxY = Math.max(curBox.y0, curBox.y1);
        const hits = pageRegions
          .filter((r) => {
            const rx0 = r.x * PX_PER_MM;
            const ry0 = r.y * PX_PER_MM;
            const rx1 = rx0 + r.width * PX_PER_MM;
            const ry1 = ry0 + estHeightPx(r);
            return rx0 <= maxX && rx1 >= minX && ry0 <= maxY && ry1 >= minY;
          })
          .map((r) => r.id);
        onSelectMany(hits);
      } else {
        onSelect(null);
        onSetCursor(clickCursor);
      }
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  return (
    <div
      ref={scrollRef}
      className="om-canvas-scroll"
      onScroll={(event) => {
        const area = event.currentTarget;
        const first = area.querySelector(".om-page");
        if (!first) return;
        const midpoint = area.getBoundingClientRect().top + area.clientHeight / 2;
        const rect = first.getBoundingClientRect();
        const step = first.nextElementSibling
          ? first.nextElementSibling.getBoundingClientRect().top - rect.top
          : rect.height;
        const index = Math.round((midpoint - rect.top - rect.height / 2) / step);
        onVisiblePageChange(Math.min(maxPage, Math.max(1, index + 1)));
      }}
      onMouseDown={() => {
        onSelect(null);
      }}
    >
      <div
        className="om-pages-zoom-wrap"
        style={{
          transform: `scale(${zoom})`,
          transformOrigin: "top center",
        }}
      >
        {pages.map((pageNum) => {
          const pageRegions = worksheet.regions.filter((r) => (r.page || 1) === pageNum);
          const areas = pageRegions
            .filter((r) => r.kind === "area")
            .sort((a, b) => a.y - b.y);

          const areaChildCount = new Map<string, number>();
          for (const area of areas) {
            const hMm = area.area_height_mm ?? 70;
            const cnt = pageRegions.filter(
              (r) => r.id !== area.id && r.kind !== "area" && r.y > area.y && r.y < area.y + hMm
            ).length;
            areaChildCount.set(area.id, cnt);
          }

          const isHiddenByCollapsedArea = (r: Region): boolean => {
            if (r.kind === "area") return false;
            return areas.some((a) => {
              if (!a.area_collapsed) return false;
              const hMm = a.area_height_mm ?? 70;
              return r.y > a.y && r.y < a.y + hMm;
            });
          };

          const isHiddenOnPrintByArea = (r: Region): boolean => {
            if (r.kind === "area") return false;
            return areas.some((a) => {
              if (!a.area_hide_on_export) return false;
              const hMm = a.area_height_mm ?? 70;
              return r.y > a.y && r.y < a.y + hMm;
            });
          };

          const visualOffsetMm = (r: Region): number => {
            let offset = 0;
            for (const a of areas) {
              if (!a.area_collapsed || a.id === r.id) continue;
              const hMm = a.area_height_mm ?? 70;
              if (r.y >= a.y + hMm) {
                offset += Math.max(0, hMm - 14);
              }
            }
            return offset;
          };

          return (
            <div
              key={pageNum}
              data-page-num={pageNum}
              className={`om-page ${ps.show_grid ? "om-page-grid" : ""}`}
              style={{
                width: `${pageWpx}px`,
                minHeight: `${pageHpx}px`,
                backgroundSize: ps.show_grid ? `${gridPx}px ${gridPx}px` : undefined,
              }}
              onMouseDown={(e) => {
                if (e.button === 2) return;
                startPageMarqueeOrCursor(e, pageNum, pageRegions);
              }}
              onContextMenu={(e) => {
                if (!onOpenContextMenu) return;
                if (e.target !== e.currentTarget) return;
                e.preventDefault();
                e.stopPropagation();
                const pt = pagePointFromEvent(e, pageNum);
                onOpenContextMenu({
                  mode: "canvas",
                  clientX: e.clientX,
                  clientY: e.clientY,
                  page: pt.page,
                  xMm: pt.x,
                  yMm: pt.y,
                });
              }}
              onDoubleClick={(e) => {
                if (e.target === e.currentTarget) {
                  e.stopPropagation();
                  const pt = pagePointFromEvent(e, pageNum);
                  onSetCursor(null);
                  onCreateAt(pt.page, pt.x, pt.y, "math", "");
                }
              }}
            >
              {showRulers && (
                <>
                  <div className="om-ruler-top" aria-hidden="true">
                    {topRulerMarks.map((mmVal) => {
                      const isMajor = mmVal % 10 === 0;
                      return (
                        <span
                          key={mmVal}
                          className={`om-ruler-tick-h ${isMajor ? "om-ruler-major" : ""}`}
                          style={{ left: `${Math.round(mmVal * PX_PER_MM)}px` }}
                        >
                          {isMajor && mmVal > 0 && mmVal < pageWmm ? (
                            <i className="om-ruler-lbl-h">{mmVal}</i>
                          ) : null}
                        </span>
                      );
                    })}
                  </div>
                  <div className="om-ruler-left" aria-hidden="true">
                    {leftRulerMarks.map((mmVal) => {
                      const isMajor = mmVal % 20 === 0;
                      const isMid = mmVal % 10 === 0;
                      return (
                        <span
                          key={mmVal}
                          className={`om-ruler-tick-v ${
                            isMajor ? "om-ruler-major" : isMid ? "om-ruler-mid" : ""
                          }`}
                          style={{ top: `${Math.round(mmVal * PX_PER_MM)}px` }}
                        >
                          {isMajor && mmVal > 0 && mmVal < pageHmm ? (
                            <i className="om-ruler-lbl-v">{mmVal}</i>
                          ) : null}
                        </span>
                      );
                    })}
                  </div>
                </>
              )}
              {marquee && marquee.page === pageNum && (
                <div
                  className="om-marquee-rect"
                  style={{
                    left: `${Math.min(marquee.x0, marquee.x1)}px`,
                    top: `${Math.min(marquee.y0, marquee.y1)}px`,
                    width: `${Math.abs(marquee.x1 - marquee.x0)}px`,
                    height: `${Math.abs(marquee.y1 - marquee.y0)}px`,
                  }}
                />
              )}

              {snapGuides && snapGuides.page === pageNum && (
                <>
                  {snapGuides.xs.map((gx, gi) => (
                    <div
                      key={`sgx_${gi}`}
                      className="om-snap-guide-v"
                      style={{ left: `${Math.round(gx * PX_PER_MM)}px` }}
                      aria-hidden="true"
                    />
                  ))}
                  {snapGuides.ys.map((gy, gi) => (
                    <div
                      key={`sgy_${gi}`}
                      className="om-snap-guide-h"
                      style={{ top: `${Math.round(gy * PX_PER_MM)}px` }}
                      aria-hidden="true"
                    />
                  ))}
                </>
              )}

              {cursor && cursor.page === pageNum && (
                <div
                  className="om-mathcad-crosshair"
                  title="Печатайте формулу, нажмите «&quot;» для текста или кликните дважды"
                  style={{
                    left: `${Math.round(cursor.x * PX_PER_MM)}px`,
                    top: `${Math.round(cursor.y * PX_PER_MM)}px`,
                  }}
                >
                  +
                </div>
              )}
              {(ps.header_text || ps.header_date || ps.gost_stamp.organization) && (
                <div className={`om-page-header ${ps.gost_frame ? "om-page-header-gost" : ""}`}>
                  <span>{ps.header_text || (!ps.gost_frame ? worksheet.title : "")}</span>
                  <span>
                    {[ps.gost_stamp.organization, ps.header_date].filter(Boolean).join(" · ")}
                  </span>
                </div>
              )}

              {!ps.gost_frame && (ps.show_page_numbers !== false || ps.footer_text) && (
                <div className="om-page-footer">
                  <span>{ps.footer_text || ps.gost_stamp.organization || worksheet.author || ""}</span>
                  {ps.show_page_numbers !== false && (
                    <span>
                      Лист {pageNum} из {maxPage}
                    </span>
                  )}
                </div>
              )}

              {ps.gost_frame && (
                <div
                  className="om-gost-frame"
                  style={{
                    top: `${Math.round(GOST_BORDER_TOP_MM * PX_PER_MM)}px`,
                    right: `${Math.round(GOST_BORDER_RIGHT_MM * PX_PER_MM)}px`,
                    bottom: `${Math.round(GOST_BORDER_BOTTOM_MM * PX_PER_MM)}px`,
                    left: `${Math.round(GOST_BORDER_LEFT_MM * PX_PER_MM)}px`,
                  }}
                >
                  {pageNum === 1 ? (
                    <div
                      className="om-gost-stamp om-gost-stamp-form2"
                      data-stamp-form="form2"
                      style={{ height: `${Math.round(getGostStampHeightMm(1, true) * PX_PER_MM)}px` }}
                    >
                      <div className="om-gost-f2-left">
                        <div className="om-gost-f2-row om-gost-f2-blank">
                          <span /><span /><span /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-blank">
                          <span /><span /><span /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-blank">
                          <span /><span /><span /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-hdr">
                          <span>Изм.</span>
                          <span>Лист</span>
                          <span>№ докум.</span>
                          <span>Подп.</span>
                          <span>Дата</span>
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role">Разраб.</span>
                          <span className="om-gost-name">{ps.gost_stamp.author || worksheet.author || ""}</span>
                          <span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role">Пров.</span>
                          <span className="om-gost-name">{ps.gost_stamp.checker || ""}</span>
                          <span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role">Т.контр.</span>
                          <span className="om-gost-name" /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role" />
                          <span className="om-gost-name" /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role">Н.контр.</span>
                          <span className="om-gost-name" /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-sig">
                          <span className="om-gost-role">Утв.</span>
                          <span className="om-gost-name" /><span /><span />
                        </div>
                      </div>
                      <div className="om-gost-f2-main">
                        <div className="om-gost-f2-code">
                          {ps.gost_stamp.document_code || "ОМ-001"}
                        </div>
                        <div className="om-gost-f2-lower">
                          <div className="om-gost-f2-title">
                            {ps.gost_stamp.title || worksheet.title}
                          </div>
                          <div className="om-gost-f2-right">
                            <div className="om-gost-f2-lit-hdr">
                              <span>Лит.</span>
                              <span>Лист</span>
                              <span>Листов</span>
                            </div>
                            <div className="om-gost-f2-lit-val">
                              <span />
                              <strong>{pageNum}</strong>
                              <strong>{maxPage}</strong>
                            </div>
                            <div className="om-gost-f2-org">
                              {ps.gost_stamp.organization || ""}
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div
                      className="om-gost-stamp om-gost-stamp-form2a"
                      data-stamp-form="form2a"
                      style={{ height: `${Math.round(getGostStampHeightMm(pageNum, true) * PX_PER_MM)}px` }}
                    >
                      <div className="om-gost-f2a-left">
                        <div className="om-gost-f2-row om-gost-f2-blank">
                          <span /><span /><span /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-blank">
                          <span /><span /><span /><span /><span />
                        </div>
                        <div className="om-gost-f2-row om-gost-f2-hdr">
                          <span>Изм.</span>
                          <span>Лист</span>
                          <span>№ докум.</span>
                          <span>Подп.</span>
                          <span>Дата</span>
                        </div>
                      </div>
                      <div className="om-gost-f2a-code">
                        {ps.gost_stamp.document_code || "ОМ-001"}
                      </div>
                      <div className="om-gost-f2a-sheet">
                        <div className="om-gost-f2a-sheet-hdr">Лист</div>
                        <div className="om-gost-f2a-sheet-val">{pageNum}</div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="om-page-badge">
                {ps.paper_size} · ORIGIN={ps.origin ?? 0} · Стр. {pageNum}/{maxPage}
              </div>

              {/* 1-to-1 print margins guide matching GOST PDF exporter */}
              <div
                className="om-pdf-margin-guide"
                aria-label="Граница печатной области A4 ГОСТ PDF"
                style={{
                  top: `${Math.round((ps.gost_frame ? 12 : (ps.margin_top_mm ?? 15)) * PX_PER_MM)}px`,
                  right: `${Math.round((ps.gost_frame ? 10 : (ps.margin_right_mm ?? 10)) * PX_PER_MM)}px`,
                  bottom: `${Math.round((pageHmm - getPageSafeBottomMm(ps, pageNum)) * PX_PER_MM)}px`,
                  left: `${Math.round((ps.gost_frame ? 25 : (ps.margin_left_mm ?? 20)) * PX_PER_MM)}px`,
                }}
              >
                {!ps.gost_frame && (
                  <span className="om-pdf-margin-label">
                    Печать PDF (Лист {pageNum}/{maxPage})
                  </span>
                )}
              </div>

              {areas
                .filter((a) => !a.area_collapsed)
                .map((a) => {
                  const hMm = a.area_height_mm ?? 70;
                  const topMm = a.y - visualOffsetMm(a);
                  return (
                    <div
                      key={`area_box_${a.id}`}
                      className="om-area-boundary"
                      style={{
                        left: `${Math.round(a.x * PX_PER_MM)}px`,
                        top: `${Math.round(topMm * PX_PER_MM)}px`,
                        width: `${Math.round(a.width * PX_PER_MM)}px`,
                        height: `${Math.round(hMm * PX_PER_MM)}px`,
                      }}
                    />
                  );
                })}

              {pageRegions.map((region) => {
                if (isHiddenByCollapsedArea(region)) return null;
                const isSelected = selectedSet.has(region.id);
                const isPrimarySelected = selectedIds.length === 1 && selectedIds[0] === region.id;
                const isSearchHit = searchHitSet.has(region.id);
                const isOverlap = overlapSet.has(region.id);
                const isUpstream = !isSelected && upstreamSet.has(region.id);
                const isDownstream = !isSelected && downstreamSet.has(region.id);
                const hasError = Boolean(region.result && !region.result.ok);
                const displayY = Math.max(5, region.y - visualOffsetMm(region));
                const hiddenOnPrint = isHiddenOnPrintByArea(region);
                const sourceFmt = worksheet.metadata?.source_format;
                const isImportedSheet = sourceFmt === "mcdx" || sourceFmt === "xmcd";
                const isImportedMath = region.kind === "math" && isImportedSheet;
                const safeRightMm = pageWmm - (ps.gost_frame ? GOST_BORDER_RIGHT_MM + 2 : (ps.margin_right_mm ?? 6));
                const clampedXmm = isImportedSheet
                  ? Math.min(region.x, Math.max(10, safeRightMm - 36))
                  : region.x;
                const maxImportedWpx = Math.max(80, Math.round((safeRightMm - clampedXmm) * PX_PER_MM));
                return (
                  <div
                    key={region.id}
                    data-region-id={region.id}
                    data-dep-role={isUpstream ? "upstream" : isDownstream ? "downstream" : undefined}
                    data-hidden-on-export={hiddenOnPrint ? "true" : undefined}
                    className={`om-region ${region.kind === "area" ? "om-region-area" : ""} ${
                      hiddenOnPrint ? "om-print-hidden-by-area" : ""
                    } ${
                      isImportedMath ? "om-region-mcdx-inline" : ""
                    } ${
                      isSelected ? "om-region-selected" : ""
                    } ${isSearchHit ? "om-region-search-hit" : ""} ${
                      isOverlap ? "om-region-overlap" : ""
                    } ${isUpstream ? "om-region-dep-up" : ""} ${
                      isDownstream ? "om-region-dep-down" : ""
                    } ${hasError ? "om-region-has-error" : ""}`}
                    style={
                      isImportedMath
                        ? {
                            left: `${Math.round(clampedXmm * PX_PER_MM)}px`,
                            top: `${Math.round(displayY * PX_PER_MM)}px`,
                            width: "max-content",
                            minWidth: "48px",
                            maxWidth: `${maxImportedWpx}px`,
                          }
                        : isImportedSheet
                        ? {
                            left: `${Math.round(clampedXmm * PX_PER_MM)}px`,
                            top: `${Math.round(displayY * PX_PER_MM)}px`,
                            width: `${Math.min(Math.round(region.width * PX_PER_MM), maxImportedWpx)}px`,
                            maxWidth: `${maxImportedWpx}px`,
                          }
                        : {
                            left: `${Math.round(region.x * PX_PER_MM)}px`,
                            top: `${Math.round(displayY * PX_PER_MM)}px`,
                            width: `${Math.round(region.width * PX_PER_MM)}px`,
                          }
                    }
                    onMouseDown={(e) => {
                      e.stopPropagation();
                      onSelect(region.id, e.ctrlKey || e.metaKey || e.shiftKey);
                    }}
                    onContextMenuCapture={(e) => {
                      if (!onOpenContextMenu) return;
                      e.preventDefault();
                      e.stopPropagation();
                      onSelect(region.id);
                      onOpenContextMenu({
                        mode: "region",
                        clientX: e.clientX,
                        clientY: e.clientY,
                        region,
                        canSlider: Boolean(parseNumericDefinition(region)),
                        sliderActive: Boolean(sliderRegionIds?.has(region.id)),
                      });
                    }}
                  >
                    <div
                      className={`om-region-handle ${lockLayout ? "om-handle-locked" : ""}`}
                      title={
                        lockLayout
                          ? "Макет закреплён (Lock Layout) — перетаскивание отключено"
                          : "Перетащить блок (или выделенную группу) по полотну"
                      }
                      onMouseDown={(e) => startDrag(e, region, "move")}
                    >
                      <span className="om-handle-grip">
                        {lockLayout ? <Lock size={11} strokeWidth={1.75} /> : <GripVertical size={12} strokeWidth={1.75} />}
                      </span>
                      {region.alias && (
                        <span className={`om-alias-pill om-alias-${region.alias_role || "input"}`}>
                          {region.alias_role === "output" ? "OUT" : "IN"}: {region.alias}
                        </span>
                      )}
                      <button
                        type="button"
                        className="om-handle-icon"
                        title="Дублировать блок (Ctrl+D)"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDuplicateRegion(region.id);
                        }}
                      >
                        <Copy size={11} strokeWidth={1.75} />
                      </button>
                      <button
                        type="button"
                        className="om-del-btn"
                        title="Удалить блок (Del)"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDeleteRegion(region.id);
                        }}
                      >
                        ×
                      </button>
                    </div>

                    {region.kind === "math" && (
                      <MathRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        autoFocus={autoFocusId === region.id}
                        sliderEnabled={Boolean(sliderRegionIds?.has(region.id))}
                        numberFormat={ps.number_format || "general"}
                        precision={ps.precision || 4}
                        worksheetVars={worksheet.regions
                          .filter((r) => r.kind === "math" && r.expression && r.expression.includes(":="))
                          .map((r) => r.expression.split(":=")[0].replace(/\(.*$/, "").trim())
                          .filter(Boolean)}
                        onToggleSlider={onToggleSlider ? () => onToggleSlider(region.id) : undefined}
                        onChange={(u) => onUpdateRegion(u, true)}
                        onFocusMathField={onFocusMathField}
                      />
                    )}
                    {region.kind === "text" && (
                      <TextRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "table" && (
                      <TableRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "plot" && (
                      <PlotRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "solve" && (
                      <SolveRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "program" && (
                      <ProgramRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "area" && (
                      <AreaRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        childCount={areaChildCount.get(region.id) ?? 0}
                        onChange={(u) => onUpdateRegion(u, true)}
                        onToggleAreaLock={onToggleAreaLock}
                      />
                    )}
                    {region.kind === "control" && (
                      <ControlRegionCard
                        region={region}
                        selected={isPrimarySelected}
                        onChange={(u) => onUpdateRegion(u, false)}
                        onTriggerControl={onTriggerControl}
                      />
                    )}

                    {!lockLayout && (
                      <div
                        className="om-resize-handle"
                        title="Изменить ширину блока"
                        onMouseDown={(e) => startDrag(e, region, "resize")}
                      />
                    )}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
};
