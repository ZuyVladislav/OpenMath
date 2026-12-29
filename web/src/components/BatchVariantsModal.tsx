import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { downloadBatchZip, importTableFile, previewBatch } from "../api";
import { useI18n } from "../i18n";
import type { BatchSummaryRow, BatchVariantItem, Worksheet } from "../types";

interface BatchVariantsModalProps {
  worksheet: Worksheet;
  onApplyVariant?: (updatedWorksheet: Worksheet, variantName: string) => void;
  onClose: () => void;
}

interface DetectedInput {
  name: string;
  value: number;
  unit: string;
  regionId: string;
}

interface EditableVariantRow {
  name: string;
  values: Record<string, string>;
}

function extractScalarInputs(ws: Worksheet): DetectedInput[] {
  const out: DetectedInput[] = [];
  const seen = new Set<string>();
  const re = /^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*:=\s*([-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)\s*(.*)$/;
  for (const r of ws.regions) {
    if (r.kind !== "math" || !r.expression) continue;
    const m = r.expression.match(re);
    if (!m) continue;
    const name = m[1];
    if (seen.has(name)) continue;
    const num = Number(m[2].replace(",", "."));
    if (!Number.isFinite(num)) continue;
    const tail = (m[3] || "").trim();
    // Skip complex expressions like "10 + x" or function calls
    if (/[+\-*/()=<>]/.test(tail.replace(/[A-Za-zА-Яа-я0-9_^·\s/°%]/g, ""))) continue;
    if (/\s[+\-]\s/.test(tail)) continue;
    seen.add(name);
    out.push({ name, value: num, unit: tail, regionId: r.id });
  }
  return out;
}

function formatNumCompact(n: number): string {
  if (!Number.isFinite(n)) return "0";
  const rounded = Number(n.toPrecision(6));
  return String(rounded);
}

function buildVariantItemsFromRows(
  rows: EditableVariantRow[],
  selectedVars: string[],
  unitMap: Record<string, string>
): BatchVariantItem[] {
  return rows.map((row, idx) => {
    const inputs: Record<string, unknown> = {};
    for (const key of selectedVars) {
      const raw = (row.values[key] ?? "").trim();
      if (!raw) continue;
      const num = Number(raw.replace(",", "."));
      const u = (unitMap[key] || "").trim();
      if (Number.isFinite(num)) {
        inputs[key] = u ? { value: num, units: u } : num;
      } else {
        inputs[key] = raw;
      }
    }
    return {
      name: row.name.trim() || `Вариант ${String(idx + 1).padStart(2, "0")}`,
      inputs,
    };
  });
}

function parseItemsToRows(
  items: BatchVariantItem[]
): { vars: string[]; units: Record<string, string>; rows: EditableVariantRow[] } {
  const vars: string[] = [];
  const units: Record<string, string> = {};
  const rows: EditableVariantRow[] = items.map((item, idx) => {
    const values: Record<string, string> = {};
    for (const [k, v] of Object.entries(item.inputs || {})) {
      if (!vars.includes(k)) vars.push(k);
      if (v && typeof v === "object" && "value" in (v as Record<string, unknown>)) {
        const obj = v as { value: unknown; units?: string };
        values[k] = String(obj.value ?? "");
        if (obj.units && !units[k]) units[k] = String(obj.units);
      } else {
        values[k] = String(v ?? "");
      }
    }
    return {
      name: item.name || `Вариант ${String(idx + 1).padStart(2, "0")}`,
      values,
    };
  });
  return { vars, units, rows };
}

function csvEscape(val: string): string {
  if (/[;"\r\n,]/.test(val)) {
    return `"${val.replace(/"/g, '""')}"`;
  }
  return val;
}

export const BatchVariantsModal: React.FC<BatchVariantsModalProps> = ({
  worksheet,
  onApplyVariant,
  onClose,
}) => {
  const { t } = useI18n();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const detectedInputs = useMemo(() => extractScalarInputs(worksheet), [worksheet]);

  const initialState = useMemo(() => {
    const unitMap: Record<string, string> = {};
    for (const inp of detectedInputs) unitMap[inp.name] = inp.unit;

    if (detectedInputs.length > 0) {
      const picked = detectedInputs.slice(0, Math.min(2, detectedInputs.length));
      const vars = picked.map((p) => p.name);
      const factors = [0.85, 1.0, 1.25];
      const rows: EditableVariantRow[] = factors.map((f, idx) => {
        const values: Record<string, string> = {};
        for (const p of picked) {
          values[p.name] = formatNumCompact(p.value * (p.name === picked[0].name ? f : 1));
        }
        return { name: `Вариант ${String(idx + 1).padStart(2, "0")}`, values };
      });
      return { vars, unitMap, rows };
    }

    const fallbackVars = ["q", "L"];
    const fallbackUnits = { q: "kN/m", L: "m" };
    const fallbackRows: EditableVariantRow[] = [
      { name: "Вариант 01", values: { q: "12", L: "4.0" } },
      { name: "Вариант 02", values: { q: "15", L: "4.5" } },
      { name: "Вариант 03", values: { q: "18", L: "5.0" } },
    ];
    return { vars: fallbackVars, unitMap: fallbackUnits, rows: fallbackRows };
  }, [detectedInputs]);

  const [selectedVars, setSelectedVars] = useState<string[]>(initialState.vars);
  const [unitMap, setUnitMap] = useState<Record<string, string>>(initialState.unitMap);
  const [rows, setRows] = useState<EditableVariantRow[]>(initialState.rows);
  const [variantsJson, setVariantsJson] = useState<string>(() =>
    JSON.stringify(
      buildVariantItemsFromRows(initialState.rows, initialState.vars, initialState.unitMap),
      null,
      2
    )
  );
  const [jsonDirty, setJsonDirty] = useState(false);

  // Series generator state (From / To / Step)
  const firstVar = selectedVars[0] || detectedInputs[0]?.name || "q";
  const firstDetected = detectedInputs.find((d) => d.name === firstVar);
  const baseVal = firstDetected?.value ?? 14;
  const [sweepVar, setSweepVar] = useState<string>(firstVar);
  const [sweepFrom, setSweepFrom] = useState<string>(() => formatNumCompact(baseVal * 0.75));
  const [sweepTo, setSweepTo] = useState<string>(() => formatNumCompact(baseVal * 1.5));
  const [sweepStep, setSweepStep] = useState<string>(() =>
    formatNumCompact(Math.max(0.1, (baseVal * 0.75) / 4))
  );

  // TSV paste helper
  const [showTsvBox, setShowTsvBox] = useState(false);
  const [tsvText, setTsvText] = useState("");

  const [formats, setFormats] = useState<string[]>(["omath", "mcdx", "pdf", "docx"]);
  const [preview, setPreview] = useState<BatchSummaryRow[] | null>(null);
  const [lastItems, setLastItems] = useState<BatchVariantItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [importNote, setImportNote] = useState<string | null>(null);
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

  const syncTableToJson = (
    nextRows: EditableVariantRow[],
    nextVars: string[],
    nextUnits: Record<string, string>
  ) => {
    setRows(nextRows);
    setSelectedVars(nextVars);
    setUnitMap(nextUnits);
    const items = buildVariantItemsFromRows(nextRows, nextVars, nextUnits);
    setVariantsJson(JSON.stringify(items, null, 2));
    setJsonDirty(false);
  };

  const toggleInputVar = (inp: DetectedInput) => {
    const exists = selectedVars.includes(inp.name);
    let nextVars: string[];
    if (exists) {
      if (selectedVars.length <= 1) return;
      nextVars = selectedVars.filter((v) => v !== inp.name);
    } else {
      nextVars = [...selectedVars, inp.name];
    }
    const nextUnits = { ...unitMap, [inp.name]: inp.unit };
    const nextRows = rows.map((r) => ({
      ...r,
      values: {
        ...r.values,
        [inp.name]: r.values[inp.name] ?? formatNumCompact(inp.value),
      },
    }));
    syncTableToJson(nextRows, nextVars, nextUnits);
    if (!nextVars.includes(sweepVar)) {
      setSweepVar(nextVars[0]);
    }
  };

  const handleGenerateSeries = () => {
    setError(null);
    const start = Number(sweepFrom.replace(",", "."));
    const end = Number(sweepTo.replace(",", "."));
    const step = Number(sweepStep.replace(",", "."));
    if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(step) || step <= 0) {
      setError("Укажите корректные числа От / До / Шаг (> 0)");
      return;
    }
    if (end < start) {
      setError("Значение «До» должно быть больше или равно «От»");
      return;
    }
    const targetVar = sweepVar || selectedVars[0];
    if (!targetVar) return;

    const nextVars = selectedVars.includes(targetVar) ? selectedVars : [targetVar, ...selectedVars];
    const nextUnits = { ...unitMap };
    const found = detectedInputs.find((d) => d.name === targetVar);
    if (found && !nextUnits[targetVar]) nextUnits[targetVar] = found.unit;

    const generated: EditableVariantRow[] = [];
    const maxCount = 50;
    let cur = start;
    let idx = 1;
    while (cur <= end + step * 1e-6 && generated.length < maxCount) {
      const vals: Record<string, string> = {};
      for (const v of nextVars) {
        if (v === targetVar) {
          vals[v] = formatNumCompact(cur);
        } else {
          const d = detectedInputs.find((x) => x.name === v);
          vals[v] = rows[0]?.values[v] ?? (d ? formatNumCompact(d.value) : "1");
        }
      }
      generated.push({
        name: `Вариант ${String(idx).padStart(2, "0")}`,
        values: vals,
      });
      cur += step;
      idx += 1;
    }
    syncTableToJson(generated, nextVars, nextUnits);
    setImportNote(`Сгенерировано вариантов: ${generated.length} по ${targetVar}`);
  };

  const handleAddRow = () => {
    const last = rows[rows.length - 1];
    const nextVals: Record<string, string> = {};
    for (const v of selectedVars) {
      nextVals[v] = last?.values[v] ?? "";
    }
    const nextRows = [
      ...rows,
      { name: `Вариант ${String(rows.length + 1).padStart(2, "0")}`, values: nextVals },
    ];
    syncTableToJson(nextRows, selectedVars, unitMap);
  };

  const handleRemoveRow = (idx: number) => {
    if (rows.length <= 1) return;
    const nextRows = rows.filter((_, i) => i !== idx);
    syncTableToJson(nextRows, selectedVars, unitMap);
  };

  const handleCellChange = (rowIdx: number, field: string, value: string) => {
    const nextRows = rows.map((r, i) => {
      if (i !== rowIdx) return r;
      if (field === "__name__") return { ...r, name: value };
      return { ...r, values: { ...r.values, [field]: value } };
    });
    syncTableToJson(nextRows, selectedVars, unitMap);
  };

  const handleApplyTsvPaste = () => {
    setError(null);
    const lines = tsvText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length < 2) {
      setError("Вставьте минимум 2 строки: заголовок (переменные) и 1+ строк вариантов");
      return;
    }
    const sep = lines[0].includes("\t") ? "\t" : lines[0].includes(";") ? ";" : ",";
    const rawHeaders = lines[0].split(sep).map((s) => s.trim());
    const dataRows = lines.slice(1).map((l) => l.split(sep).map((s) => s.trim()));

    const firstHdr = (rawHeaders[0] || "").toLowerCase();
    const firstIsName =
      firstHdr === "вариант" ||
      firstHdr === "name" ||
      firstHdr === "variant" ||
      firstHdr === "№" ||
      dataRows.some((r) => r[0] && Number.isNaN(Number(r[0].replace(",", "."))));

    const startCol = firstIsName ? 1 : 0;
    const parsedVars: string[] = [];
    const parsedUnits: Record<string, string> = { ...unitMap };
    for (let ci = startCol; ci < rawHeaders.length; ci++) {
      const m = rawHeaders[ci].match(/^([^\[\]]+?)(?:\s*\[([^\]]+)\])?$/);
      const vName = (m?.[1] || rawHeaders[ci]).trim();
      const vUnit = (m?.[2] || "").trim();
      if (!vName) continue;
      parsedVars.push(vName);
      if (vUnit) parsedUnits[vName] = vUnit;
    }
    if (parsedVars.length === 0) {
      setError("Не удалось распознать заголовки переменных в первой строке");
      return;
    }
    const nextRows: EditableVariantRow[] = dataRows.map((cols, rIdx) => {
      const name = firstIsName
        ? cols[0] || `Вариант ${String(rIdx + 1).padStart(2, "0")}`
        : `Вариант ${String(rIdx + 1).padStart(2, "0")}`;
      const values: Record<string, string> = {};
      parsedVars.forEach((vName, vi) => {
        values[vName] = cols[startCol + vi] ?? "";
      });
      return { name, values };
    });
    syncTableToJson(nextRows, parsedVars, parsedUnits);
    setImportNote(`Импортировано из TSV: ${nextRows.length} вариантов`);
    setShowTsvBox(false);
    setTsvText("");
  };

  const handleLoadVariantsFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setImportNote(null);
    setBusy(true);
    try {
      const parsed = await importTableFile(file);
      const headers = parsed.headers || [];
      const units = parsed.column_units || [];
      const fileRows = parsed.rows || [];
      if (headers.length === 0 || fileRows.length === 0) {
        throw new Error("Файл не содержит строк вариантов");
      }
      const firstHdr = (headers[0] || "").trim().toLowerCase();
      const firstIsName =
        firstHdr === "вариант" ||
        firstHdr === "name" ||
        firstHdr === "variant" ||
        firstHdr === "№" ||
        fileRows.some(
          (r) => r[0] !== undefined && Number.isNaN(Number(String(r[0]).replace(",", ".")))
        );

      const items: BatchVariantItem[] = fileRows.map((row, rIdx) => {
        const name = firstIsName
          ? String(row[0] || `Вариант ${String(rIdx + 1).padStart(2, "0")}`)
          : `Вариант ${String(rIdx + 1).padStart(2, "0")}`;
        const inputs: Record<string, unknown> = {};
        const startCol = firstIsName ? 1 : 0;
        for (let ci = startCol; ci < headers.length; ci++) {
          const key = (headers[ci] || "").trim();
          if (!key) continue;
          const rawVal = String(row[ci] ?? "").trim();
          if (!rawVal) continue;
          const num = Number(rawVal.replace(",", "."));
          const u = (units[ci] || "").trim();
          if (!Number.isNaN(num)) {
            inputs[key] = u ? { value: num, units: u } : num;
          } else {
            inputs[key] = rawVal;
          }
        }
        return { name, inputs };
      });
      const parsedView = parseItemsToRows(items);
      setRows(parsedView.rows);
      if (parsedView.vars.length > 0) setSelectedVars(parsedView.vars);
      setUnitMap((prev) => ({ ...prev, ...parsedView.units }));
      setVariantsJson(JSON.stringify(items, null, 2));
      setJsonDirty(false);
      setImportNote(`Загружено вариантов: ${items.length} из «${file.name}»`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
      e.target.value = "";
    }
  };

  const toggleFormat = (fmt: string) => {
    setFormats((prev) => (prev.includes(fmt) ? prev.filter((x) => x !== fmt) : [...prev, fmt]));
  };

  const resolveVariants = (): BatchVariantItem[] => {
    if (jsonDirty) {
      const parsed = JSON.parse(variantsJson);
      if (!Array.isArray(parsed) || parsed.length === 0) {
        throw new Error("JSON должен содержать непустой массив вариантов");
      }
      return parsed as BatchVariantItem[];
    }
    return buildVariantItemsFromRows(rows, selectedVars, unitMap);
  };

  const handleRunPreview = async () => {
    setError(null);
    setBusy(true);
    try {
      const variants = resolveVariants();
      const resultRows = await previewBatch(worksheet, variants);
      setPreview(resultRows);
      setLastItems(variants);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadZip = async () => {
    setError(null);
    setBusy(true);
    try {
      const variants = resolveVariants();
      await downloadBatchZip(worksheet, variants, formats);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const outputKeys = preview && preview.length > 0 ? Object.keys(preview[0].outputs) : [];

  const handleDownloadCsv = () => {
    if (!preview || preview.length === 0) return;
    const inputHeaders = selectedVars.map((v) => (unitMap[v] ? `${v} [${unitMap[v]}]` : v));
    const headerRow = ["Вариант", ...inputHeaders, ...outputKeys];
    const lines: string[] = [headerRow.map(csvEscape).join(";")];
    preview.forEach((row, idx) => {
      const srcItem = lastItems[idx];
      const inCells = selectedVars.map((v) => {
        const val = srcItem?.inputs?.[v];
        if (val && typeof val === "object" && "value" in (val as Record<string, unknown>)) {
          return String((val as { value: unknown }).value ?? "");
        }
        return val !== undefined ? String(val) : "";
      });
      const outCells = outputKeys.map((k) => {
        const info = row.outputs[k];
        return info ? `${info.display} ${info.unit}`.trim() : "";
      });
      lines.push([row.variant, ...inCells, ...outCells].map(csvEscape).join(";"));
    });
    const blob = new Blob(["\uFEFF" + lines.join("\r\n")], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "OpenMath Variants.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleApplyRowToSheet = (rowIdx: number) => {
    if (!onApplyVariant) return;
    const item = lastItems[rowIdx];
    if (!item) return;
    const nextRegions = worksheet.regions.map((r) => {
      if (r.kind !== "math" || !r.expression) return r;
      const m = r.expression.match(/^\s*([A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)\s*:=\s*(.*)$/);
      if (!m) return r;
      const varName = m[1];
      if (!(varName in item.inputs)) return r;
      const raw = item.inputs[varName];
      let exprRhs = "";
      if (raw && typeof raw === "object" && "value" in (raw as Record<string, unknown>)) {
        const obj = raw as { value: unknown; units?: string };
        exprRhs = `${obj.value}${obj.units ? ` ${obj.units}` : ""}`;
      } else {
        const u = unitMap[varName];
        exprRhs = `${raw}${u ? ` ${u}` : ""}`;
      }
      return {
        ...r,
        expression: `${varName} := ${exprRhs.trim()}`,
        latex: "",
      };
    });
    onApplyVariant({ ...worksheet, regions: nextRegions }, item.name);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-batch-wizard-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Пакетный расчёт вариантов"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("batch.title")}</h3>
          <button type="button" className="om-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        {/* 1. Variable selector */}
        {detectedInputs.length > 0 && (
          <div className="om-batch-var-bar" aria-label="Входные переменные для вариантов">
            <span className="om-batch-bar-label">{t("batch.inputVars")}:</span>
            <div className="om-cad-var-chips">
              {detectedInputs.map((inp) => (
                <label key={inp.name} className="om-cad-var-chip">
                  <input
                    type="checkbox"
                    checked={selectedVars.includes(inp.name)}
                    onChange={() => toggleInputVar(inp)}
                  />
                  <code>
                    {inp.name}
                    {inp.unit ? ` [${inp.unit}]` : ""}
                  </code>
                </label>
              ))}
            </div>
          </div>
        )}

        {/* 2. Series sweep generator + TSV / File upload */}
        <div className="om-batch-sweep-bar">
          <span className="om-batch-bar-label">{t("batch.seriesGen")}:</span>
          <select
            aria-label="Переменная серии"
            className="om-select"
            value={sweepVar}
            onChange={(e) => {
              const nextV = e.target.value;
              setSweepVar(nextV);
              const d = detectedInputs.find((x) => x.name === nextV);
              if (d) {
                setSweepFrom(formatNumCompact(d.value * 0.75));
                setSweepTo(formatNumCompact(d.value * 1.5));
                setSweepStep(formatNumCompact(Math.max(0.1, (d.value * 0.75) / 4)));
              }
            }}
          >
            {Array.from(new Set([...selectedVars, ...detectedInputs.map((d) => d.name)])).map(
              (v) => (
                <option key={v} value={v}>
                  {v}
                  {unitMap[v] ? ` [${unitMap[v]}]` : ""}
                </option>
              )
            )}
          </select>
          <label className="om-inline-field">
            {t("batch.from")}
            <input
              aria-label="От"
              className="om-mini-input om-w-65"
              value={sweepFrom}
              onChange={(e) => setSweepFrom(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            {t("batch.to")}
            <input
              aria-label="До"
              className="om-mini-input om-w-65"
              value={sweepTo}
              onChange={(e) => setSweepTo(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            {t("batch.step")}
            <input
              aria-label="Шаг"
              className="om-mini-input om-w-65"
              value={sweepStep}
              onChange={(e) => setSweepStep(e.target.value)}
            />
          </label>
          <button type="button" className="om-btn" onClick={handleGenerateSeries}>
            {t("batch.generateBtn")}
          </button>
          <button
            type="button"
            className="om-btn"
            onClick={() => setShowTsvBox((v) => !v)}
          >
            {t("batch.pasteTsv")}
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".xlsx,.csv,.tsv"
            style={{ display: "none" }}
            onChange={handleLoadVariantsFile}
          />
          <button
            type="button"
            className="om-btn"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
          >
            {t("batch.upload")}
          </button>
        </div>

        {showTsvBox && (
          <div className="om-batch-tsv-box">
            <textarea
              className="om-batch-json"
              rows={4}
              placeholder={"Вариант\tq [kN/m]\tL [m]\nВар 1\t12\t4.0\nВар 2\t16\t4.5"}
              value={tsvText}
              onChange={(e) => setTsvText(e.target.value)}
            />
            <div className="om-batch-btns">
              <button type="button" className="om-btn om-btn-primary" onClick={handleApplyTsvPaste}>
                Применить TSV
              </button>
              <button type="button" className="om-btn" onClick={() => setShowTsvBox(false)}>
                Отмена
              </button>
            </div>
          </div>
        )}

        {importNote && <div className="om-table-note">{importNote}</div>}

        {/* 3. Editable variants grid */}
        <div className="om-batch-grid-wrap">
          <table className="om-eng-table om-batch-edit-table">
            <thead>
              <tr>
                <th>Вариант</th>
                {selectedVars.map((v) => (
                  <th key={v}>
                    {v}
                    {unitMap[v] ? ` [${unitMap[v]}]` : ""}
                  </th>
                ))}
                <th style={{ width: 34 }} />
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx}>
                  <td>
                    <input
                      className="om-mini-input"
                      value={row.name}
                      onChange={(e) => handleCellChange(rIdx, "__name__", e.target.value)}
                    />
                  </td>
                  {selectedVars.map((v) => (
                    <td key={v}>
                      <input
                        className="om-mini-input om-w-80"
                        value={row.values[v] ?? ""}
                        onChange={(e) => handleCellChange(rIdx, v, e.target.value)}
                      />
                    </td>
                  ))}
                  <td>
                    <button
                      type="button"
                      className="om-mini-btn"
                      disabled={rows.length <= 1}
                      aria-label="Удалить строку варианта"
                      title="Удалить вариант"
                      onClick={() => handleRemoveRow(rIdx)}
                    >
                      −
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="om-batch-grid-actions">
          <button type="button" className="om-mini-btn" onClick={handleAddRow}>
            + Добавить строку
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy}
            onClick={handleRunPreview}
          >
            {busy ? "..." : t("batch.runBtn")}
          </button>
        </div>

        {/* 4. Synchronized JSON editor (kept open & editable for advanced batching & CSV upload) */}
        <details className="om-batch-json-details" open>
          <summary>JSON вариантов ({rows.length})</summary>
          <textarea
            className="om-batch-json om-batch-json-compact"
            rows={3}
            value={variantsJson}
            onChange={(e) => {
              setVariantsJson(e.target.value);
              setJsonDirty(true);
            }}
          />
        </details>

        {/* 5. Export formats & legacy preview / ZIP controls */}
        <div className="om-batch-controls">
          <div className="om-format-checks">
            {(["omath", "mcdx", "pdf", "docx"] as const).map((fmt) => (
              <label key={fmt} className="om-check-label">
                <input
                  type="checkbox"
                  checked={formats.includes(fmt)}
                  onChange={() => toggleFormat(fmt)}
                />
                .{fmt === "omath" ? "omath.json" : fmt}
              </label>
            ))}
          </div>
          <div className="om-batch-btns">
            <button type="button" className="om-btn" disabled={busy} onClick={handleRunPreview}>
              {busy ? "..." : t("batch.preview")}
            </button>
            {preview && preview.length > 0 && (
              <button type="button" className="om-btn" onClick={handleDownloadCsv}>
                {t("batch.downloadCsv")}
              </button>
            )}
            <button
              type="button"
              className="om-btn om-btn-primary"
              disabled={busy || formats.length === 0}
              onClick={handleDownloadZip}
            >
              {t("batch.download")}
            </button>
          </div>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        {/* 6. Summary results table with 1-click Apply to Sheet */}
        {preview && outputKeys.length > 0 && (
          <div className="om-batch-preview" data-testid="batch-results-table">
            <table className="om-eng-table">
              <thead>
                <tr>
                  <th>Вариант</th>
                  {outputKeys.map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                  {onApplyVariant && <th>Действие</th>}
                </tr>
              </thead>
              <tbody>
                {preview.map((row, rIdx) => (
                  <tr key={`${row.variant}_${rIdx}`}>
                    <td>
                      <strong>{row.variant}</strong>
                    </td>
                    {outputKeys.map((k) => {
                      const info = row.outputs[k];
                      return (
                        <td key={k}>
                          {info ? `${info.display} ${info.unit}`.trim() : "—"}
                        </td>
                      );
                    })}
                    {onApplyVariant && (
                      <td>
                        <button
                          type="button"
                          className="om-mini-btn om-nowrap"
                          onClick={() => handleApplyRowToSheet(rIdx)}
                        >
                          {t("batch.applyRow")}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
