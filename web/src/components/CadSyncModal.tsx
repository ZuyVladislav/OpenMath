import React, { useMemo, useRef, useState } from "react";
import { exportWorksheetToCad, importCadToWorksheet, inspectCadFile } from "../api";
import type { CadParameter, CadSyncReport, Worksheet } from "../types";

interface CadSyncModalProps {
  worksheet: Worksheet;
  onApplyWorksheet: (updated: Worksheet, summary: string) => void;
  onClose: () => void;
}

function arrayBufferToBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToBlob(b64: string, mime: string): Blob {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export const CadSyncModal: React.FC<CadSyncModalProps> = ({
  worksheet,
  onApplyWorksheet,
  onClose,
}) => {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [cadFilename, setCadFilename] = useState<string>("");
  const [cadKind, setCadKind] = useState<"fcstd" | "json" | null>(null);
  const [fcstdBase64, setFcstdBase64] = useState<string | null>(null);
  const [jsonManifest, setJsonManifest] = useState<Record<string, unknown> | null>(null);
  const [backendName, setBackendName] = useState<string>("");
  const [params, setParams] = useState<CadParameter[]>([]);
  const [exportRole, setExportRole] = useState<"output" | "all" | "input">("all");
  const [onlyInputs, setOnlyInputs] = useState<boolean>(true);
  const [lastReport, setLastReport] = useState<CadSyncReport | null>(null);
  const [macroText, setMacroText] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState<boolean>(false);

  // Map worksheet aliases and variable names for instant visual matching
  const sheetVarMap = useMemo(() => {
    const map = new Map<string, { role: string; display: string }>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math") continue;
      const lhs = r.alias || r.expression.split(":=")[0]?.trim() || "";
      if (!lhs) continue;
      const disp = r.result?.display_value
        ? `${r.result.display_value}${r.result.unit ? " " + r.result.unit : ""}`
        : r.expression;
      map.set(lhs, {
        role: r.alias_role === "input" ? "IN" : r.alias_role === "output" ? "OUT" : "VAR",
        display: disp,
      });
    }
    return map;
  }, [worksheet.regions]);

  const loadCadFile = async (file: File) => {
    setError(null);
    setStatusMsg("");
    setLastReport(null);
    setMacroText(null);
    setBusy(true);
    try {
      const lower = file.name.toLowerCase();
      const isJson = lower.endsWith(".json");
      const inspected = await inspectCadFile(file);
      setCadFilename(file.name);
      setBackendName(inspected.backend);
      setParams(inspected.parameters || []);

      if (isJson) {
        const text = await file.text();
        setJsonManifest(JSON.parse(text) as Record<string, unknown>);
        setFcstdBase64(null);
        setCadKind("json");
      } else {
        const buf = await file.arrayBuffer();
        setFcstdBase64(arrayBufferToBase64(buf));
        setJsonManifest(null);
        setCadKind("fcstd");
      }
      setStatusMsg(
        `Модель «${file.name}» загружена (${inspected.backend}), переменных: ${inspected.parameters.length}`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await loadCadFile(file);
    e.target.value = "";
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      await loadCadFile(file);
    }
  };

  const handleExportToCad = async () => {
    setError(null);
    setBusy(true);
    try {
      const res = await exportWorksheetToCad({
        worksheet,
        fcstd_base64: cadKind === "fcstd" ? fcstdBase64 : null,
        filename: cadFilename || "model.FCStd",
        role: exportRole,
        emit_macro: cadKind === "fcstd",
      });
      setLastReport(res.report);
      setMacroText(res.macro_text || null);

      const updatedCount = Object.keys(res.report.updated || {}).length;
      if (res.fcstd_base64) {
        const cleanName = (cadFilename || "Model.FCStd").replace(/[\\/:*?"<>|]+/g, " ").trim();
        const outName = cleanName.toLowerCase().endsWith(".fcstd") ? cleanName : `${cleanName}.FCStd`;
        triggerBlobDownload(base64ToBlob(res.fcstd_base64, "application/octet-stream"), outName);
        setStatusMsg(
          `Расчет передан в CAD (${outName}): обновлено ${updatedCount} параметр(ов)`
        );
      } else if (res.manifest) {
        const blob = new Blob([JSON.stringify(res.manifest, null, 2)], {
          type: "application/json",
        });
        const base = (worksheet.title || "CAD Params")
          .replace(/[\\/:*?"<>|_]+/g, " ")
          .trim()
          .slice(0, 26);
        triggerBlobDownload(blob, `${base || "CAD"} params.json`);
        setStatusMsg(`Сформирован CAD-манифест JSON: передано ${updatedCount} параметр(ов)`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadMacro = () => {
    if (!macroText) return;
    const base = (cadFilename || "OpenMath").replace(/\.fcstd$/i, "").replace(/_/g, " ").trim();
    triggerBlobDownload(new Blob([macroText], { type: "text/plain;charset=utf-8" }), `${base || "Model"}.FCMacro`);
  };

  const handleImportFromCad = async () => {
    if (!cadKind) return;
    setError(null);
    setBusy(true);
    try {
      const res = await importCadToWorksheet({
        worksheet,
        fcstd_base64: cadKind === "fcstd" ? fcstdBase64 : null,
        manifest: cadKind === "json" ? jsonManifest : null,
        filename: cadFilename || "model.FCStd",
        only_inputs: onlyInputs,
        recalculate: true,
      });
      setLastReport(res.report);
      const updatedKeys = Object.keys(res.report.updated || {});
      const summary = `CAD импорт (${cadFilename}): обновлено ${updatedKeys.length} переменн.`;
      onApplyWorksheet(res.worksheet, summary);
      setStatusMsg(
        updatedKeys.length > 0
          ? `Загружено из CAD и пересчитано: ${updatedKeys.join(", ")}`
          : "Совпадающих входных переменных не найдено (попробуйте снять галочку «Только IN»)"
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-cad-modal"
        role="dialog"
        aria-label="Синхронизация с CAD 3D"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>CAD 3D — Двусторонняя синхронизация (FreeCAD / КОМПАС-3D / JSON)</h3>
          <button type="button" className="om-btn" onClick={onClose}>
            ✕
          </button>
        </div>

        <p className="om-modal-note">
          Загрузите параметрическую модель <code>.FCStd</code> (FreeCAD) или манифест{" "}
          <code>.json</code>, чтобы просмотреть переменные модели, передать результаты расчёта в
          3D-модель или загрузить геометрию обратно в лист OpenMath.
        </p>

        <div
          className={`om-cad-dropzone ${dragOver ? "om-table-drop-active" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
        >
          <input
            ref={fileRef}
            type="file"
            accept=".fcstd,.FCStd,.json"
            style={{ display: "none" }}
            onChange={handleFileChange}
          />
          <button
            type="button"
            className="om-btn"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
          >
            Выбрать .FCStd / .json
          </button>
          <span className="om-cad-file-meta">
            {cadFilename
              ? `${cadFilename} · бэкенд: ${backendName || cadKind}`
              : "Перетащите .FCStd или .json сюда (либо экспортируйте текущий расчёт в JSON-манифест)"}
          </span>
        </div>

        <div className="om-cad-actions">
          <div className="om-cad-options">
            <label className="om-inline-field">
              Экспорт ролей:
              <select
                value={exportRole}
                onChange={(e) => setExportRole(e.target.value as "output" | "all" | "input")}
              >
                <option value="all">Все (IN + OUT)</option>
                <option value="output">Только выходные (OUT)</option>
                <option value="input">Только входные (IN)</option>
              </select>
            </label>
            <label className="om-check-label">
              <input
                type="checkbox"
                checked={onlyInputs}
                onChange={(e) => setOnlyInputs(e.target.checked)}
              />
              Импорт только в IN-переменные
            </label>
          </div>
          <div className="om-batch-btns">
            <button
              type="button"
              className="om-btn"
              disabled={busy || !cadKind}
              onClick={handleImportFromCad}
            >
              Загрузить размеры из CAD в лист
            </button>
            <button
              type="button"
              className="om-btn om-btn-primary"
              disabled={busy}
              onClick={handleExportToCad}
            >
              {busy ? "Синхронизация..." : "Передать расчёт в CAD"}
            </button>
            {macroText && (
              <button type="button" className="om-btn" onClick={handleDownloadMacro}>
                Скачать .FCMacro
              </button>
            )}
          </div>
        </div>

        {statusMsg && <div className="om-cad-status">{statusMsg}</div>}
        {error && <div className="om-error-banner">{error}</div>}

        {params.length > 0 && (
          <div className="om-batch-preview">
            <table className="om-eng-table">
              <thead>
                <tr>
                  <th>Переменная CAD</th>
                  <th>Значение</th>
                  <th>Ед.</th>
                  <th>В листе OpenMath</th>
                  <th>Источник / Примечание</th>
                </tr>
              </thead>
              <tbody>
                {params.map((p) => {
                  const match = sheetVarMap.get(p.name);
                  return (
                    <tr key={p.name}>
                      <td>
                        <code>{p.name}</code>
                      </td>
                      <td>{p.value}</td>
                      <td>{p.unit || "—"}</td>
                      <td>
                        {match ? (
                          <span>
                            <strong>[{match.role}]</strong> {match.display}
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>{p.comment || p.source || "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {lastReport && lastReport.skipped && lastReport.skipped.length > 0 && (
          <div className="om-cad-skipped">
            Пропущено (нет соответствия): {lastReport.skipped.join(", ")}
          </div>
        )}
      </div>
    </div>
  );
};
