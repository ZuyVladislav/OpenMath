import { CloseIcon } from "./CloseIcon";
import React, { useMemo, useState } from "react";
import { useI18n } from "../i18n";
import type { Region } from "../types";

interface OutlineDrawerProps {
  regions: Region[];
  selectedId: string | null;
  onSelectRegion: (region: Region) => void;
  onToggleArea: (areaRegion: Region) => void;
  onSetAllAreasCollapsed: (collapsed: boolean) => void;
  onClose: () => void;
}

interface OutlineNode {
  region: Region;
  kindTag: "heading" | "area" | "plot" | "table" | "error";
  label: string;
  page: number;
  hasError: boolean;
}

export const OutlineDrawer: React.FC<OutlineDrawerProps> = ({
  regions,
  selectedId,
  onSelectRegion,
  onToggleArea,
  onSetAllAreasCollapsed,
  onClose,
}) => {
  const { t } = useI18n();
  const [filter, setFilter] = useState<"all" | "sections" | "visuals" | "errors">("all");

  const areasCount = useMemo(
    () => regions.filter((r) => r.kind === "area").length,
    [regions]
  );

  const nodes = useMemo<OutlineNode[]>(() => {
    const sorted = [...regions].sort(
      (a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x
    );
    const out: OutlineNode[] = [];
    for (const r of sorted) {
      const hasError = Boolean(r.result && !r.result.ok);
      if (r.kind === "text" && (r.text_style === "title" || r.text_style === "heading")) {
        out.push({
          region: r,
          kindTag: "heading",
          label: (r.text || "Раздел").split("\n")[0].slice(0, 64),
          page: r.page || 1,
          hasError,
        });
      } else if (r.kind === "area") {
        out.push({
          region: r,
          kindTag: "area",
          label: r.area_title || "Область (Area)",
          page: r.page || 1,
          hasError,
        });
      } else if (r.kind === "plot") {
        out.push({
          region: r,
          kindTag: "plot",
          label: r.plot_title || `График (${r.plot_type || "XY"})`,
          page: r.page || 1,
          hasError,
        });
      } else if (r.kind === "table") {
        out.push({
          region: r,
          kindTag: "table",
          label: r.table_name ? `Таблица ${r.table_name}` : `Таблица (${r.rows.length}×${r.headers.length})`,
          page: r.page || 1,
          hasError,
        });
      } else if (hasError) {
        out.push({
          region: r,
          kindTag: "error",
          label: (r.expression || r.program_target || r.id).slice(0, 48),
          page: r.page || 1,
          hasError: true,
        });
      }
    }
    return out;
  }, [regions]);

  const errorCount = useMemo(() => nodes.filter((n) => n.hasError).length, [nodes]);

  const filtered = useMemo(() => {
    if (filter === "sections") {
      return nodes.filter((n) => n.kindTag === "heading" || n.kindTag === "area");
    }
    if (filter === "visuals") {
      return nodes.filter((n) => n.kindTag === "plot" || n.kindTag === "table");
    }
    if (filter === "errors") {
      return nodes.filter((n) => n.hasError);
    }
    return nodes;
  }, [nodes, filter]);

  const iconFor = (n: OutlineNode) => {
    if (n.kindTag === "heading") return "§";
    if (n.kindTag === "area") return n.region.area_collapsed ? "▸" : "▾";
    if (n.kindTag === "plot") return "▤";
    if (n.kindTag === "table") return "⊞";
    return "✕";
  };

  return (
    <aside className="om-vars-drawer om-outline-drawer" aria-label="Структура и оглавление листа">
      <div className="om-vars-head">
        <strong>
          {t("outline.title")} ({nodes.length})
        </strong>
        <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть панель">
          <CloseIcon />
        </button>
      </div>

      <div className="om-vars-controls">
        {areasCount > 0 && (
          <div className="om-outline-area-actions">
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => onSetAllAreasCollapsed(true)}
            >
              ▸ {t("outline.collapseAll")}
            </button>
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => onSetAllAreasCollapsed(false)}
            >
              ▾ {t("outline.expandAll")}
            </button>
          </div>
        )}
        <div className="om-fn-cats">
          <button
            type="button"
            className={`om-fn-cat-btn ${filter === "all" ? "om-fn-cat-active" : ""}`}
            onClick={() => setFilter("all")}
          >
            {t("outline.all")} ({nodes.length})
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${filter === "sections" ? "om-fn-cat-active" : ""}`}
            onClick={() => setFilter("sections")}
          >
            {t("outline.sections")}
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${filter === "visuals" ? "om-fn-cat-active" : ""}`}
            onClick={() => setFilter("visuals")}
          >
            {t("outline.visuals")}
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${filter === "errors" ? "om-fn-cat-active" : ""}`}
            onClick={() => setFilter("errors")}
          >
            {t("outline.errors")} ({errorCount})
          </button>
        </div>
      </div>

      <div className="om-vars-list">
        {filtered.length === 0 ? (
          <div className="om-fn-empty">{t("outline.empty")}</div>
        ) : (
          <div className="om-outline-list">
            {filtered.map((node) => (
              <div
                key={node.region.id}
                className={`om-outline-row ${
                  selectedId === node.region.id ? "om-outline-row-active" : ""
                } ${node.hasError ? "om-outline-row-err" : ""}`}
              >
                {node.kindTag === "area" ? (
                  <button
                    type="button"
                    className="om-outline-icon-btn"
                    title="Свернуть / развернуть область"
                    onClick={() => onToggleArea(node.region)}
                  >
                    {iconFor(node)}
                  </button>
                ) : (
                  <span className="om-outline-icon">{iconFor(node)}</span>
                )}
                <button
                  type="button"
                  className="om-outline-label"
                  onClick={() => onSelectRegion(node.region)}
                >
                  <span>{node.label}</span>
                  <span className="om-history-meta">
                    {t("vars.colPage")} {node.page}
                  </span>
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
};
