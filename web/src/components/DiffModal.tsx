import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  diffWorksheetsApi,
  downloadDiffPdf,
  downloadDiffReport,
  importMcdxFile,
  loadExample,
} from "../api";
import { useI18n } from "../i18n";
import type { ExampleMeta, Worksheet, WorksheetDiffReport } from "../types";

interface DiffModalProps {
  worksheet: Worksheet;
  examples: ExampleMeta[];
  openTabs?: Array<{ id: string; title: string; worksheet: Worksheet }>;
  initialBaseline?: { worksheet: Worksheet; label: string } | null;
  onClose: () => void;
}

export const DiffModal: React.FC<DiffModalProps> = ({
  worksheet,
  examples,
  openTabs = [],
  initialBaseline = null,
  onClose,
}) => {
  const { t } = useI18n();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [oldSheet, setOldSheet] = useState<Worksheet | null>(
    () => initialBaseline?.worksheet ?? null
  );
  const [oldLabel, setOldLabel] = useState<string>(() => initialBaseline?.label ?? "");
  const [includeUnchanged, setIncludeUnchanged] = useState<boolean>(false);
  const [report, setReport] = useState<WorksheetDiffReport | null>(null);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const runDiff = useCallback(
    async (baseWs: Worksheet, showUnchanged: boolean) => {
      setBusy(true);
      setError(null);
      try {
        const rep = await diffWorksheetsApi(baseWs, worksheet, showUnchanged);
        setReport(rep);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
    },
    [worksheet]
  );

  useEffect(() => {
    if (oldSheet) {
      void runDiff(oldSheet, includeUnchanged);
    }
  }, [oldSheet, includeUnchanged, runDiff]);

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

  const handleLoadFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      let parsed: Worksheet;
      if (file.name.toLowerCase().endsWith(".mcdx")) {
        parsed = await importMcdxFile(file);
      } else {
        parsed = JSON.parse(await file.text()) as Worksheet;
      }
      setOldLabel(file.name);
      setOldSheet(parsed);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    } finally {
      e.target.value = "";
    }
  };

  const handlePickExample = async (exId: string) => {
    if (!exId) return;
    setBusy(true);
    setError(null);
    try {
      const exWs = await loadExample(exId);
      setOldLabel(exWs.title || exId);
      setOldSheet(exWs);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  const handleDownload = async (fmt: "html" | "md") => {
    if (!oldSheet) return;
    setError(null);
    try {
      await downloadDiffReport(oldSheet, worksheet, fmt, includeUnchanged);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDownloadPdf = async () => {
    if (!oldSheet) return;
    setError(null);
    try {
      await downloadDiffPdf(oldSheet, worksheet, includeUnchanged);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const fmtVal = (disp: string, unit: string, expr: string) => {
    if (disp) return unit ? `${disp} ${unit}` : disp;
    return expr || "—";
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-diff-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Сравнение ревизий расчёта"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("diff.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-diff-controls">
          <input
            ref={fileRef}
            type="file"
            accept=".omath.json,.json,.mcdx"
            style={{ display: "none" }}
            onChange={handleLoadFile}
          />
          <button
            type="button"
            className="om-btn"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
          >
            {t("diff.pickFile")}
          </button>
          <select
            className="om-select"
            defaultValue=""
            aria-label="Выбрать базовый пример для Diff"
            onChange={(e) => {
              const id = e.target.value;
              if (id) void handlePickExample(id);
              e.target.value = "";
            }}
          >
            <option value="" disabled>
              {t("diff.pickExample")}
            </option>
            {examples.map((ex) => (
              <option key={ex.id} value={ex.id}>
                {ex.title}
              </option>
            ))}
          </select>
          {openTabs.length > 0 && (
            <select
              className="om-select"
              defaultValue=""
              aria-label="Сравнить с открытой вкладкой"
              onChange={(e) => {
                const tabId = e.target.value;
                const found = openTabs.find((tb) => tb.id === tabId);
                if (found) {
                  setOldLabel(`Вкладка: ${found.title}`);
                  setOldSheet(found.worksheet);
                }
                e.target.value = "";
              }}
            >
              <option value="" disabled>
                {t("diff.pickTab")}
              </option>
              {openTabs.map((tb) => (
                <option key={tb.id} value={tb.id}>
                  {tb.title}
                </option>
              ))}
            </select>
          )}
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={includeUnchanged}
              onChange={(e) => setIncludeUnchanged(e.target.checked)}
            />
            {t("diff.showUnchanged")}
          </label>
          {oldSheet && (
            <div className="om-diff-dl-group">
              <button
                type="button"
                className="om-mini-btn om-btn-primary"
                disabled={busy}
                title="Скачать монохромный PDF-протокол сравнения редакций с SHA-256 и Pint-дельтами"
                onClick={() => void handleDownloadPdf()}
              >
                {t("diff.dlPdf")}
              </button>
              <button
                type="button"
                className="om-mini-btn"
                disabled={busy}
                onClick={() => void handleDownload("html")}
              >
                {t("diff.dlHtml")}
              </button>
              <button
                type="button"
                className="om-mini-btn"
                disabled={busy}
                onClick={() => void handleDownload("md")}
              >
                {t("diff.dlMd")}
              </button>
            </div>
          )}
        </div>

        {oldLabel && (
          <div className="om-diff-meta">
            <span>
              <strong>{t("diff.colOld")}:</strong> {oldLabel}
            </span>
            <span>→</span>
            <span>
              <strong>{t("diff.colNew")}:</strong> {worksheet.title}
            </span>
            {report && (
              <span className="om-diff-summary-pill">
                {t("diff.total")}: {report.total_items} · {t("diff.changed")}: {report.changed_count}
              </span>
            )}
          </div>
        )}

        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-diff-table-wrap">
          {!report ? (
            <div className="om-diff-empty">{busy ? "..." : t("diff.empty")}</div>
          ) : report.items.length === 0 ? (
            <div className="om-diff-empty">{t("diff.noChanges")}</div>
          ) : (
            <table className="om-eng-table om-diff-table">
              <thead>
                <tr>
                  <th>{t("diff.colParam")}</th>
                  <th>{t("diff.colStatus")}</th>
                  <th>{t("diff.colOld")}</th>
                  <th>{t("diff.colNew")}</th>
                  <th>{t("diff.colDelta")}</th>
                  <th>{t("diff.colPct")}</th>
                </tr>
              </thead>
              <tbody>
                {report.items.map((item) => (
                  <tr key={item.key} className={`om-diff-row-${item.status}`}>
                    <td>
                      <code>{item.label}</code>
                    </td>
                    <td>
                      <span className={`om-diff-badge om-diff-st-${item.status}`}>
                        {item.status}
                      </span>
                    </td>
                    <td>{fmtVal(item.old_display, item.old_unit, item.old_expression)}</td>
                    <td>{fmtVal(item.new_display, item.new_unit, item.new_expression)}</td>
                    <td>
                      {item.delta_abs !== null && item.delta_abs !== undefined
                        ? `${item.delta_abs >= 0 ? "+" : ""}${item.delta_abs.toPrecision(4)}${item.new_unit ? " " + item.new_unit : ""}`
                        : "—"}
                    </td>
                    <td>
                      {item.delta_pct !== null && item.delta_pct !== undefined
                        ? `${item.delta_pct >= 0 ? "+" : ""}${item.delta_pct.toFixed(2)}%`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
};
