import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { evaluateWorksheet } from "../api";
import { useI18n } from "../i18n";
import type { Worksheet } from "../types";

interface SheetTestModalProps {
  worksheet: Worksheet;
  onClose: () => void;
}

interface TestAssertionRow {
  id: string;
  varName: string;
  expected: string;
  unit: string;
  relTolPct: string;
}

interface TestCaseOutcome {
  id: string;
  varName: string;
  expected: number;
  actual: number | null;
  unit: string;
  relErrPct: number | null;
  relTolPct: number;
  passed: boolean;
  detail: string;
}

function extractComputedOutputs(ws: Worksheet): TestAssertionRow[] {
  const simpleInputRe =
    /^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*:=\s*([-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-zА-Яа-я0-9_^·\s/°%]*)$/;
  const out: TestAssertionRow[] = [];
  const seen = new Set<string>();
  for (const r of ws.regions) {
    if (r.kind !== "math" || !r.expression || !r.result?.ok) continue;
    const disp = (r.result.display_value || "").trim();
    if (!disp || /\bdefined$/i.test(disp)) continue;
    if (simpleInputRe.test(r.expression)) continue;
    const numVal =
      typeof r.result.value === "number"
        ? r.result.value
        : Number(disp.replace(",", "."));
    if (!Number.isFinite(numVal)) continue;

    const lhs =
      r.alias ||
      r.expression.match(/^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*(?::=|=)/)?.[1];
    if (!lhs || seen.has(lhs)) continue;
    seen.add(lhs);
    out.push({
      id: `tc_${out.length + 1}_${lhs}`,
      varName: lhs,
      expected: String(Number(numVal.toPrecision(5))),
      unit: r.result.unit || r.result_unit || "",
      relTolPct: "0.5",
    });
  }
  return out;
}

function findVarValue(ws: Worksheet, varName: string): { val: number | null; unit: string } {
  const needle = varName.trim();
  for (let i = ws.regions.length - 1; i >= 0; i--) {
    const r = ws.regions[i];
    if (r.kind !== "math" || !r.result?.ok) continue;
    const lhs =
      r.alias ||
      (r.expression || "").match(/^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*(?::=|=)/)?.[1];
    if (lhs !== needle) continue;
    const num =
      typeof r.result.value === "number"
        ? r.result.value
        : Number(String(r.result.display_value || "").replace(",", "."));
    if (Number.isFinite(num)) {
      return { val: num, unit: r.result.unit || r.result_unit || "" };
    }
  }
  return { val: null, unit: "" };
}

