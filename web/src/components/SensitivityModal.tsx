import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { previewBatch } from "../api";
import { useI18n } from "../i18n";
import { parseNumericDefinition } from "./MathRegionCard";
import type { BatchVariantItem, Worksheet } from "../types";

export interface TornadoItem {
  name: string;
  label: string;
  low: number;
  high: number;
  swing: number;
  impactPct: number;
}

interface SensitivityModalProps {
  worksheet: Worksheet;
  onInsertTornadoPlot: (payload: {
    targetName: string;
    unit: string;
    deltaPct: number;
    items: TornadoItem[];
  }) => void;
  onClose: () => void;
}

export const SensitivityModal: React.FC<SensitivityModalProps> = ({
  worksheet,
  onInsertTornadoPlot,
  onClose,
}) => {
  const { t } = useI18n();

  const detectedInputs = useMemo(() => {
    const out: Array<{ name: string; value: number; unit: string }> = [];
    const seen = new Set<string>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math") continue;
      const parsed = parseNumericDefinition(r);
      if (!parsed || parsed.value === 0) continue;
      const key = (r.alias || parsed.lhs).trim();
      if (!key || seen.has(key)) continue;
      if (r.alias_role === "output") continue;
      seen.add(key);
      out.push({ name: key, value: parsed.value, unit: parsed.unit });
    }
    return out.slice(0, 8);
  }, [worksheet.regions]);

  const detectedOutputs = useMemo(() => {
    const out: Array<{ name: string; unit: string }> = [];
    const seen = new Set<string>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math" || r.operator === "define") continue;
      const name = (
        r.alias ||
        (r.expression.includes(":=")
          ? r.expression.split(":=", 1)[0]
          : r.expression.replace(/=\s*$/, ""))
      ).trim();
      if (!name || seen.has(name) || !r.result?.ok) continue;
      const numVal = Number(r.result.display_value);
      if (!Number.isFinite(numVal)) continue;
      seen.add(name);
      out.push({ name, unit: r.result.unit || r.result_unit || "" });
    }
    return out;
  }, [worksheet.regions]);

  const [targetOut, setTargetOut] = useState<string>(
    () =>
      detectedOutputs.find((o) => /sigma/i.test(o.name))?.name ||
      detectedOutputs.find((o) => /M_max|f_max|u_max/i.test(o.name))?.name ||
      detectedOutputs[0]?.name ||
      ""
  );
  const [deltaPct, setDeltaPct] = useState<number>(10);
  const [limitStr, setLimitStr] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [nominalVal, setNominalVal] = useState<number | null>(null);
  const [outUnit, setOutUnit] = useState<string>("");
  const [items, setItems] = useState<TornadoItem[]>([]);

  const runAnalysis = useCallback(async () => {
    if (!targetOut || detectedInputs.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const variants: BatchVariantItem[] = [{ name: "Nominal", inputs: {} }];
      const factor = Math.max(1, Math.min(50, deltaPct)) / 100;
      for (const inp of detectedInputs) {
        const vLo = Number((inp.value * (1 - factor)).toPrecision(6));
        const vHi = Number((inp.value * (1 + factor)).toPrecision(6));
        variants.push({
          name: `${inp.name}__lo`,
          inputs: { [inp.name]: inp.unit ? `${vLo} ${inp.unit}` : vLo },
        });
        variants.push({
          name: `${inp.name}__hi`,
          inputs: { [inp.name]: inp.unit ? `${vHi} ${inp.unit}` : vHi },
        });
      }

      const rows = await previewBatch(worksheet, variants, [targetOut]);
      const byName = new Map(rows.map((r) => [r.variant, r]));
      const extractNum = (variantName: string): { val: number | null; unit: string } => {
        const cell = byName.get(variantName)?.outputs?.[targetOut];
        if (!cell || !cell.ok) return { val: null, unit: "" };
        const n = Number(cell.display);
        return {
          val: Number.isFinite(n) ? n : typeof cell.value === "number" ? cell.value : null,
          unit: cell.unit || "",
        };
      };

      const nom = extractNum("Nominal");
      if (nom.val === null) {
        throw new Error(`Не удалось получить числовое значение для ${targetOut}`);
      }
      setNominalVal(nom.val);
      setOutUnit(nom.unit);

      const rawItems: TornadoItem[] = [];
      for (const inp of detectedInputs) {
        const lo = extractNum(`${inp.name}__lo`).val;
        const hi = extractNum(`${inp.name}__hi`).val;
        if (lo === null || hi === null) continue;
        const swing = Math.abs(hi - lo);
        if (swing <= 1e-12) continue;
        rawItems.push({
          name: inp.name,
          label: `${inp.name} (±${deltaPct}%)`,
          low: lo,
          high: hi,
          swing,
          impactPct: 0,
        });
      }
      const totalSwing = rawItems.reduce((acc, it) => acc + it.swing, 0) || 1;
      for (const it of rawItems) {
        it.impactPct = Number(((100 * it.swing) / totalSwing).toFixed(1));
      }
      rawItems.sort((a, b) => b.swing - a.swing);
      setItems(rawItems);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, [worksheet, detectedInputs, targetOut, deltaPct]);

  useEffect(() => {
    if (targetOut && detectedInputs.length > 0) {
      void runAnalysis();
    }
  }, [targetOut, detectedInputs.length, runAnalysis]);

  const worstMin = useMemo(() => {
    if (nominalVal === null) return null;
    return items.reduce((m, it) => Math.min(m, it.low, it.high), nominalVal);
  }, [items, nominalVal]);

  const worstMax = useMemo(() => {
    if (nominalVal === null) return null;
    return items.reduce((m, it) => Math.max(m, it.low, it.high), nominalVal);
  }, [items, nominalVal]);

  const limitNum = limitStr.trim() ? Number(limitStr) : null;
  const limitStatus =
    limitNum !== null && Number.isFinite(limitNum) && worstMax !== null
      ? worstMax <= limitNum
        ? "ok"
        : "fail"
      : null;

  // Compact inline SVG Tornado chart
  const svgChart = useMemo(() => {
    if (nominalVal === null || items.length === 0) return null;
    const w = 580;
    const padL = 135;
    const padR = 62;
    const padT = 18;
    const padB = 28;
    const rowH = 28;
    const h = Math.max(150, padT + padB + items.length * rowH + 10);
    const pw = w - padL - padR;
    const ph = h - padT - padB;
    const allV = [nominalVal, ...items.flatMap((it) => [it.low, it.high])];
    const vmin = Math.min(...allV);
    const vmax = Math.max(...allV);
    const span = Math.max(vmax - vmin, Math.abs(nominalVal) * 0.1, 1e-6);
    const xMin = vmin - span * 0.12;
    const xMax = vmax + span * 0.12;
    const sx = (v: number) => padL + ((v - xMin) / (xMax - xMin)) * pw;
    const bx = sx(nominalVal);

    return (
      <svg
        className="om-sens-svg"
        viewBox={`0 0 ${w} ${h}`}
        width={w}
        height={h}
        aria-label="Торнадо-диаграмма чувствительности"
      >
        <rect x={0} y={0} width={w} height={h} fill="#FFFFFF" />
        <rect x={padL} y={padT} width={pw} height={ph} fill="none" stroke="#111111" strokeWidth={1} />
        {items.map((it, idx) => {
          const cy = padT + ((idx + 0.5) * ph) / items.length;
          const bh = Math.min(20, (ph / items.length) * 0.62);
          const xLo = sx(it.low);
          const xHi = sx(it.high);
          return (
            <g key={it.name}>
              <rect
                x={Math.min(xLo, bx)}
                y={cy - bh / 2}
                width={Math.max(1, Math.abs(xLo - bx))}
                height={bh}
                fill="#1B4F72"
                fillOpacity={0.85}
                stroke="#111111"
                strokeWidth={0.6}
                data-sens-bar={idx}
              />
              <rect
                x={Math.min(xHi, bx)}
                y={cy - bh / 2}
                width={Math.max(1, Math.abs(xHi - bx))}
                height={bh}
                fill="#B02A37"
                fillOpacity={0.85}
                stroke="#111111"
                strokeWidth={0.6}
              />
              <text
                x={padL - 7}
                y={cy + 3.5}
                textAnchor="end"
                fontFamily="Arial, sans-serif"
                fontSize={10.5}
                fontWeight="bold"
                fill="#111111"
              >
                {it.label}
              </text>
              <text
                x={padL + pw + 6}
                y={cy + 3.5}
                fontFamily="Consolas, monospace"
                fontSize={10}
                fill="#111111"
              >
                {it.impactPct.toFixed(1)}%
              </text>
            </g>
          );
        })}
        <line
          x1={bx}
          y1={padT}
          x2={bx}
          y2={padT + ph}
          stroke="#111111"
          strokeWidth={1.3}
          strokeDasharray="4,2"
        />
        <text
          x={bx}
          y={h - 8}
          textAnchor="middle"
          fontFamily="Arial, sans-serif"
          fontSize={10}
          fill="#111111"
        >
          {t("sens.base")}: {nominalVal.toPrecision(4)} {outUnit}
        </text>
      </svg>
    );
  }, [items, nominalVal, outUnit, t]);

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-diff-modal"
        role="dialog"
        aria-label="Анализ чувствительности и допусков"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("sens.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-diff-controls">
          <label className="om-inline-field">
            {t("sens.targetOut")}:
            <select
              aria-label="Целевой выход для анализа чувствительности"
              value={targetOut}
              onChange={(e) => setTargetOut(e.target.value)}
            >
              {detectedOutputs.map((o) => (
                <option key={o.name} value={o.name}>
                  {o.name} {o.unit ? `[${o.unit}]` : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            {t("sens.deltaPct")}:
            <input
              type="number"
              min={1}
              max={50}
              className="om-mini-input om-w-50"
              value={deltaPct}
              onChange={(e) => setDeltaPct(Math.max(1, Math.min(50, Number(e.target.value) || 10)))}
            />
          </label>
          <label className="om-inline-field">
            {t("sens.limit")}:
            <input
              type="text"
              className="om-mini-input om-w-65"
              placeholder="240"
              value={limitStr}
              onChange={(e) => setLimitStr(e.target.value)}
            />
          </label>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy || !targetOut || detectedInputs.length === 0}
            onClick={() => void runAnalysis()}
          >
            {busy ? "..." : t("sens.runBtn")}
          </button>
          {items.length > 0 && (
            <button
              type="button"
              className="om-btn"
              onClick={() => {
                onInsertTornadoPlot({
                  targetName: targetOut,
                  unit: outUnit,
                  deltaPct,
                  items,
                });
                onClose();
              }}
            >
              {t("sens.insertPlot")}
            </button>
          )}
        </div>

        {nominalVal !== null && worstMin !== null && worstMax !== null && (
          <div className="om-diff-meta">
            <span>
              <strong>{t("sens.base")}:</strong> {nominalVal.toPrecision(4)} {outUnit}
            </span>
            <span>
              <strong>{t("sens.worstCase")}:</strong> [{worstMin.toPrecision(4)} ..{" "}
              {worstMax.toPrecision(4)}] {outUnit}
            </span>
            {limitStatus && (
              <span
                className={`om-diff-badge ${
                  limitStatus === "ok" ? "om-diff-st-added" : "om-diff-st-removed"
                }`}
              >
                {limitStatus === "ok" ? `✓ ${t("sens.inLimit")}` : `✕ ${t("sens.overLimit")}`}
              </span>
            )}
          </div>
        )}

        {error && <div className="om-error-banner">{error}</div>}

        {detectedInputs.length === 0 ? (
          <div className="om-diff-empty">{t("sens.noInputs")}</div>
        ) : (
          <>
            {svgChart && <div className="om-sens-chart-box">{svgChart}</div>}
            {items.length > 0 && (
              <div className="om-diff-table-wrap">
                <table className="om-eng-table om-diff-table">
                  <thead>
                    <tr>
                      <th>Параметр</th>
                      <th>−{deltaPct}%</th>
                      <th>+{deltaPct}%</th>
                      <th>Размах (Δ)</th>
                      <th>Вклад, %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((it) => (
                      <tr key={it.name}>
                        <td>
                          <code>{it.name}</code>
                        </td>
                        <td>
                          {it.low.toPrecision(4)} {outUnit}
                        </td>
                        <td>
                          {it.high.toPrecision(4)} {outUnit}
                        </td>
                        <td>
                          {it.swing.toPrecision(4)} {outUnit}
                        </td>
                        <td>
                          <strong>{it.impactPct.toFixed(1)}%</strong>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};
