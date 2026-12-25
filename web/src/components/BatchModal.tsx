import React, { useState } from "react";
import { downloadBatchZip, previewBatch } from "../api";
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
  const [variantsJson, setVariantsJson] = useState(DEFAULT_VARIANTS);
  const [formats, setFormats] = useState<string[]>(["omath", "mcdx", "pdf", "docx"]);
  const [preview, setPreview] = useState<BatchSummaryRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
          <h3>Пакетная генерация вариантов (batch_variants)</h3>
          <button type="button" className="om-btn" onClick={onClose}>
            ✕
          </button>
        </div>

        <p className="om-modal-note">
          Задайте JSON-массив вариантов исходных данных (по алиасам или именам переменных). OpenMath
          пересчитает каждый вариант и соберёт ZIP со всеми форматами + <code>summary.csv</code>.
        </p>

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
              {busy ? "Считаем..." : "Предпросмотр таблицы"}
            </button>
            <button
              type="button"
              className="om-btn om-btn-primary"
              disabled={busy || formats.length === 0}
              onClick={handleDownload}
            >
              Скачать ZIP + summary.csv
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