export const SheetTestModal: React.FC<SheetTestModalProps> = ({ worksheet, onClose }) => {
  const { t } = useI18n();
  const [rows, setRows] = useState<TestAssertionRow[]>(() => extractComputedOutputs(worksheet));
  const [requireChecks, setRequireChecks] = useState(true);
  const [minGrade, setMinGrade] = useState<"A" | "B" | "C" | "">("A");
  const [outcomes, setOutcomes] = useState<TestCaseOutcome[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  const handleGenerateFromCurrent = () => {
    setRows(extractComputedOutputs(worksheet));
    setOutcomes(null);
    setError(null);
  };

  const handleAddRow = () => {
    setRows((prev) => [
      ...prev,
      {
        id: `tc_${Date.now().toString(36)}_${prev.length}`,
        varName: "",
        expected: "0",
        unit: "",
        relTolPct: "0.5",
      },
    ]);
  };

  const handleUpdateRow = (id: string, patch: Partial<TestAssertionRow>) => {
    setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const handleRemoveRow = (id: string) => {
    setRows((prev) => prev.filter((r) => r.id !== id));
  };

  const handleRunTests = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const evaluated = await evaluateWorksheet(worksheet);
      const results: TestCaseOutcome[] = rows
        .filter((r) => r.varName.trim().length > 0)
        .map((r) => {
          const expNum = Number(r.expected.replace(",", "."));
          const tolPct = Math.max(0, Number(r.relTolPct.replace(",", ".")) || 0.5);
          const found = findVarValue(evaluated, r.varName);
          if (!Number.isFinite(expNum)) {
            return {
              id: r.id,
              varName: r.varName,
              expected: 0,
              actual: found.val,
              unit: r.unit || found.unit,
              relErrPct: null,
              relTolPct: tolPct,
              passed: false,
              detail: "Некорректный эталон",
            };
          }
          if (found.val === null) {
            return {
              id: r.id,
              varName: r.varName,
              expected: expNum,
              actual: null,
              unit: r.unit,
              relErrPct: null,
              relTolPct: tolPct,
              passed: false,
              detail: "Переменная не найдена",
            };
          }
          const denom = Math.max(Math.abs(expNum), 1e-12);
          const errPct = (Math.abs(found.val - expNum) / denom) * 100;
          const passed = errPct <= tolPct + 1e-9;
          return {
            id: r.id,
            varName: r.varName,
            expected: expNum,
            actual: found.val,
            unit: r.unit || found.unit,
            relErrPct: Number(errPct.toFixed(4)),
            relTolPct: tolPct,
            passed,
            detail: passed ? "В допуске" : `Превышен допуск ${tolPct}%`,
          };
        });
      setOutcomes(results);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, [worksheet, rows]);

  const manifestJson = useMemo(() => {
    const slug = (worksheet.title || "calculation")
      .replace(/[\\/:*?"<>|]+/g, " ")
      .trim()
      .slice(0, 40);
    return JSON.stringify(
      {
        schema_version: "1.0",
        name: `${slug} regression suite`,
        cases: [
          {
            name: worksheet.title || "Default check",
            sheet: `${slug || "sheet"}.omath.json`,
            checks_pass: requireChecks,
            min_grade: minGrade || undefined,
            assertions: rows
              .filter((r) => r.varName.trim().length > 0)
              .map((r) => ({
                var: r.varName.trim(),
                expected: Number(r.expected.replace(",", ".")) || 0,
                unit: r.unit.trim() || undefined,
                rel_tol: Number(((Number(r.relTolPct.replace(",", ".")) || 0.5) / 100).toFixed(6)),
              })),
          },
        ],
      },
      null,
      2
    );
  }, [worksheet.title, rows, requireChecks, minGrade]);

  const handleDownloadSpec = () => {
    const baseName = (worksheet.title || "OpenMath")
      .replace(/[\\/:*?"<>|_]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 24);
    const blob = new Blob([manifestJson], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${baseName || "OpenMath"}.omath.test.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const passedCount = outcomes ? outcomes.filter((o) => o.passed).length : 0;
  const allPassed = outcomes !== null && outcomes.length > 0 && passedCount === outcomes.length;

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-sheet-test-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Инженерные автотесты расчёта"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("sheetTest.title")}</h3>
            <div className="om-table-note">
              CLI CI/CD: <code>openmath test *.omath.test.json --junit-xml report.xml</code>
            </div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-sheet-test-bar">
          <button type="button" className="om-btn" onClick={handleGenerateFromCurrent}>
            {t("sheetTest.fromCurrent")}
          </button>
          <button type="button" className="om-mini-btn" onClick={handleAddRow}>
            + Добавить проверку
          </button>
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={requireChecks}
              onChange={(e) => setRequireChecks(e.target.checked)}
            />
            checks_pass
          </label>
          <label className="om-inline-field">
            min_grade:
            <select
              className="om-select"
              value={minGrade}
              onChange={(e) => setMinGrade(e.target.value as "A" | "B" | "C" | "")}
            >
              <option value="A">A</option>
              <option value="B">B</option>
              <option value="C">C</option>
              <option value="">—</option>
            </select>
          </label>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-sheet-test-table-wrap">
          <table className="om-eng-table">
            <thead>
              <tr>
                <th>Переменная</th>
                <th>Эталон</th>
                <th>Единица</th>
                <th>Допуск %</th>
                <th style={{ width: 32 }} />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    <input
                      className="om-mini-input"
                      value={r.varName}
                      onChange={(e) => handleUpdateRow(r.id, { varName: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      className="om-mini-input om-w-80"
                      value={r.expected}
                      onChange={(e) => handleUpdateRow(r.id, { expected: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      className="om-mini-input om-w-80"
                      value={r.unit}
                      onChange={(e) => handleUpdateRow(r.id, { unit: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      className="om-mini-input om-w-65"
                      value={r.relTolPct}
                      onChange={(e) => handleUpdateRow(r.id, { relTolPct: e.target.value })}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="om-mini-btn"
                      aria-label={`Удалить проверку ${r.varName}`}
                      onClick={() => handleRemoveRow(r.id)}
                    >
                      −
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {outcomes && (
          <div className="om-sheet-test-results" data-testid="sheet-test-results">
            <div className="om-diff-meta">
              <span
                className={`om-check-badge ${
                  allPassed ? "om-check-badge-pass" : "om-check-badge-fail"
                }`}
              >
                {allPassed ? "✓" : "✕"} {passedCount}/{outcomes.length}{" "}
                {allPassed ? "PASS" : "FAIL"}
              </span>
            </div>
            <table className="om-eng-table">
              <thead>
                <tr>
                  <th>Переменная</th>
                  <th>Эталон</th>
                  <th>Факт</th>
                  <th>Ошибка %</th>
                  <th>Статус</th>
                </tr>
              </thead>
              <tbody>
                {outcomes.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <code>{o.varName}</code>
                    </td>
                    <td>
                      {o.expected} {o.unit}
                    </td>
                    <td>
                      {o.actual !== null ? `${Number(o.actual.toPrecision(5))} ${o.unit}` : "—"}
                    </td>
                    <td>{o.relErrPct !== null ? `${o.relErrPct.toFixed(4)}%` : "—"}</td>
                    <td>
                      <span
                        className={`om-check-badge ${
                          o.passed ? "om-check-badge-pass" : "om-check-badge-fail"
                        }`}
                      >
                        {o.passed ? "PASS" : "FAIL"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="om-modal-footer">
          <button
            type="button"
            className="om-btn"
            disabled={rows.length === 0}
            onClick={handleDownloadSpec}
          >
            {t("sheetTest.downloadJson")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy || rows.length === 0}
            onClick={() => void handleRunTests()}
          >
            {busy ? "..." : t("sheetTest.runBtn")}
          </button>
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
