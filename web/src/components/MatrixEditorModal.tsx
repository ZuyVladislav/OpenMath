import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface MatrixEditorModalProps {
  onInsertExpression: (expression: string) => void;
  onClose: () => void;
}

function makeGrid(rows: number, cols: number, mode: "zero" | "identity" | "seq" = "zero"): string[][] {
  return Array.from({ length: rows }, (_, r) =>
    Array.from({ length: cols }, (_, c) => {
      if (mode === "identity") return r === c ? "1" : "0";
      if (mode === "seq") return String(r * cols + c + 1);
      return "0";
    })
  );
}

export const MatrixEditorModal: React.FC<MatrixEditorModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { t } = useI18n();
  const [varName, setVarName] = useState("M");
  const [unit, setUnit] = useState("");
  const [cells, setCells] = useState<string[][]>(() => makeGrid(3, 3, "identity"));
  const [showTsv, setShowTsv] = useState(false);
  const [tsvText, setTsvText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const nRows = cells.length;
  const nCols = cells[0]?.length || 1;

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

  const resize = (nextRows: number, nextCols: number) => {
    const rClamped = Math.max(1, Math.min(12, nextRows));
    const cClamped = Math.max(1, Math.min(12, nextCols));
    setCells((prev) =>
      Array.from({ length: rClamped }, (_, r) =>
        Array.from({ length: cClamped }, (_, c) => prev[r]?.[c] ?? "0")
      )
    );
  };

  const applyPreset = (rows: number, cols: number, mode: "zero" | "identity" | "seq") => {
    setError(null);
    setCells(makeGrid(rows, cols, mode));
    if (cols === 1 && varName === "M") setVarName("v");
    else if (cols > 1 && varName === "v") setVarName("M");
  };

  const handleCellChange = (r: number, c: number, val: string) => {
    setCells((prev) =>
      prev.map((row, ri) => (ri === r ? row.map((v, ci) => (ci === c ? val : v)) : row))
    );
  };

  const handleApplyTsv = () => {
    setError(null);
    const lines = tsvText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length === 0) {
      setError("Вставьте хотя бы одну строку чисел из Excel (TSV/CSV)");
      return;
    }
    const first = lines[0];
    const unitMatch = first.match(/[\[\(]\s*([A-Za-zА-Яа-яµμ°/^*0-9]+)\s*[\]\)]/);
    const sep = first.includes("\t") ? "\t" : first.includes(";") ? ";" : /[,\s]+/;
    const firstParts = first.split(sep).map((s) => s.trim()).filter(Boolean);
    const startIdx =
      firstParts.every((p) => !/^-?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?$/.test(p)) && lines.length > 1
        ? 1
        : 0;
    if (startIdx === 1 && unitMatch && unitMatch[1] && !unit.trim()) {
      setUnit(unitMatch[1].trim());
    }
    const parsed = lines
      .slice(startIdx, startIdx + 12)
      .map((l) =>
        l
          .split(sep)
          .map((s) => s.trim().replace(/\u00a0/g, "").replace(",", "."))
          .filter((s) => s.length > 0)
          .slice(0, 12)
      )
      .filter((r) => r.length > 0);
    if (parsed.length === 0) {
      setError("Не удалось распознать числовые строки");
      return;
    }
    const maxCols = Math.max(1, ...parsed.map((r) => r.length));
    const normalized = parsed.map((r) =>
      Array.from({ length: maxCols }, (_, ci) => r[ci] ?? "0")
    );
    setCells(normalized);
    setShowTsv(false);
    setTsvText("");
  };

  const handleCopyMatrixForOffice = async () => {
    const u = unit.trim();
    const hdr = u ? `${varName.trim() || "M"} [${u}]` : "";
    const tsvLines = cells.map((r) => r.join("\t"));
    const tsv = hdr ? [hdr, ...tsvLines].join("\n") : tsvLines.join("\n");
    const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const html =
      '<table style="border-collapse:collapse;font-family:Times New Roman,serif;font-size:12pt;color:#000;background:#fff;">' +
      (hdr ? `<thead><tr><th colspan="${nCols}" style="border:1px solid #000;padding:4px 8px;">${esc(hdr)}</th></tr></thead>` : "") +
      "<tbody>" +
      cells
        .map(
          (r) =>
            "<tr>" +
            r.map((v) => `<td style="border:1px solid #000;padding:3px 8px;text-align:right;">${esc(v)}</td>`).join("") +
            "</tr>"
        )
        .join("") +
      "</tbody></table>";
    try {
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/plain": new Blob([tsv], { type: "text/plain" }),
            "text/html": new Blob([html], { type: "text/html" }),
          }),
        ]);
      } else if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(tsv);
      }
      setError(null);
    } catch {
      setError("Не удалось скопировать в буфер обмена");
    }
  };

  const previewExpr = useMemo(() => {
    const safeName = (varName.trim() || "M").replace(/\s+/g, "_");
    const cleanCell = (raw: string) => {
      const s = raw.trim().replace(",", ".");
      return s || "0";
    };
    const u = unit.trim();
    const rhs =
      nCols === 1 && nRows > 1
        ? `vector(${cells.map((r) => cleanCell(r[0])).join(", ")})`
        : `matrix([${cells.map((r) => `[${r.map(cleanCell).join(", ")}]`).join(", ")}])`;
    return u ? `${safeName} := ${rhs} * (1 ${u})` : `${safeName} := ${rhs}`;
  }, [varName, unit, cells, nCols, nRows]);

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-matrix-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Конструктор матриц и векторов"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("matEdit.title")}</h3>
            <div className="om-table-note">
              {nRows} × {nCols} ({nCols === 1 && nRows > 1 ? "vector" : "matrix"})
            </div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            ✕
          </button>
        </div>

        <div className="om-matrix-toolbar">
          <label className="om-inline-field">
            {t("matEdit.name")}:
            <input
              aria-label="Имя матрицы"
              className="om-mini-input om-w-65"
              value={varName}
              onChange={(e) => setVarName(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            {t("matEdit.unit")}:
            <input
              aria-label="Единица матрицы"
              className="om-mini-input om-w-80"
              placeholder="mm, kN..."
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
            />
          </label>
          <button type="button" className="om-mini-btn" onClick={() => resize(nRows + 1, nCols)}>
            + Строка
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={nRows <= 1}
            onClick={() => resize(nRows - 1, nCols)}
          >
            − Строка
          </button>
          <button type="button" className="om-mini-btn" onClick={() => resize(nRows, nCols + 1)}>
            + Столбец
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={nCols <= 1}
            onClick={() => resize(nRows, nCols - 1)}
          >
            − Столбец
          </button>
        </div>

        <div className="om-matrix-presets">
          <span className="om-batch-bar-label">{t("matEdit.presets")}:</span>
          <button type="button" className="om-mini-btn" onClick={() => applyPreset(2, 2, "seq")}>
            2×2
          </button>
          <button type="button" className="om-mini-btn" onClick={() => applyPreset(3, 3, "seq")}>
            3×3
          </button>
          <button type="button" className="om-mini-btn" onClick={() => applyPreset(4, 4, "seq")}>
            4×4
          </button>
          <button type="button" className="om-mini-btn" onClick={() => applyPreset(4, 1, "seq")}>
            Вектор 4×1
          </button>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => applyPreset(Math.max(2, nRows), Math.max(2, nRows), "identity")}
          >
            Единичная I
          </button>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => applyPreset(nRows, nCols, "zero")}
          >
            Нулевая 0
          </button>
          <button type="button" className="om-mini-btn" onClick={() => setShowTsv((v) => !v)}>
            Вставить TSV из Excel
          </button>
          <button
            type="button"
            className="om-mini-btn"
            title="Скопировать матрицу в буфер обмена для Excel/Word с сохранением единиц"
            onClick={() => void handleCopyMatrixForOffice()}
          >
            Копировать Excel/Word
          </button>
        </div>

        {showTsv && (
          <div className="om-batch-tsv-box">
            <textarea
              className="om-batch-json om-batch-json-compact"
              rows={3}
              placeholder={"1\t2\t3\n4\t5\t6\n7\t8\t9"}
              value={tsvText}
              onChange={(e) => setTsvText(e.target.value)}
            />
            <div className="om-batch-btns">
              <button type="button" className="om-btn om-btn-primary" onClick={handleApplyTsv}>
                Заполнить матрицу
              </button>
              <button type="button" className="om-btn" onClick={() => setShowTsv(false)}>
                Отмена
              </button>
            </div>
          </div>
        )}

        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-matrix-grid-wrap" data-testid="matrix-editor-grid">
          <table className="om-matrix-grid-table">
            <tbody>
              {cells.map((row, rIdx) => (
                <tr key={rIdx}>
                  {row.map((val, cIdx) => (
                    <td key={cIdx}>
                      <input
                        type="text"
                        aria-label={`Ячейка ${rIdx + 1},${cIdx + 1}`}
                        className="om-mini-input om-matrix-cell-input"
                        value={val}
                        onChange={(e) => handleCellChange(rIdx, cIdx, e.target.value)}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="om-matrix-preview" data-testid="matrix-editor-preview">
          <span className="om-batch-bar-label">{t("matEdit.preview")}:</span>
          <code>{previewExpr}</code>
        </div>

        <div className="om-modal-footer">
          <button
            type="button"
            className="om-btn om-btn-primary"
            onClick={() => {
              onInsertExpression(previewExpr);
              onClose();
            }}
          >
            {t("handbook.insertBtn")}
          </button>
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
