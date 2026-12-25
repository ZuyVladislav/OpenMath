import React, { useRef } from "react";
import type { MathfieldElement } from "mathlive";
import type { Region, Worksheet } from "../types";
import { MathRegionCard } from "./MathRegionCard";
import {
  AreaRegionCard,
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

interface MathCanvasProps {
  worksheet: Worksheet;
  selectedId: string | null;
  autoFocusId: string | null;
  cursor: CanvasCursor | null;
  zoom: number;
  minPages: number;
  onSelect: (id: string | null) => void;
  onSetCursor: (pos: CanvasCursor | null) => void;
  onCreateAt: (page: number, x: number, y: number, kind?: "math" | "text", initialExpr?: string) => void;
  onUpdateRegion: (updated: Region, commitHistory?: boolean) => void;
  onDuplicateRegion: (id: string) => void;
  onDeleteRegion: (id: string) => void;
  onFocusMathField: (mf: MathfieldElement | null) => void;
}

// 1 mm = 3.779527559 px at 96 DPI (exact 1-to-1 match with Mathcad Prime DIP)
const PX_PER_MM = 96 / 25.4;

export const MathCanvas: React.FC<MathCanvasProps> = ({
  worksheet,
  selectedId,
  autoFocusId,
  cursor,
  zoom,
  minPages,
  onSelect,
  onSetCursor,
  onCreateAt,
  onUpdateRegion,
  onDuplicateRegion,
  onDeleteRegion,
  onFocusMathField,
}) => {
  const ps = worksheet.page_settings;
  const pageWmm = ps.orientation === "landscape" ? 297 : 210;
  const pageHmm = ps.orientation === "landscape" ? 210 : 297;
  const pageWpx = Math.round(pageWmm * PX_PER_MM);
  const pageHpx = Math.round(pageHmm * PX_PER_MM);
  const gridPx = Math.max(8, Math.round((ps.grid_step_mm || 5) * PX_PER_MM));

  const maxPage = Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1));
  const pages = Array.from({ length: maxPage }, (_, i) => i + 1);

  const dragRef = useRef<{
    id: string;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
    mode: "move" | "resize";
    origW: number;
    latest: Region;
  } | null>(null);

  const startDrag = (
    e: React.MouseEvent,
    region: Region,
    mode: "move" | "resize"
  ) => {
    e.stopPropagation();
    e.preventDefault();
    onSelect(region.id);
    dragRef.current = {
      id: region.id,
      startX: e.clientX,
      startY: e.clientY,
      origX: region.x,
      origY: region.y,
      mode,
      origW: region.width,
      latest: region,
    };

    const step = ps.show_grid ? ps.grid_step_mm || 5 : 1;
    const onMove = (ev: MouseEvent) => {
      const d = dragRef.current;
      if (!d) return;
      const dxMm = (ev.clientX - d.startX) / (PX_PER_MM * zoom);
      const dyMm = (ev.clientY - d.startY) / (PX_PER_MM * zoom);
      if (d.mode === "move") {
        const nx = Math.max(5, Math.min(pageWmm - 30, Math.round((d.origX + dxMm) / step) * step));
        const ny = Math.max(5, Math.min(pageHmm - 25, Math.round((d.origY + dyMm) / step) * step));
        d.latest = { ...region, x: nx, y: ny };
        onUpdateRegion(d.latest, false);
      } else {
        const nw = Math.max(40, Math.min(pageWmm - region.x - 5, Math.round((d.origW + dxMm) / step) * step));
        d.latest = { ...region, width: nw };
        onUpdateRegion(d.latest, false);
      }
    };

    const onUp = () => {
      const d = dragRef.current;
      dragRef.current = null;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (d) {
        onUpdateRegion(d.latest, true);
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
    const x = Math.max(minX, Math.min(pageWmm - 45, Math.round(rawX / step) * step));
    const y = Math.max(10, Math.min(pageHmm - 30, Math.round(rawY / step) * step));
    return { page: pageNum, x, y };
  };

  return (
    <div
      className="om-canvas-scroll"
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
              className={`om-page ${ps.show_grid ? "om-page-grid" : ""}`}
              style={{
                width: `${pageWpx}px`,
                minHeight: `${pageHpx}px`,
                backgroundSize: ps.show_grid ? `${gridPx}px ${gridPx}px` : undefined,
              }}
              onMouseDown={(e) => {
                if (e.target === e.currentTarget) {
                  e.stopPropagation();
                  onSelect(null);
                  onSetCursor(pagePointFromEvent(e, pageNum));
                }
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
              {ps.header_text && (
                <div className="om-page-header">{ps.header_text}</div>
              )}

              {ps.gost_frame && (
                <div className="om-gost-frame">
                  <div className="om-gost-stamp">
                    <div className="om-gost-col om-gost-people">
                      <div>Разраб.: {ps.gost_stamp.author || worksheet.author || "—"}</div>
                      <div>Пров.: {ps.gost_stamp.checker || "—"}</div>
                    </div>
                    <div className="om-gost-col om-gost-title">
                      {ps.gost_stamp.title || worksheet.title}
                    </div>
                    <div className="om-gost-col om-gost-code">
                      {ps.gost_stamp.document_code || "ОМ-001"}
                    </div>
                    <div className="om-gost-col om-gost-sheet">
                      <div>Лист</div>
                      <strong>
                        {pageNum}/{maxPage}
                      </strong>
                    </div>
                  </div>
                </div>
              )}

              <div className="om-page-badge">
                {ps.paper_size} · ORIGIN={ps.origin ?? 0} · Стр. {pageNum}/{maxPage}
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
                const isSelected = selectedId === region.id;
                const displayY = Math.max(5, region.y - visualOffsetMm(region));
                return (
                  <div
                    key={region.id}
                    className={`om-region ${region.kind === "area" ? "om-region-area" : ""} ${
                      isSelected ? "om-region-selected" : ""
                    }`}
                    style={{
                      left: `${Math.round(region.x * PX_PER_MM)}px`,
                      top: `${Math.round(displayY * PX_PER_MM)}px`,
                      width: `${Math.round(region.width * PX_PER_MM)}px`,
                    }}
                    onMouseDown={(e) => {
                      e.stopPropagation();
                      onSelect(region.id);
                    }}
                  >
                    <div
                      className="om-region-handle"
                      title="Перетащить блок по полотну"
                      onMouseDown={(e) => startDrag(e, region, "move")}
                    >
                      <span>⋮⋮</span>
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
                        ⧉
                      </button>
                      <button
                        type="button"
                        className="om-del-btn"
                        title="Удалить блок"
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
                        selected={isSelected}
                        autoFocus={autoFocusId === region.id}
                        onChange={(u) => onUpdateRegion(u, true)}
                        onFocusMathField={onFocusMathField}
                      />
                    )}
                    {region.kind === "text" && (
                      <TextRegionCard
                        region={region}
                        selected={isSelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "table" && (
                      <TableRegionCard
                        region={region}
                        selected={isSelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "plot" && (
                      <PlotRegionCard
                        region={region}
                        selected={isSelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "solve" && (
                      <SolveRegionCard
                        region={region}
                        selected={isSelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "program" && (
                      <ProgramRegionCard
                        region={region}
                        selected={isSelected}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}
                    {region.kind === "area" && (
                      <AreaRegionCard
                        region={region}
                        selected={isSelected}
                        childCount={areaChildCount.get(region.id) ?? 0}
                        onChange={(u) => onUpdateRegion(u, true)}
                      />
                    )}

                    <div
                      className="om-resize-handle"
                      title="Изменить ширину блока"
                      onMouseDown={(e) => startDrag(e, region, "resize")}
                    />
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
