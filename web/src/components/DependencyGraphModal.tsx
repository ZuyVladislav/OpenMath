import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";
import type { Region, Worksheet } from "../types";

interface GraphNode {
  id: string;
  region: Region;
  name: string;
  displayValue: string;
  unit: string;
  role: "in" | "mid" | "out" | "plot";
  hasError: boolean;
  layer: number;
  x: number;
  y: number;
}

interface GraphEdge {
  from: string;
  to: string;
}

interface DependencyGraphModalProps {
  worksheet: Worksheet;
  onJumpToRegion: (region: Region) => void;
  onClose: () => void;
}

const IDENT_RE = /[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*/g;
const FUNC_DEF_RE = /^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*\([^)]*\)\s*:=\s*(.*)$/;

function buildDependencyGraph(regions: Region[]): {
  nodes: GraphNode[];
  edges: GraphEdge[];
  width: number;
  height: number;
  layersCount: number;
} {
  const sorted = [...regions].sort(
    (a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x
  );

  const rawItems: Array<{
    id: string;
    region: Region;
    name: string;
    rhs: string;
    isPlot: boolean;
  }> = [];

  for (const r of sorted) {
    if (r.kind === "math") {
      const expr = (r.expression || "").trim();
      if (!expr) continue;
      const fnMatch = expr.match(FUNC_DEF_RE);
      let name = "";
      let rhs = expr;
      if (fnMatch) {
        name = fnMatch[1];
        rhs = fnMatch[2];
      } else if (expr.includes(":=")) {
        const idx = expr.indexOf(":=");
        name = (r.alias || expr.slice(0, idx)).trim();
        rhs = expr.slice(idx + 2);
      } else {
        name = (r.alias || expr.replace(/=\s*$/, "")).trim().slice(0, 18);
        rhs = expr;
      }
      if (!name) continue;
      rawItems.push({ id: r.id, region: r, name, rhs, isPlot: false });
    } else if (r.kind === "table" && r.table_name) {
      rawItems.push({ id: r.id, region: r, name: r.table_name.trim(), rhs: "", isPlot: false });
    } else if (r.kind === "program" && r.program_target) {
      rawItems.push({
        id: r.id,
        region: r,
        name: r.program_target.trim(),
        rhs: r.program_code || "",
        isPlot: false,
      });
    } else if (r.kind === "solve" && r.targets.length > 0) {
      rawItems.push({
        id: r.id,
        region: r,
        name: r.targets.join(", "),
        rhs: [...(r.constraints || []), r.objective || ""].join(" "),
        isPlot: false,
      });
    } else if (r.kind === "plot" && (r.plot_exprs?.length || 0) > 0) {
      rawItems.push({
        id: r.id,
        region: r,
        name: (r.plot_title || "График").trim().slice(0, 28),
        rhs: [...(r.plot_exprs || []), r.x_min || "", r.x_max || ""].join(" "),
        isPlot: true,
      });
    }
  }

  const nameToId = new Map<string, string>();
  for (const it of rawItems) {
    if (!it.isPlot && !nameToId.has(it.name)) {
      nameToId.set(it.name, it.id);
    }
  }

  const edges: GraphEdge[] = [];
  const edgeSet = new Set<string>();
  const parentsMap = new Map<string, string[]>();
  const childrenMap = new Map<string, string[]>();

  for (const it of rawItems) {
    parentsMap.set(it.id, []);
    childrenMap.set(it.id, []);
  }

  for (const it of rawItems) {
    const tokens = it.rhs.match(IDENT_RE) || [];
    for (const tok of tokens) {
      const srcId = nameToId.get(tok);
      if (!srcId || srcId === it.id) continue;
      const key = `${srcId}->${it.id}`;
      if (edgeSet.has(key)) continue;
      edgeSet.add(key);
      edges.push({ from: srcId, to: it.id });
      parentsMap.get(it.id)!.push(srcId);
      childrenMap.get(srcId)!.push(it.id);
    }
  }

  // Compute topological layer depth with cycle guard
  const layerMap = new Map<string, number>();
  const visiting = new Set<string>();
  const computeLayer = (id: string): number => {
    if (layerMap.has(id)) return layerMap.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const parents = parentsMap.get(id) || [];
    let depth = 0;
    for (const p of parents) {
      depth = Math.max(depth, computeLayer(p) + 1);
    }
    visiting.delete(id);
    layerMap.set(id, depth);
    return depth;
  };
  for (const it of rawItems) computeLayer(it.id);

  // Group into columns by layer
  const byLayer = new Map<number, typeof rawItems>();
  let maxLayer = 0;
  for (const it of rawItems) {
    const l = layerMap.get(it.id) || 0;
    maxLayer = Math.max(maxLayer, l);
    if (!byLayer.has(l)) byLayer.set(l, []);
    byLayer.get(l)!.push(it);
  }

  const colW = 185;
  const rowH = 58;
  const padX = 24;
  const padY = 26;
  const maxRows = Math.max(1, ...Array.from(byLayer.values()).map((arr) => arr.length));
  const width = Math.max(640, (maxLayer + 1) * colW + padX * 2);
  const height = Math.max(260, maxRows * rowH + padY * 2);

  const nodes: GraphNode[] = [];
  for (let l = 0; l <= maxLayer; l++) {
    const colItems = byLayer.get(l) || [];
    const totalColH = colItems.length * rowH;
    const startY = (height - totalColH) / 2 + rowH / 2;
    colItems.forEach((it, idx) => {
      const inDeg = (parentsMap.get(it.id) || []).length;
      const outDeg = (childrenMap.get(it.id) || []).length;
      const role: GraphNode["role"] = it.isPlot
        ? "plot"
        : inDeg === 0
          ? "in"
          : outDeg === 0
            ? "out"
            : "mid";
      const res = it.region.result;
      nodes.push({
        id: it.id,
        region: it.region,
        name: it.name,
        displayValue: res?.ok ? (res.display_value || "").slice(0, 14) : res?.error ? "ERR" : "",
        unit: res?.ok ? res.unit || it.region.result_unit || "" : "",
        role,
        hasError: Boolean(res && !res.ok),
        layer: l,
        x: padX + l * colW + 72,
        y: startY + idx * rowH,
      });
    });
  }

  return { nodes, edges, width, height, layersCount: maxLayer + 1 };
}

export const DependencyGraphModal: React.FC<DependencyGraphModalProps> = ({
  worksheet,
  onJumpToRegion,
  onClose,
}) => {
  const { t } = useI18n();
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const graph = useMemo(() => buildDependencyGraph(worksheet.regions), [worksheet.regions]);
  const nodeById = useMemo(
    () => new Map(graph.nodes.map((n) => [n.id, n])),
    [graph.nodes]
  );

  // Transitive ancestors ("depends on") and descendants ("affects") for selected node
  const chain = useMemo(() => {
    const ancestors = new Set<string>();
    const descendants = new Set<string>();
    if (!selectedNodeId) return { ancestors, descendants };

    const walkAnc = (id: string) => {
      for (const e of graph.edges) {
        if (e.to === id && !ancestors.has(e.from)) {
          ancestors.add(e.from);
          walkAnc(e.from);
        }
      }
    };
    const walkDesc = (id: string) => {
      for (const e of graph.edges) {
        if (e.from === id && !descendants.has(e.to)) {
          descendants.add(e.to);
          walkDesc(e.to);
        }
      }
    };
    walkAnc(selectedNodeId);
    walkDesc(selectedNodeId);
    return { ancestors, descendants };
  }, [selectedNodeId, graph.edges]);

  const selectedNode = selectedNodeId ? nodeById.get(selectedNodeId) || null : null;

  const isNodeHighlighted = (id: string) => {
    if (!selectedNodeId) return true;
    return id === selectedNodeId || chain.ancestors.has(id) || chain.descendants.has(id);
  };

  const nodeW = 144;
  const nodeH = 40;

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-depgraph-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Граф зависимостей формул листа"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("depGraph.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            ✕
          </button>
        </div>

        <div className="om-depgraph-meta">
          <span>
            {t("depGraph.nodes")}: <strong>{graph.nodes.length}</strong> · {t("depGraph.edges")}:{" "}
            <strong>{graph.edges.length}</strong>
          </span>
          <span className="om-depgraph-legend">
            <span className="om-dep-dot om-dep-dot-in" /> {t("depGraph.legIn")}
            <span className="om-dep-dot om-dep-dot-mid" /> {t("depGraph.legMid")}
            <span className="om-dep-dot om-dep-dot-out" /> {t("depGraph.legOut")}
          </span>
          {selectedNodeId && (
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => setSelectedNodeId(null)}
            >
              {t("depGraph.reset")}
            </button>
          )}
        </div>

        <div className="om-depgraph-canvas">
          {graph.nodes.length === 0 ? (
            <div className="om-fn-empty">{t("depGraph.empty")}</div>
          ) : (
            <svg
              width={graph.width}
              height={graph.height}
              viewBox={`0 0 ${graph.width} ${graph.height}`}
              role="img"
              aria-label="Схема связей формул"
            >
              <defs>
                <marker
                  id="om-dep-arrow"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#6b7280" />
                </marker>
                <marker
                  id="om-dep-arrow-anc"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8" />
                </marker>
                <marker
                  id="om-dep-arrow-desc"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#b91c1c" />
                </marker>
              </defs>

              {graph.edges.map((e, idx) => {
                const a = nodeById.get(e.from);
                const b = nodeById.get(e.to);
                if (!a || !b) return null;
                const x1 = a.x + nodeW / 2;
                const y1 = a.y;
                const x2 = b.x - nodeW / 2;
                const y2 = b.y;
                const mx = (x1 + x2) / 2;

                const isAncEdge =
                  selectedNodeId !== null &&
                  (e.to === selectedNodeId || chain.ancestors.has(e.to)) &&
                  chain.ancestors.has(e.from);
                const isDescEdge =
                  selectedNodeId !== null &&
                  (e.from === selectedNodeId || chain.descendants.has(e.from)) &&
                  chain.descendants.has(e.to);
                const active = !selectedNodeId || isAncEdge || isDescEdge;

                return (
                  <path
                    key={`${e.from}_${e.to}_${idx}`}
                    d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                    fill="none"
                    stroke={isAncEdge ? "#1d4ed8" : isDescEdge ? "#b91c1c" : "#9ca3af"}
                    strokeWidth={isAncEdge || isDescEdge ? 1.9 : 1.1}
                    opacity={active ? 1 : 0.16}
                    markerEnd={
                      isAncEdge
                        ? "url(#om-dep-arrow-anc)"
                        : isDescEdge
                          ? "url(#om-dep-arrow-desc)"
                          : "url(#om-dep-arrow)"
                    }
                    data-dep-edge={`${a.name}->${b.name}`}
                  />
                );
              })}

              {graph.nodes.map((node) => {
                const active = isNodeHighlighted(node.id);
                const isSel = node.id === selectedNodeId;
                const isAnc = chain.ancestors.has(node.id);
                const isDesc = chain.descendants.has(node.id);
                const strokeColor = node.hasError
                  ? "#dc2626"
                  : isSel
                    ? "#111111"
                    : isAnc
                      ? "#1d4ed8"
                      : isDesc
                        ? "#b91c1c"
                        : node.role === "in"
                          ? "#374151"
                          : "#111827";
                return (
                  <g
                    key={node.id}
                    transform={`translate(${node.x - nodeW / 2}, ${node.y - nodeH / 2})`}
                    style={{ cursor: "pointer" }}
                    opacity={active ? 1 : 0.25}
                    data-dep-node={node.name}
                    data-dep-state={
                      isSel ? "selected" : isAnc ? "ancestor" : isDesc ? "descendant" : "idle"
                    }
                    onClick={() => setSelectedNodeId((cur) => (cur === node.id ? null : node.id))}
                    onDoubleClick={() => {
                      onJumpToRegion(node.region);
                      onClose();
                    }}
                  >
                    <rect
                      x={0}
                      y={0}
                      width={nodeW}
                      height={nodeH}
                      rx={4}
                      fill="#ffffff"
                      stroke={strokeColor}
                      strokeWidth={isSel ? 2.4 : isAnc || isDesc ? 1.8 : 1.1}
                      strokeDasharray={node.role === "in" ? "4,2" : undefined}
                    />
                    <text
                      x={8}
                      y={16}
                      fontFamily="Consolas, monospace"
                      fontSize={11}
                      fontWeight={700}
                      fill={node.hasError ? "#dc2626" : "#111111"}
                    >
                      {node.name.length > 19 ? `${node.name.slice(0, 18).trimEnd()}…` : node.name}
                    </text>
                    <text
                      x={8}
                      y={31}
                      fontFamily="Arial, sans-serif"
                      fontSize={9.5}
                      fill="#4b5563"
                    >
                      {node.displayValue
                        ? `${node.displayValue} ${node.unit}`.trim().slice(0, 20)
                        : node.role === "plot"
                          ? "График"
                          : `Стр. ${node.region.page || 1}`}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
        </div>

        {selectedNode ? (
          <div className="om-depgraph-inspector" data-testid="depgraph-inspector">
            <div className="om-depgraph-insp-info">
              <strong>{selectedNode.name}</strong>
              {selectedNode.region.expression && (
                <code>{selectedNode.region.expression}</code>
              )}
              <div className="om-depgraph-chains">
                <span>
                  {t("depGraph.dependsOn")}:{" "}
                  <strong>
                    {chain.ancestors.size > 0
                      ? Array.from(chain.ancestors)
                          .map((id) => nodeById.get(id)?.name)
                          .filter(Boolean)
                          .join(", ")
                      : "—"}
                  </strong>
                </span>
                <span>
                  {t("depGraph.affects")}:{" "}
                  <strong>
                    {chain.descendants.size > 0
                      ? Array.from(chain.descendants)
                          .map((id) => nodeById.get(id)?.name)
                          .filter(Boolean)
                          .join(", ")
                      : "—"}
                  </strong>
                </span>
              </div>
            </div>
            <button
              type="button"
              className="om-btn om-btn-primary"
              onClick={() => {
                onJumpToRegion(selectedNode.region);
                onClose();
              }}
            >
              {t("depGraph.jumpBtn")}
            </button>
          </div>
        ) : (
          <div className="om-stl-hint">{t("depGraph.hint")}</div>
        )}
      </div>
    </div>
  );
};
