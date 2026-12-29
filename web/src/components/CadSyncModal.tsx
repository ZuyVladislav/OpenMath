import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  downloadCadDxf,
  downloadCadOpenScad,
  downloadCadStepMacro,
  downloadCadTable,
  downloadKompasTable,
  exportWorksheetToCad,
  fetchCadDoctor,
  fetchCadStlPreview,
  fetchCadTemplates,
  generateCadTemplate,
  importCadToWorksheet,
  importKompasTable,
  inspectCadFile,
  type CadDxfKind,
  type CadStlKind,
} from "../api";
import { useI18n } from "../i18n";
import { StlPreview3D } from "./StlPreview3D";
import type {
  CadDoctorReport,
  CadParameter,
  CadStlPreviewResponse,
  CadSyncReport,
  CadTemplateInfo,
  Worksheet,
} from "../types";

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
  const { t } = useI18n();
  const [modalTab, setModalTab] = useState<"sync" | "templates">("sync");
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

  // GOST Templates + Doctor state
  const [doctor, setDoctor] = useState<CadDoctorReport | null>(null);
  const [templates, setTemplates] = useState<CadTemplateInfo[]>([]);
  const [selectedTplKind, setSelectedTplKind] = useState<string>("flange");
  const [stlShape, setStlShape] = useState<CadStlKind>("flange");
  const [dxfKind, setDxfKind] = useState<CadDxfKind>("flange");
  const [dxfGostFrame, setDxfGostFrame] = useState<boolean>(false);
  const [tplLoading, setTplLoading] = useState<boolean>(false);
  const [tplMacro, setTplMacro] = useState<string | null>(null);
  const [stlPreview, setStlPreview] = useState<CadStlPreviewResponse | null>(null);
  const [stlLoading, setStlLoading] = useState<boolean>(false);
  const [selectedExportVars, setSelectedExportVars] = useState<Set<string>>(() => {
    const names = new Set<string>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math") continue;
      const lhs = (r.alias || r.expression.split(":=")[0] || "").trim();
      if (lhs) names.add(lhs);
    }
    return names;
  });
  const [stepCmdCopied, setStepCmdCopied] = useState(false);

  // Auto-load live 3D STL preview for the active primitive using current worksheet dimensions
  useEffect(() => {
    if (modalTab !== "templates") return;
    let active = true;
    setStlLoading(true);
    fetchCadStlPreview(stlShape, worksheet)
      .then((res) => {
        if (active) setStlPreview(res);
      })
      .catch((e) => {
        if (active) {
          setStlPreview(null);
          setError(e instanceof Error ? e.message : String(e));
        }
      })
      .finally(() => {
        if (active) setStlLoading(false);
      });
    return () => {
      active = false;
    };
  }, [modalTab, stlShape, worksheet]);

  useEffect(() => {
    if (modalTab !== "templates") return;
    if (doctor && templates.length > 0) return;
    let active = true;
    setTplLoading(true);
    setError(null);
    Promise.all([fetchCadDoctor(), fetchCadTemplates()])
      .then(([doc, tpls]) => {
        if (!active) return;
        setDoctor(doc);
        setTemplates(tpls);
        if (tpls.length > 0 && !tpls.some((t) => t.kind === selectedTplKind)) {
          setSelectedTplKind(tpls[0].kind);
        }
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (active) setTplLoading(false);
      });
    return () => {
      active = false;
    };
  }, [modalTab, doctor, templates.length, selectedTplKind]);

  // Map worksheet aliases and variable names for instant visual matching & template overrides
  const sheetVarMap = useMemo(() => {
    const map = new Map<string, { role: string; display: string; numVal?: number; unit: string }>();
    for (const r of worksheet.regions) {
      if (r.kind !== "math") continue;
      const lhs = r.alias || r.expression.split(":=")[0]?.trim() || "";
      if (!lhs) continue;
      const disp = r.result?.display_value
        ? `${r.result.display_value}${r.result.unit ? " " + r.result.unit : ""}`
        : r.expression;
      const numVal =
        typeof r.result?.value === "number" && Number.isFinite(r.result.value)
          ? r.result.value
          : undefined;
      map.set(lhs, {
        role: r.alias_role === "input" ? "IN" : r.alias_role === "output" ? "OUT" : "VAR",
        display: disp,
        numVal,
        unit: r.result?.unit || r.result_unit || "",
      });
    }
    return map;
  }, [worksheet.regions]);

  const activeTemplate = useMemo(
    () => templates.find((t) => t.kind === selectedTplKind) || templates[0] || null,
    [templates, selectedTplKind]
  );

  const allSheetVarNames = useMemo(() => Array.from(sheetVarMap.keys()), [sheetVarMap]);

  const filteredWorksheetForCad = useMemo<Worksheet>(() => {
    if (selectedExportVars.size === 0 || selectedExportVars.size === allSheetVarNames.length) {
      return worksheet;
    }
    return {
      ...worksheet,
      regions: worksheet.regions.filter((r) => {
        if (r.kind !== "math") return true;
        const lhs = (r.alias || r.expression.split(":=")[0] || "").trim();
        return !lhs || selectedExportVars.has(lhs);
      }),
    };
  }, [worksheet, selectedExportVars, allSheetVarNames.length]);

  const stepCliCommand = `openmath cad step-macro ${selectedTplKind || "shaft"} --sheet calc.omath.json -o build_step.FCMacro`;

  const matchedTemplateOverrides = useMemo(() => {
    const out: Record<string, unknown> = {};
    if (!activeTemplate) return out;
    for (const p of activeTemplate.parameters) {
      const m = sheetVarMap.get(p.name);
      if (m && m.numVal !== undefined) {
        out[p.name] = m.unit ? [m.numVal, m.unit] : m.numVal;
      }
    }
    return out;
  }, [activeTemplate, sheetVarMap]);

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

  const handleDownloadMacro = (txt: string | null, prefix: string) => {
    if (!txt) return;
    const base = prefix.replace(/\.fcstd$/i, "").replace(/_/g, " ").trim();
    triggerBlobDownload(new Blob([txt], { type: "text/plain;charset=utf-8" }), `${base || "Model"}.FCMacro`);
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

  const handleGenerateGostTemplate = async () => {
    if (!activeTemplate) return;
    setError(null);
    setBusy(true);
    setTplMacro(null);
    try {
      const res = await generateCadTemplate(activeTemplate.kind, matchedTemplateOverrides, true);
      const outName = `OpenMath ${activeTemplate.kind}.FCStd`;
      triggerBlobDownload(base64ToBlob(res.fcstd_base64, "application/octet-stream"), outName);
      setTplMacro(res.macro_text || null);
      const ovKeys = Object.keys(matchedTemplateOverrides);
      setStatusMsg(
        `Сгенерирован ГОСТ-шаблон ${outName} (${res.parameters_written} парам.` +
          (ovKeys.length > 0 ? `, подставлено из листа: ${ovKeys.join(", ")})` : ")")
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadDxf = async () => {
    setError(null);
    setBusy(true);
    try {
      const dxfParams: Record<string, number> = {};
      if (dxfKind === "flange") {
        for (const k of ["D_outer", "D_bolt", "d_bore", "d_hole", "n_bolts"]) {
          const m = sheetVarMap.get(k);
          if (m && m.numVal !== undefined) dxfParams[k] = m.numVal;
        }
      }
      const ibeamMatch = sheetVarMap.get("N_ibeam") || sheetVarMap.get("profile_no");
      const profile =
        dxfKind === "ibeam" && ibeamMatch?.numVal ? String(Math.round(ibeamMatch.numVal)) : null;
      const fname = await downloadCadDxf({
        kind: dxfKind,
        profile,
        params: dxfParams,
        include_gost_frame: dxfGostFrame,
      });
      setStatusMsg(`Скачан 2D чертёж сечения ГОСТ (DXF R12): ${fname}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadOpenScad = async () => {
    setError(null);
    setBusy(true);
    try {
      const kind = (activeTemplate?.kind || "generic") as
        | "generic"
        | "shaft"
        | "flange"
        | "ibeam"
        | "plate";
      const fname = await downloadCadOpenScad(worksheet, kind);
      setStatusMsg(`Сгенерирован параметрический скрипт OpenSCAD: ${fname}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadStl = () => {
    if (!stlPreview?.stl_base64) return;
    const outName = `OpenMath ${stlShape}.stl`;
    triggerBlobDownload(base64ToBlob(stlPreview.stl_base64, "model/stl"), outName);
    const triCnt = stlPreview.triangle_count ?? stlPreview.triangles ?? 0;
    setStatusMsg(`Скачана 3D-сетка STL (${triCnt} треуг.): ${outName}`);
  };

  const handleDownloadStepMacro = async () => {
    setError(null);
    setBusy(true);
    try {
      const fname = await downloadCadStepMacro(filteredWorksheetForCad, selectedTplKind || "shaft");
      setStatusMsg(`Сгенерирован FreeCAD STEP AP214 макрос: ${fname}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadCommercialTable = async (
    cadFormat: "solidworks" | "inventor" | "tflex",
    fileFormat: "txt" | "xlsx" | "xml" | "auto"
  ) => {
    setError(null);
    setBusy(true);
    try {
      const fname = await downloadCadTable(filteredWorksheetForCad, cadFormat, fileFormat);
      setStatusMsg(`Сформирована параметрическая таблица САПР: ${fname}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const kompasFileInputRef = useRef<HTMLInputElement | null>(null);

  const handleExportKompasTable = async (fileFormat: "csv" | "xlsx") => {
    setError(null);
    setBusy(true);
    try {
      const fname = await downloadKompasTable(filteredWorksheetForCad, fileFormat);
      setStatusMsg(`Экспортирована таблица внешних переменных КОМПАС-3D: ${fname}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleImportKompasFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError(null);
    setBusy(true);
    try {
      const res = await importKompasTable(worksheet, file, {
        onlyInputs,
        addMissing: false,
      });
      const r = res.report;
      const summary = `КОМПАС-3D импорт (${file.name}): обновлено ${r.updated.length}, пропущено ${r.skipped.length}`;
      onApplyWorksheet(res.worksheet, summary);
      setStatusMsg(summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-cad-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Синхронизация с CAD 3D"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("cad.title")}</h3>
          <button type="button" className="om-btn" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-cad-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === "sync"}
            className={`om-tab ${modalTab === "sync" ? "om-tab-active" : ""}`}
            onClick={() => {
              setModalTab("sync");
              setError(null);
            }}
          >
            {t("cad.tabSync")}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === "templates"}
            className={`om-tab ${modalTab === "templates" ? "om-tab-active" : ""}`}
            onClick={() => {
              setModalTab("templates");
              setError(null);
            }}
          >
            {t("cad.tabTemplates")}
          </button>
        </div>

        {modalTab === "sync" && (
          <>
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
                  <button
                    type="button"
                    className="om-btn"
                    onClick={() => handleDownloadMacro(macroText, cadFilename || "Model")}
                  >
                    Скачать .FCMacro
                  </button>
                )}
              </div>
            </div>

            <div className="om-cad-actions" aria-label="Таблица внешних переменных КОМПАС-3D">
              <span className="om-inline-field" style={{ fontWeight: 600 }}>
                КОМПАС-3D (таблица переменных):
              </span>
              <div className="om-batch-btns">
                <button
                  type="button"
                  className="om-btn"
                  disabled={busy}
                  onClick={() => void handleExportKompasTable("csv")}
                >
                  ↓ КОМПАС .csv
                </button>
                <button
                  type="button"
                  className="om-btn"
                  disabled={busy}
                  onClick={() => void handleExportKompasTable("xlsx")}
                >
                  ↓ КОМПАС .xlsx
                </button>
                <button
                  type="button"
                  className="om-btn"
                  disabled={busy}
                  onClick={() => kompasFileInputRef.current?.click()}
                >
                  ↑ Импорт КОМПАС (.csv/.xlsx)
                </button>
                <input
                  ref={kompasFileInputRef}
                  type="file"
                  accept=".csv,.xlsx"
                  style={{ display: "none" }}
                  onChange={(e) => void handleImportKompasFile(e)}
                />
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
          </>
        )}

        {modalTab === "templates" && (
          <div className="om-cad-tpl-pane">
            {doctor && (
              <div className="om-doctor-badges" aria-label="Диагностика CAD Doctor">
                <span
                  className={`om-doc-badge ${
                    doctor.freecad?.archive_engine_available ? "om-doc-ok" : "om-doc-warn"
                  }`}
                >
                  FreeCAD headless: {doctor.freecad?.archive_engine_available ? "OK" : "OFF"}
                </span>
                <span className={`om-doc-badge ${doctor.pint?.ok ? "om-doc-ok" : "om-doc-warn"}`}>
                  Pint: {doctor.pint?.ok ? "OK" : "OFF"}
                </span>
                <span
                  className={`om-doc-badge ${doctor.lxml?.available ? "om-doc-ok" : "om-doc-warn"}`}
                >
                  lxml: {doctor.lxml?.available ? "OK" : "OFF"}
                </span>
                <span
                  className={`om-doc-badge ${
                    doctor.kompas3d?.available ? "om-doc-ok" : "om-doc-muted"
                  }`}
                >
                  КОМПАС-3D COM: {doctor.kompas3d?.available ? "OK" : "нет"}
                </span>
                <span
                  className={`om-doc-badge ${
                    doctor.freecad?.freecadcmd_available ? "om-doc-ok" : "om-doc-muted"
                  }`}
                >
                  FreeCADCmd: {doctor.freecad?.freecadcmd_available ? "OK" : "нет"}
                </span>
              </div>
            )}

            {tplLoading && <div className="om-modal-note">Загрузка ГОСТ-шаблонов и CAD Doctor...</div>}

            {templates.length > 0 && (
              <div className="om-tpl-grid">
                {templates.map((tpl) => (
                  <button
                    key={tpl.kind}
                    type="button"
                    className={`om-tpl-card ${
                      activeTemplate?.kind === tpl.kind ? "om-tpl-card-active" : ""
                    }`}
                    onClick={() => {
                      setSelectedTplKind(tpl.kind);
                      if (
                        tpl.kind === "shaft" ||
                        tpl.kind === "ibeam" ||
                        tpl.kind === "flange" ||
                        tpl.kind === "plate"
                      ) {
                        setStlShape(tpl.kind);
                      }
                      if (tpl.kind === "flange" || tpl.kind === "ibeam") {
                        setDxfKind(tpl.kind);
                      }
                      setTplMacro(null);
                    }}
                  >
                    <div className="om-tpl-card-head">
                      <strong>{tpl.title}</strong>
                      <code>{tpl.kind}</code>
                    </div>
                    <div className="om-tpl-std">{tpl.standard}</div>
                    <div className="om-tpl-desc">{tpl.description}</div>
                  </button>
                ))}
              </div>
            )}

            {activeTemplate && (
              <>
                <div className="om-stl-shape-bar">
                  <label className="om-inline-field">
                    {t("stl.shapeLabel")}:
                    <select
                      className="om-select"
                      aria-label="3D STL форма примитива"
                      value={stlShape}
                      onChange={(e) => setStlShape(e.target.value as CadStlKind)}
                    >
                      <option value="flange">Фланец ГОСТ 33259 (flange)</option>
                      <option value="shaft">Ступенчатый вал (shaft)</option>
                      <option value="ibeam">Двутавр ГОСТ 8239 (ibeam)</option>
                      <option value="plate">Пластина / косынка (plate)</option>
                      <option value="spur_gear">Шестерня (spur_gear)</option>
                      <option value="pressure_vessel">Сосуд давления (pressure_vessel)</option>
                    </select>
                  </label>
                </div>
                <StlPreview3D
                  stlBase64={stlPreview?.stl_base64 ?? null}
                  partLabel={
                    stlShape === "spur_gear"
                      ? "Шестерня (spur_gear)"
                      : stlShape === "pressure_vessel"
                        ? "Сосуд давления (pressure_vessel)"
                        : `${activeTemplate.title} (${stlShape})`
                  }
                  loading={stlLoading}
                  watertight={stlPreview?.is_watertight ?? stlPreview?.watertight}
                  serverVolumeCm3={
                    stlPreview?.volume_cm3 ??
                    (stlPreview ? stlPreview.volume_mm3 / 1000 : undefined)
                  }
                  onDownloadStl={handleDownloadStl}
                />

                <div className="om-cad-actions">
                  <span className="om-cad-file-meta">
                    {t("cad.commercialTables")}
                  </span>
                  <div className="om-batch-btns">
                    <button
                      type="button"
                      className="om-btn"
                      disabled={busy}
                      onClick={() => void handleDownloadCommercialTable("solidworks", "xlsx")}
                    >
                      SolidWorks (.xlsx)
                    </button>
                    <button
                      type="button"
                      className="om-btn"
                      disabled={busy}
                      onClick={() => void handleDownloadCommercialTable("solidworks", "txt")}
                    >
                      SolidWorks (.txt)
                    </button>
                    <button
                      type="button"
                      className="om-btn"
                      disabled={busy}
                      onClick={() => void handleDownloadCommercialTable("inventor", "xml")}
                    >
                      Autodesk Inventor (.xml)
                    </button>
                    <button
                      type="button"
                      className="om-btn"
                      disabled={busy}
                      onClick={() => void handleDownloadCommercialTable("tflex", "txt")}
                    >
                      T-FLEX CAD (.txt)
                    </button>
                  </div>
                </div>

                <div className="om-cad-actions">
                  <span className="om-cad-file-meta">
                    Параметров шаблона: {activeTemplate.parameters.length} · совпадений с текущим
                    листом: <strong>{Object.keys(matchedTemplateOverrides).length}</strong>
                  </span>
                  <div className="om-batch-btns">
                    <button
                      type="button"
                      className="om-btn om-btn-primary"
                      disabled={busy}
                      onClick={handleGenerateGostTemplate}
                    >
                      {busy
                        ? "Генерация..."
                        : `Сгенерировать .FCStd из текущего листа (${activeTemplate.kind})`}
                    </button>
                    <button
                      type="button"
                      className="om-btn"
                      disabled={busy}
                      onClick={handleDownloadOpenScad}
                    >
                      Скачать OpenSCAD (.scad)
                    </button>
                    {tplMacro && (
                      <button
                        type="button"
                        className="om-btn"
                        onClick={() => handleDownloadMacro(tplMacro, `OpenMath ${activeTemplate.kind}`)}
                      >
                        Скачать .FCMacro
                      </button>
                    )}
                  </div>
                </div>

                <div className="om-cad-actions">
                  <label className="om-inline-field">
                    2D сечение ГОСТ (DXF R12):
                    <select
                      aria-label="Профиль 2D DXF"
                      value={dxfKind}
                      onChange={(e) => setDxfKind(e.target.value as CadDxfKind)}
                    >
                      <option value="flange">Фланец ГОСТ 33259 (flange)</option>
                      <option value="ibeam">Двутавр ГОСТ 8239 (ibeam)</option>
                      <option value="channel">Швеллер ГОСТ 8240 (channel)</option>
                      <option value="angle">Уголок ГОСТ 8509 (angle)</option>
                      <option value="pipe">Труба круглая (pipe)</option>
                      <option value="box">Профильная труба (box)</option>
                      <option value="flange_drawing">Чертёж фланца со слоями (flange_drawing)</option>
                      <option value="beam_elevation">Расчётная схема балки (beam_elevation)</option>
                    </select>
                  </label>
                  <label className="om-check-label">
                    <input
                      type="checkbox"
                      checked={dxfGostFrame}
                      onChange={(e) => setDxfGostFrame(e.target.checked)}
                    />
                    {t("cad.dxfGostFrame")}
                  </label>
                  <button
                    type="button"
                    className="om-btn"
                    disabled={busy}
                    onClick={handleDownloadDxf}
                  >
                    Скачать 2D DXF сечение
                  </button>
                  <button
                    type="button"
                    className="om-btn"
                    disabled={busy}
                    title="Скачать FreeCAD макрос для генерации 3D STEP AP214 (ISO 10303)"
                    onClick={() => void handleDownloadStepMacro()}
                  >
                    ↓ STEP AP214 (.FCMacro)
                  </button>
                </div>

                <div className="om-cad-step-box">
                  <span className="om-units-presets-label">{t("cad.stepCliHint")}</span>
                  <div className="om-cad-step-row">
                    <code>{stepCliCommand}</code>
                    <button
                      type="button"
                      className="om-mini-btn"
                      onClick={() => {
                        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                          void navigator.clipboard.writeText(stepCliCommand).catch(() => {});
                        }
                        setStepCmdCopied(true);
                        window.setTimeout(() => setStepCmdCopied(false), 1600);
                      }}
                    >
                      {stepCmdCopied ? "✓ Скопировано" : "Копировать"}
                    </button>
                  </div>
                </div>

                {allSheetVarNames.length > 0 && (
                  <div className="om-cad-var-picker" aria-label="Выбор параметров листа для CAD">
                    <div className="om-cad-var-picker-head">
                      <span>
                        {t("cad.pickVars")} ({selectedExportVars.size}/{allSheetVarNames.length})
                      </span>
                      <div style={{ display: "flex", gap: 4 }}>
                        <button
                          type="button"
                          className="om-mini-btn"
                          onClick={() => setSelectedExportVars(new Set(allSheetVarNames))}
                        >
                          Все
                        </button>
                        <button
                          type="button"
                          className="om-mini-btn"
                          onClick={() => setSelectedExportVars(new Set())}
                        >
                          Сбросить
                        </button>
                      </div>
                    </div>
                    <div className="om-cad-var-chips">
                      {allSheetVarNames.map((vn) => {
                        const checked = selectedExportVars.has(vn);
                        return (
                          <label key={vn} className="om-cad-var-chip">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setSelectedExportVars((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(vn)) next.delete(vn);
                                  else next.add(vn);
                                  return next;
                                })
                              }
                            />
                            <code>{vn}</code>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}

                {statusMsg && <div className="om-cad-status">{statusMsg}</div>}
                {error && <div className="om-error-banner">{error}</div>}

                <div className="om-batch-preview">
                  <table className="om-eng-table">
                    <thead>
                      <tr>
                        <th>Параметр</th>
                        <th>По умолчанию</th>
                        <th>Подстановка из листа</th>
                        <th>Описание</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeTemplate.parameters.map((p) => {
                        const match = sheetVarMap.get(p.name);
                        return (
                          <tr key={p.name}>
                            <td>
                              <code>{p.name}</code>
                            </td>
                            <td>
                              {p.value} {p.unit}
                            </td>
                            <td>
                              {match ? (
                                <strong>
                                  [{match.role}] {match.display}
                                </strong>
                              ) : (
                                "по умолчанию"
                              )}
                            </td>
                            <td>{p.comment || "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
