import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { runOptimizeApi } from "../api";
import { useI18n } from "../i18n";
import { parseNumericDefinition } from "./MathRegionCard";
import type { OptimizeResult, OptimizeVarSpec, Worksheet } from "../types";

interface EditableVarRow {
  name: string;
  enabled: boolean;
  initial: number;
  low: string;
  high: string;
  unit: string;
}

interface OptimizeModalProps {
  worksheet: Worksheet;
  onApplyWorksheet: (updated: Worksheet, summary: string) => void;
  onClose: () => void;
}

export const OptimizeModal: React.FC<OptimizeModalProps> = ({
  worksheet,
  onApplyWorksheet,
  onClose,
}) => {
  const { t } = useI18n();

  const detectedInputs = useMemo<EditableVarRow[]>(() => {
    const out: EditableVarRow[] = [];
    const seen = new Set<string>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math") continue;
      const parsed = parseNumericDefinition(r);
      if (!parsed || parsed.value === 0) continue;
      const key = (r.alias || parsed.lhs).trim();
      if (!key || seen.has(key) || r.alias_role === "output") continue;
      seen.add(key);
      const v = parsed.value;
      const low = v > 0 ? Number((v * 0.5).toPrecision(4)) : Number((v * 1.5).toPrecision(4));
      const high = v > 0 ? Number((v * 2.0).toPrecision(4)) : Number((v * 0.5).toPrecision(4));
      out.push({
        name: key,
        enabled: out.length < 2,
        initial: v,
        low: String(Math.min(low, high)),
        high: String(Math.max(low, high)),
        unit: parsed.unit,
      });
    }
    return out.slice(0, 6);
  }, [worksheet.regions]);

  const detectedOutputs = useMemo(() => {
    const out: Array<{ name: string; unit: string; value: number }> = [];
    const seen = new Set<string>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math" || r.operator === "define" || !r.result?.ok) continue;
      const name = (
        r.alias ||
        (r.expression.includes(":=")
          ? r.expression.split(":=", 1)[0]
          : r.expression.replace(/=\s*$/, ""))
      ).trim();
      if (!name || seen.has(name)) continue;
      const numVal = Number(r.result.display_value);
      if (!Number.isFinite(numVal)) continue;
      seen.add(name);
      out.push({ name, unit: r.result.unit || r.result_unit || "", value: numVal });
    }
    return out;
  }, [worksheet.regions]);

  const [varRows, setVarRows] = useState<EditableVarRow[]>(() => detectedInputs);
  const [objective, setObjective] = useState<string>(
    () =>
      detectedOutputs.find((o) => /mass|m_beam|sigma|f_max|M_max/i.test(o.name))?.name ||
      detectedOutputs[0]?.name ||
      ""
  );
  const [sense, setSense] = useState<"minimize" | "maximize">("minimize");
  const [method, setMethod] = useState<"auto" | "slsqp" | "differential_evolution" | "nelder-mead">("auto");
  const [constraints, setConstraints] = useState<string[]>(() => {
    if (detectedOutputs.some((o) => o.name === "k_zap")) return ["k_zap >= 1.5"];
    if (detectedOutputs.some((o) => o.name === "util_M")) return ["util_M <= 0.95"];
    return [];
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<OptimizeResult | null>(null);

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

  const handleRun = async () => {
    const activeVars: OptimizeVarSpec[] = [];
    for (const row of varRows) {
      if (!row.enabled) continue;
      const lo = Number(row.low);
      const hi = Number(row.high);
      if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo >= hi) {
        setError(`Некорректные границы для ${row.name}: min должно быть меньше max.`);
        return;
      }
      activeVars.push({
        name: row.name,
        low: lo,
        high: hi,
        initial: row.initial,
        unit: row.unit,
      });
    }
    if (activeVars.length === 0) {
      setError("Отметьте хотя бы одну варьируемую переменную.");
      return;
    }
    if (!objective) {
      setError("Выберите целевую переменную.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const cleanConstraints = constraints
        .map((c) => c.trim())
        .filter(Boolean)
        .map((expr) => ({ expr }));
      const res = await runOptimizeApi({
        worksheet,
        objective,
        sense,
        variables: activeVars,
        constraints: cleanConstraints,
        method,
        max_iter: 60,
        seed: 42,
      });
      setResult(res);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const convergenceSvg = useMemo(() => {
    if (!result || !result.history || result.history.length < 2) return null;
    const pts = result.history.filter((p) => Number.isFinite(p.objective));
    if (pts.length < 2) return null;
    const w = 520;
    const h = 135;
    const padL = 56;
    const padR = 16;
    const padT = 14;
    const padB = 26;
    const pw = w - padL - padR;
    const ph = h - padT - padB;
    const ys = pts.map((p) => p.objective);
    let yMin = Math.min(...ys);
    let yMax = Math.max(...ys);
    if (Math.abs(yMax - yMin) < 1e-12) {
      yMin -= 1;
      yMax += 1;
    }
    const toX = (idx: number) => padL + (idx / Math.max(1, pts.length - 1)) * pw;
    const toY = (v: number) => padT + ph - ((v - yMin) / (yMax - yMin)) * ph;
    const poly = pts.map((p, idx) => `${toX(idx).toFixed(1)},${toY(p.objective).toFixed(1)}`).join(" ");

    return (
      <svg
        width={w}
        height={h}
        viewBox={`0 0 ${w} ${h}`}
        className="om-sens-svg"
        role="img"
        aria-label="График сходимости оптимизации"
      >
        <rect x={padL} y={padT} width={pw} height={ph} fill="#ffffff" stroke="#111111" strokeWidth={1} />
        <line x1={padL} y1={padT + ph / 2} x2={padL + pw} y2={padT + ph / 2} stroke="#e5e7eb" strokeDasharray="3,3" />
        <polyline fill="none" stroke="#111111" strokeWidth={1.6} points={poly} data-opt-curve="1" />
        {pts.map((p, idx) => (
          <circle
            key={p.step}
            cx={toX(idx)}
            cy={toY(p.objective)}
            r={idx === pts.length - 1 ? 3.5 : 2}
            fill={p.feasible ? "#111111" : "#ffffff"}
            stroke="#111111"
            strokeWidth={1}
          />
        ))}
        <text x={padL - 5} y={padT + 9} textAnchor="end" fontFamily="Consolas, monospace" fontSize={9.5} fill="#111111">
          {yMax.toPrecision(4)}
        </text>
        <text x={padL - 5} y={padT + ph} textAnchor="end" fontFamily="Consolas, monospace" fontSize={9.5} fill="#111111">
          {yMin.toPrecision(4)}
        </text>
        <text x={padL + pw / 2} y={h - 6} textAnchor="middle" fontFamily="Arial, sans-serif" fontSize={10} fill="#4b5563">
          {t("opt.convergence")} ({pts.length} шагов)
        </text>
      </svg>
    );
  }, [result, t]);

  const handleApply = () => {
    if (!result || !result.optimized_worksheet) return;
    const optVal =
      typeof result.optimal_objective === "number"
        ? `${result.optimal_objective.toPrecision(4)} ${result.objective_unit}`.trim()
        : "";
    onApplyWorksheet(
      result.optimized_worksheet,
      `Применён оптимум (${result.objective_name} = ${optVal})`
    );
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-opt-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Оптимизация параметров расчётного листа"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("opt.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-diff-controls">
          <label className="om-inline-field">
            {t("opt.objective")}:
            <select
              aria-label="Целевая переменная оптимизации"
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
            >
              {detectedOutputs.map((o) => (
                <option key={o.name} value={o.name}>
                  {o.name} {o.unit ? `[${o.unit}]` : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            {t("opt.sense")}:
            <select
              aria-label="Направление оптимизации"
              value={sense}
              onChange={(e) => setSense(e.target.value as "minimize" | "maximize")}
            >
              <option value="minimize">{t("opt.minimize")}</option>
              <option value="maximize">{t("opt.maximize")}</option>
            </select>
          </label>
          <label className="om-inline-field">
            {t("opt.method")}:
            <select
              value={method}
              onChange={(e) =>
                setMethod(
                  e.target.value as "auto" | "slsqp" | "differential_evolution" | "nelder-mead"
                )
              }
            >
              <option value="auto">Auto (SLSQP + DE)</option>
              <option value="slsqp">SLSQP</option>
              <option value="differential_evolution">Differential Evolution</option>
              <option value="nelder-mead">Nelder-Mead</option>
            </select>
          </label>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy || !objective || varRows.length === 0}
            onClick={() => void handleRun()}
          >
            {busy ? t("opt.running") : t("opt.runBtn")}
          </button>
        </div>

        <div className="om-report-section-title">{t("opt.varsTitle")}</div>
        <div className="om-opt-vars">
          {varRows.map((row, idx) => (
            <div key={row.name} className="om-opt-var-row">
              <label className="om-inline-field">
                <input
                  type="checkbox"
                  checked={row.enabled}
                  onChange={() =>
                    setVarRows((prev) =>
                      prev.map((it, i) => (i === idx ? { ...it, enabled: !it.enabled } : it))
                    )
                  }
                />
                <code>{row.name}</code>
                <span className="om-history-meta">
                  ({row.initial} {row.unit})
                </span>
              </label>
              <div className="om-opt-bounds">
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-w-65"
                  aria-label={`Мин ${row.name}`}
                  value={row.low}
                  onChange={(e) =>
                    setVarRows((prev) =>
                      prev.map((it, i) => (i === idx ? { ...it, low: e.target.value } : it))
                    )
                  }
                />
                <span>..</span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-w-65"
                  aria-label={`Макс ${row.name}`}
                  value={row.high}
                  onChange={(e) =>
                    setVarRows((prev) =>
                      prev.map((it, i) => (i === idx ? { ...it, high: e.target.value } : it))
                    )
                  }
                />
                <span className="om-history-meta">{row.unit}</span>
              </div>
            </div>
          ))}
        </div>

        <div className="om-report-section-title">{t("opt.constraintsTitle")}</div>
        <div className="om-opt-constraints">
          {constraints.map((expr, idx) => (
            <div key={idx} className="om-opt-c-row">
              <input
                type="text"
                className="om-fn-search-input"
                aria-label={`Ограничение ${idx + 1}`}
                value={expr}
                placeholder="sigma <= 200"
                onChange={(e) =>
                  setConstraints((prev) => prev.map((c, i) => (i === idx ? e.target.value : c)))
                }
              />
              <button
                type="button"
                className="om-mini-btn"
                onClick={() => setConstraints((prev) => prev.filter((_, i) => i !== idx))}
              >
                <CloseIcon />
              </button>
            </div>
          ))}
          <button
            type="button"
            className="om-mini-btn"
            style={{ alignSelf: "flex-start" }}
            onClick={() => setConstraints((prev) => [...prev, ""])}
          >
            {t("opt.addConstraint")}
          </button>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        {result && (
          <div className="om-opt-results" data-testid="optimize-results">
            <div className="om-diff-meta">
              <span
                className={`om-check-badge ${
                  result.feasible ? "om-check-badge-pass" : "om-check-badge-fail"
                }`}
              >
                {result.feasible ? `✓ ${t("opt.feasibleOk")}` : `✕ ${t("opt.feasibleFail")}`}
              </span>
              {typeof result.initial_objective === "number" &&
                typeof result.optimal_objective === "number" && (
                  <span>
                    <strong>{result.objective_name}:</strong>{" "}
                    {result.initial_objective.toPrecision(4)} →{" "}
                    <strong>
                      {result.optimal_objective.toPrecision(4)} {result.objective_unit}
                    </strong>
                    {typeof result.improvement_pct === "number" &&
                      ` (${result.improvement_pct >= 0 ? "-" : "+"}${Math.abs(result.improvement_pct).toFixed(1)}%)`}
                  </span>
                )}
              <span className="om-history-meta">
                evals: {result.evaluations}
              </span>
            </div>

            {convergenceSvg && <div className="om-sens-chart-box">{convergenceSvg}</div>}

            <div className="om-diff-table-wrap">
              <table className="om-eng-table om-diff-table">
                <thead>
                  <tr>
                    <th>Параметр</th>
                    <th>Было</th>
                    <th>Оптимум</th>
                    <th>Ед.</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(result.optimal_vars).map(([k, val]) => {
                    const orig = varRows.find((r) => r.name === k)?.initial;
                    return (
                      <tr key={k}>
                        <td>
                          <code>{k}</code>
                        </td>
                        <td>{orig !== undefined ? orig.toPrecision(4) : "—"}</td>
                        <td>
                          <strong>{val.toPrecision(4)}</strong>
                        </td>
                        <td>{result.var_units[k] || "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {result.constraints.length > 0 && (
              <div className="om-diff-table-wrap">
                <table className="om-eng-table om-diff-table">
                  <thead>
                    <tr>
                      <th>Ограничение</th>
                      <th>Значение</th>
                      <th>Запас (margin)</th>
                      <th>Статус</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.constraints.map((c, idx) => (
                      <tr key={`${c.expr}_${idx}`}>
                        <td>
                          <code>{c.expr}</code>
                        </td>
                        <td>
                          {typeof c.lhs_value === "number" ? c.lhs_value.toPrecision(4) : "—"}
                        </td>
                        <td>{typeof c.margin === "number" ? c.margin.toPrecision(3) : "—"}</td>
                        <td>
                          <span
                            className={`om-check-badge ${
                              c.satisfied ? "om-check-badge-pass" : "om-check-badge-fail"
                            }`}
                          >
                            {c.satisfied ? "PASS" : "FAIL"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
          {result?.optimized_worksheet && (
            <button type="button" className="om-btn om-btn-primary" onClick={handleApply}>
              {t("opt.applyBtn")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
