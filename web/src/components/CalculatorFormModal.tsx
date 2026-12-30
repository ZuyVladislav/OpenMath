import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { downloadExport, evaluateWorksheet } from "../api";
import { useI18n } from "../i18n";
import type { Region, Worksheet } from "../types";

interface CalculatorFormModalProps {
  worksheet: Worksheet;
  onApplyWorksheet: (updated: Worksheet) => void;
  onClose: () => void;
}

interface CalcInputField {
  regionId: string;
  name: string;
  unit: string;
  initialValue: string;
  label: string;
}

interface CalcOutputItem {
  regionId: string;
  name: string;
  displayValue: string;
  unit: string;
  error?: string | null;
  checkPass?: boolean | null;
}

function parseScalarInputs(ws: Worksheet): CalcInputField[] {
  const fields: CalcInputField[] = [];
  const seen = new Set<string>();
  const re =
    /^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*:=\s*([-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)\s*(.*)$/;
  for (const r of ws.regions) {
    if (r.kind !== "math" || !r.expression) continue;
    const m = r.expression.match(re);
    if (!m) continue;
    const name = m[1];
    if (seen.has(name)) continue;
    const tail = (m[3] || "").trim();
    if (/[+\-*/()=<>]/.test(tail.replace(/[A-Za-zА-Яа-я0-9_^·\s/°%]/g, ""))) continue;
    if (/\s[+\-]\s/.test(tail)) continue;
    seen.add(name);
    fields.push({
      regionId: r.id,
      name,
      unit: tail,
      initialValue: m[2].replace(",", "."),
      label: r.alias || name,
    });
  }
  return fields;
}

function extractOutputs(ws: Worksheet, inputIds: Set<string>): CalcOutputItem[] {
  const out: CalcOutputItem[] = [];
  for (const r of ws.regions) {
    if (r.kind !== "math" || inputIds.has(r.id)) continue;
    if (!r.result) continue;
    const lhsMatch = (r.expression || "").match(
      /^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*(?::=|=)/
    );
    const name = r.alias || lhsMatch?.[1] || r.expression.slice(0, 26);
    const disp = r.result.display_value || "";
    const unit = r.result.unit || r.result_unit || "";
    if ((!disp && !r.result.error) || /\bdefined$/i.test(disp.trim())) continue;

    let checkPass: boolean | null = null;
    const lowerDisp = disp.trim().toLowerCase();
    const lowerName = name.toLowerCase();
    if (lowerDisp === "true" || lowerDisp === "ok" || lowerDisp === "проходит" || lowerDisp === "выполняется") {
      checkPass = true;
    } else if (lowerDisp === "false" || lowerDisp === "fail" || lowerDisp === "не проходит") {
      checkPass = false;
    } else if (/(k_zap|k_safety|sf_|safety|запас)/.test(lowerName)) {
      const num = Number(disp.replace(",", "."));
      if (Number.isFinite(num)) checkPass = num >= 1.0;
    } else if (/(util|к_исп)/.test(lowerName)) {
      const num = Number(disp.replace(",", "."));
      if (Number.isFinite(num)) checkPass = num <= 1.0;
    }

    out.push({
      regionId: r.id,
      name,
      displayValue: disp,
      unit,
      error: r.result.error,
      checkPass,
    });
  }
  return out;
}

export const CalculatorFormModal: React.FC<CalculatorFormModalProps> = ({
  worksheet,
  onApplyWorksheet,
  onClose,
}) => {
  const { t } = useI18n();
  const fields = useMemo(() => parseScalarInputs(worksheet), [worksheet]);
  const inputIdSet = useMemo(() => new Set(fields.map((f) => f.regionId)), [fields]);

  const [values, setValues] = useState<Record<string, string>>(() => {
    const map: Record<string, string> = {};
    for (const f of fields) map[f.regionId] = f.initialValue;
    return map;
  });
  const [draftWs, setDraftWs] = useState<Worksheet>(worksheet);
  const [busy, setBusy] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const debounceRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  useEffect(() => {
    return () => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
      if (abortRef.current) abortRef.current.abort();
    };
  }, []);

  const buildUpdatedWorksheet = useCallback(
    (nextVals: Record<string, string>): Worksheet => {
      const byId = new Map<string, CalcInputField>();
      for (const f of fields) byId.set(f.regionId, f);
      return {
        ...worksheet,
        regions: worksheet.regions.map((r) => {
          const f = byId.get(r.id);
          if (!f) return r;
          const raw = (nextVals[r.id] ?? f.initialValue).trim().replace(",", ".");
          if (!raw) return r;
          const expr = `${f.name} := ${raw}${f.unit ? ` ${f.unit}` : ""}`;
          return { ...r, expression: expr, latex: "" };
        }),
      };
    },
    [fields, worksheet]
  );

  const runLiveEval = useCallback(
    (nextVals: Record<string, string>, immediate = false) => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
      const exec = async () => {
        if (abortRef.current) abortRef.current.abort();
        const ctrl = new AbortController();
        abortRef.current = ctrl;
        setBusy(true);
        setError(null);
        try {
          const nextWs = buildUpdatedWorksheet(nextVals);
          const evaluated = await evaluateWorksheet(nextWs, ctrl.signal);
          setDraftWs(evaluated);
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") return;
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(false);
        }
      };
      if (immediate) {
        void exec();
      } else {
        debounceRef.current = window.setTimeout(() => void exec(), 180);
      }
    },
    [buildUpdatedWorksheet]
  );

  const handleFieldChange = (regionId: string, nextVal: string) => {
    const nextVals = { ...values, [regionId]: nextVal };
    setValues(nextVals);
    runLiveEval(nextVals, false);
  };

  const handleReset = () => {
    const init: Record<string, string> = {};
    for (const f of fields) init[f.regionId] = f.initialValue;
    setValues(init);
    runLiveEval(init, true);
  };

  const handleExportPdf = async () => {
    setPdfBusy(true);
    setError(null);
    try {
      await downloadExport(draftWs, "pdf");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setPdfBusy(false);
    }
  };

  const outputs = useMemo(() => extractOutputs(draftWs, inputIdSet), [draftWs, inputIdSet]);
  const firstPlot: Region | undefined = useMemo(
    () => draftWs.regions.find((r) => r.kind === "plot" && Boolean(r.result?.plot_svg)),
    [draftWs.regions]
  );
  const checkItems = useMemo(
    () => outputs.filter((o) => o.checkPass !== null && o.checkPass !== undefined),
    [outputs]
  );

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-calc-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Режим инженерного калькулятора"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("calc.title")}</h3>
            <div className="om-table-note">{draftWs.title}</div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-calc-grid">
          {/* Left column: Scalar Input Form */}
          <div className="om-calc-col">
            <div className="om-report-section-title">
              {t("calc.inputs")} ({fields.length})
            </div>
            {fields.length === 0 ? (
              <div className="om-table-note">{t("calc.noInputs")}</div>
            ) : (
              <div className="om-calc-inputs-list">
                {fields.map((f) => (
                  <label key={f.regionId} className="om-calc-input-row">
                    <span className="om-calc-var-name">
                      <code>{f.name}</code>
                      {f.unit && <span className="om-calc-unit">[{f.unit}]</span>}
                    </span>
                    <input
                      type="text"
                      aria-label={`Вход ${f.name}`}
                      className="om-mini-input om-calc-num-input"
                      value={values[f.regionId] ?? f.initialValue}
                      onChange={(e) => handleFieldChange(f.regionId, e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          runLiveEval(values, true);
                        }
                      }}
                    />
                  </label>
                ))}
              </div>
            )}
            <div className="om-calc-left-foot">
              <button type="button" className="om-mini-btn" onClick={handleReset} disabled={busy}>
                ↺ {t("calc.reset")}
              </button>
              <span className="om-table-note">
                {busy ? t("status.evaluating") : t("calc.liveHint")}
              </span>
            </div>
          </div>

          {/* Right column: Computed Results, Checks & Mini-Plot */}
          <div className="om-calc-col" data-testid="calc-outputs-panel">
            <div className="om-report-section-title">
              {t("calc.outputs")} ({outputs.length})
            </div>

            {checkItems.length > 0 && (
              <div className="om-calc-checks-row">
                {checkItems.map((c) => (
                  <span
                    key={c.regionId}
                    className={`om-check-badge ${
                      c.checkPass ? "om-check-badge-pass" : "om-check-badge-fail"
                    }`}
                  >
                    {c.checkPass ? "✓" : "✕"} {c.name}: {c.displayValue} {c.unit}
                  </span>
                ))}
              </div>
            )}

            <div className="om-calc-outputs-list">
              <table className="om-eng-table">
                <thead>
                  <tr>
                    <th>Параметр</th>
                    <th>Значение</th>
                    <th>Ед.</th>
                  </tr>
                </thead>
                <tbody>
                  {outputs.map((item) => (
                    <tr key={item.regionId}>
                      <td>
                        <code>{item.name}</code>
                      </td>
                      <td>
                        {item.error ? (
                          <span className="om-lint-err-cnt">{item.error}</span>
                        ) : (
                          <strong>{item.displayValue}</strong>
                        )}
                      </td>
                      <td>{item.unit || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {firstPlot?.result?.plot_svg && (
              <div className="om-calc-mini-plot">
                <div className="om-report-section-title">
                  {firstPlot.plot_title || "График"}
                </div>
                <div
                  className="om-calc-svg-box"
                  dangerouslySetInnerHTML={{
                    __html: firstPlot.result.plot_svg
                      .replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "")
                      .replace(/<foreignObject[\s\S]*?>[\s\S]*?<\/foreignObject>/gi, "")
                      .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "")
                      .replace(/javascript\s*:/gi, ""),
                  }}
                />
              </div>
            )}
          </div>
        </div>

        <div className="om-modal-footer">
          <button
            type="button"
            className="om-btn"
            disabled={pdfBusy || busy}
            onClick={() => void handleExportPdf()}
          >
            {pdfBusy ? "..." : t("calc.exportPdf")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy}
            onClick={() => {
              onApplyWorksheet(draftWs);
              onClose();
            }}
          >
            {t("calc.applyBtn")}
          </button>
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
