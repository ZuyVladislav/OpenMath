import { CloseIcon } from "./CloseIcon";
import React, { useRef, useState } from "react";
import { downloadBatchZip, importTableFile, previewBatch } from "../api";
import { useI18n } from "../i18n";
import type { BatchSummaryRow, BatchVariantItem, Worksheet } from "../types";

interface BatchModalProps {
  worksheet: Worksheet;
  onClose: () => void;
}

const DEFAULT_VARIANTS = JSON.stringify(
  [
    { name: "Вариант 01", inputs: { q: { value: 12, units: "kN/m" }, L: { value: 4.0, units: "m" } } },
    { name: "Вариант 02", inputs: { q: { value: 15, units: "kN/m" }, L: { value: 4.5, units: "m" } } },
    { name: "Вариант 03", inputs: { q: { value: 18, units: "kN/m" }, L: { value: 5.0, units: "m" } } },
  ],
  null,
  2
);

export const BatchModal: React.FC<BatchModalProps> = ({ worksheet, onClose }) => {
  const { t } = useI18n();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [variantsJson, setVariantsJson] = useState(DEFAULT_VARIANTS);
  const [formats, setFormats] = useState<string[]>(["omath", "mcdx", "pdf", "docx"]);
  const [preview, setPreview] = useState<BatchSummaryRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [importNote, setImportNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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
      const rows = parsed.rows || [];
      if (headers.length === 0 || rows.length === 0) {
        throw new Error("Файл не содержит строк вариантов");
      }
      const firstHdr = (headers[0] || "").trim().toLowerCase();
      const firstIsName =
        firstHdr === "вариант" ||
        firstHdr === "name" ||
        firstHdr === "variant" ||
        firstHdr === "№" ||
        rows.some((r) => r[0] !== undefined && Number.isNaN(Number(String(r[0]).replace(",", "."))));

      const items: BatchVariantItem[] = rows.map((row, rIdx) => {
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
      setVariantsJson(JSON.stringify(items, null, 2));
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

  const parseVariants = (): BatchVariantItem[] => {
    const parsed = JSON.parse(variantsJson);
    if (!Array.isArray(parsed) || parsed.length === 0) {
      throw new Error("JSON должен содержать непустой массив вариантов");
    }
    return parsed as BatchVariantItem[];
  };

  const handlePreview = async () => {
    setError(null);
    setBusy(true);
    try {
      const variants = parseVariants();
      const rows = await previewBatch(worksheet, variants);
      setPreview(rows);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDownload = async () => {
    setError(null);
    setBusy(true);
    try {
      const variants = parseVariants();
      await downloadBatchZip(worksheet, variants, formats);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const outputKeys = preview && preview.length > 0 ? Object.keys(preview[0].outputs) : [];

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div className="om-modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="om-modal-header">
          <h3>{t("batch.title")}</h3>
          <button type="button" className="om-btn" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <p className="om-modal-note">
          Задайте JSON-массив вариантов или загрузите таблицу из Excel (<code>.xlsx</code>) /{" "}
          <code>.csv</code>. OpenMath пересчитает каждый вариант и соберёт ZIP со всеми форматами +{" "}
          <code>summary.xlsx</code> и <code>summary.csv</code>.
        </p>

        <div className="om-batch-upload-row">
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
          {importNote && <span className="om-table-note">{importNote}</span>}
        </div>

        <textarea
          className="om-batch-json"
          rows={10}
          value={variantsJson}
          onChange={(e) => setVariantsJson(e.target.value)}
        />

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
            <button type="button" className="om-btn" disabled={busy} onClick={handlePreview}>
              {busy ? "..." : t("batch.preview")}
            </button>
            <button
              type="button"
              className="om-btn om-btn-primary"
              disabled={busy || formats.length === 0}
              onClick={handleDownload}
            >
              {t("batch.download")}
            </button>
          </div>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        {preview && outputKeys.length > 0 && (
          <div className="om-batch-preview">
            <table className="om-eng-table">
              <thead>
                <tr>
                  <th>Вариант</th>
                  {outputKeys.map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.map((row) => (
                  <tr key={row.variant}>
                    <td>{row.variant}</td>
                    {outputKeys.map((k) => {
                      const info = row.outputs[k];
                      return (
                        <td key={k}>
                          {info ? `${info.display} ${info.unit}`.trim() : "—"}
                        </td>
                      );
                    })}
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
