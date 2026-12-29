import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useRef, useState } from "react";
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
  const { t, lang } = useI18n();
  const [varName, setVarName] = useState("M");
  const [unit, setUnit] = useState("");
  const [cells, setCells] = useState<string[][]>(() => makeGrid(3, 3, "identity"));
  const [activeCell, setActiveCell] = useState<{ r: number; c: number }>({ r: 0, c: 0 });
  const [showTsv, setShowTsv] = useState(false);
  const [tsvText, setTsvText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const cellRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const nRows = cells.length;
  const nCols = cells[0]?.length || 1;

  const focusCell = (r: number, c: number) => {
    setActiveCell({ r, c });
    window.requestAnimationFrame(() => {
      const el = cellRefs.current[`${r}:${c}`];
      if (el) {
        el.focus();
        el.select();
      }
    });
  };

  useEffect(() => {
    focusCell(0, 0);
  }, []);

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

  const applyPreset = (rows: number, cols: number, mode: "zero" | "identity" | "seq") => {
    setError(null);
    setCells(makeGrid(rows, cols, mode));
    if (cols === 1 && varName === "M") setVarName("v");
    else if (cols > 1 && varName === "v") setVarName("M");
  };

  const insertRowAfter = (afterIdx: number) => {
    if (nRows >= 12) return;
    const insertAt = Math.max(0, Math.min(nRows, afterIdx + 1));
    setCells((prev) => [
      ...prev.slice(0, insertAt),
      Array(nCols).fill("0"),
      ...prev.slice(insertAt),
    ]);
    focusCell(insertAt, Math.min(activeCell.c, nCols - 1));
  };

  const removeRowAt = (idx: number) => {
    if (nRows <= 1) return;
    const target = Math.max(0, Math.min(nRows - 1, idx));
    setCells((prev) => prev.filter((_, ri) => ri !== target));
    focusCell(Math.min(target, nRows - 2), Math.min(activeCell.c, nCols - 1));
  };

  const insertColAfter = (afterIdx: number) => {
    if (nCols >= 12) return;
    const insertAt = Math.max(0, Math.min(nCols, afterIdx + 1));
    setCells((prev) => prev.map((row) => [...row.slice(0, insertAt), "0", ...row.slice(insertAt)]));
    focusCell(Math.min(activeCell.r, nRows - 1), insertAt);
  };

  const removeColAt = (idx: number) => {
    if (nCols <= 1) return;
    const target = Math.max(0, Math.min(nCols - 1, idx));
    setCells((prev) => prev.map((row) => row.filter((_, ci) => ci !== target)));
    focusCell(Math.min(activeCell.r, nRows - 1), Math.min(target, nCols - 2));
  };

  const handleCellChange = (r: number, c: number, val: string) => {
    setCells((prev) =>
      prev.map((row, ri) => (ri === r ? row.map((v, ci) => (ci === c ? val : v)) : row))
    );
  };

  const handleCellKeyDown = (e: React.KeyboardEvent<HTMLInputElement>, r: number, c: number) => {
    const inp = e.currentTarget;
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      onInsertExpression(previewExpr);
      onClose();
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (r > 0) focusCell(r - 1, c);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (r < nRows - 1) focusCell(r + 1, c);
      return;
    }
    if (e.key === "ArrowLeft") {
      const selStart = inp.selectionStart ?? 0;
      const selEnd = inp.selectionEnd ?? 0;
      const allSelected = selStart === 0 && selEnd === inp.value.length;
      if (selStart === 0 && (selEnd === 0 || allSelected)) {
        e.preventDefault();
        if (c > 0) focusCell(r, c - 1);
        else if (r > 0) focusCell(r - 1, nCols - 1);
      }
      return;
    }
    if (e.key === "ArrowRight") {
      const selStart = inp.selectionStart ?? inp.value.length;
      const selEnd = inp.selectionEnd ?? inp.value.length;
      const allSelected = selStart === 0 && selEnd === inp.value.length;
      if (selEnd === inp.value.length && (selStart === inp.value.length || allSelected)) {
        e.preventDefault();
        if (c < nCols - 1) focusCell(r, c + 1);
        else if (r < nRows - 1) focusCell(r + 1, 0);
      }
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (r < nRows - 1) {
        focusCell(r + 1, c);
      } else if (nRows < 12) {
        insertRowAfter(r);
      }
      return;
    }
    if (e.key === "Tab") {
      if (!e.shiftKey) {
        if (c < nCols - 1) {
          e.preventDefault();
          focusCell(r, c + 1);
        } else if (r < nRows - 1) {
          e.preventDefault();
          focusCell(r + 1, 0);
        } else if (nRows < 12) {
          e.preventDefault();
          setCells((prev) => [...prev, Array(nCols).fill("0")]);
          focusCell(r + 1, 0);
        }
      } else if (c > 0) {
        e.preventDefault();
        focusCell(r, c - 1);
      } else if (r > 0) {
        e.preventDefault();
        focusCell(r - 1, nCols - 1);
      }
    }
  };

  const handleCellPaste = (e: React.ClipboardEvent<HTMLInputElement>, startR: number, startC: number) => {
    const html = e.clipboardData.getData("text/html");
    const text = e.clipboardData.getData("text/plain");
    let rawRows: string[][] = [];

    if (html && /<table\b/i.test(html)) {
      try {
        const doc = new DOMParser().parseFromString(html, "text/html");
        const tbl = doc.querySelector("table");
        if (tbl) {
          tbl.querySelectorAll("tr").forEach((tr) => {
            const rVals: string[] = [];
            tr.querySelectorAll("th, td").forEach((td) => {
              rVals.push((td.textContent || "").replace(/\u00a0/g, " ").trim());
            });
            if (rVals.some((v) => v.length > 0)) rawRows.push(rVals);
          });
        }
      } catch {
        rawRows = [];
      }
    }
    if (rawRows.length === 0) {
      if (!text || (!text.includes("\t") && !text.includes("\n") && !text.includes(";"))) {
        return;
      }
      const sep = text.includes("\t") ? "\t" : text.includes(";") ? ";" : ",";
      rawRows = text
        .replace(/\r/g, "")
        .split("\n")
        .filter((l) => l.trim().length > 0)
        .map((l) => l.split(sep).map((c) => c.trim().replace(/\u00a0/g, "")));
    }
    if (rawRows.length === 0) return;

    e.preventDefault();
    setError(null);

    let detectedUnit = "";
    let bodyStart = 0;
    const unitMatch = rawRows[0].join(" ").match(/[\[\(]\s*([A-Za-zА-Яа-яµμ°/^*0-9·]+)\s*[\]\)]/);
    const firstIsHeader =
      rawRows.length > 1 &&
      rawRows[0].every((p) => p === "" || !/^-?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?$/.test(p));
    if (firstIsHeader) {
      bodyStart = 1;
      if (unitMatch && unitMatch[1]) {
        detectedUnit = unitMatch[1].trim();
      }
    }

    const bodyRows = rawRows.slice(bodyStart, bodyStart + 12);
    if (bodyRows.length === 0) return;
    const pCols = Math.min(12, Math.max(1, ...bodyRows.map((r) => r.length)));
    const nextRows = Math.min(12, Math.max(nRows, startR + bodyRows.length));
    const nextCols = Math.min(12, Math.max(nCols, startC + pCols));

    const nextGrid = Array.from({ length: nextRows }, (_, ri) =>
      Array.from({ length: nextCols }, (_, ci) => cells[ri]?.[ci] ?? "0")
    );
    bodyRows.forEach((pRow, dr) => {
      if (startR + dr >= 12) return;
      pRow.slice(0, 12 - startC).forEach((val, dc) => {
        const cleaned = val.replace(",", ".").trim();
        if (cleaned !== "") nextGrid[startR + dr][startC + dc] = cleaned;
      });
    });

    if (detectedUnit && !unit.trim()) {
      setUnit(detectedUnit);
    }
    setCells(nextGrid);
    setNotice(
      `Вставлено из Excel: ${bodyRows.length}×${pCols}${detectedUnit ? ` (ед.: ${detectedUnit})` : ""}`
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
      setNotice(`Скопировано для Excel/Word${u ? ` [${u}]` : ""}`);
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
              {nRows} × {nCols} · {nCols === 1 && nRows > 1
                ? (lang === "ru" ? "Вектор" : "Vector")
                : (lang === "ru" ? "Матрица" : "Matrix")}
            </div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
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
          <button type="button" className="om-mini-btn" onClick={() => insertRowAfter(activeCell.r)}>
            + Строка
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={nRows <= 1}
            onClick={() => removeRowAt(activeCell.r)}
          >
            − Строка
          </button>
          <button type="button" className="om-mini-btn" onClick={() => insertColAfter(activeCell.c)}>
            + Столбец
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={nCols <= 1}
            onClick={() => removeColAt(activeCell.c)}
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

        {notice && <div className="om-table-note" data-testid="matrix-editor-notice">{notice}</div>}
        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-matrix-grid-wrap" data-testid="matrix-editor-grid">
          <table className="om-matrix-grid-table">
            <tbody>
              {cells.map((row, rIdx) => (
                <tr key={rIdx}>
                  {row.map((val, cIdx) => (
                    <td key={cIdx} data-current={activeCell.c === cIdx}>
                      <input
                        ref={(el) => {
                          cellRefs.current[`${rIdx}:${cIdx}`] = el;
                        }}
                        type="text"
                        aria-label={`Ячейка ${rIdx + 1},${cIdx + 1}`}
                        data-row={rIdx}
                        data-col={cIdx}
                        className={`om-mini-input om-matrix-cell-input ${
                          activeCell.r === rIdx && activeCell.c === cIdx ? "om-matrix-cell-active" : ""
                        }`}
                        value={val}
                        onFocus={() => setActiveCell({ r: rIdx, c: cIdx })}
                        onKeyDown={(e) => handleCellKeyDown(e, rIdx, cIdx)}
                        onPaste={(e) => handleCellPaste(e, rIdx, cIdx)}
                        onChange={(e) => handleCellChange(rIdx, cIdx, e.target.value)}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="om-table-note">
          <strong>R{activeCell.r + 1}C{activeCell.c + 1}</strong>
          {lang === "ru"
            ? " · Tab и стрелки для навигации · Enter для перехода вниз · Ctrl+V из Excel · Ctrl+Enter для вставки"
            : " · Tab and arrows to navigate · Enter to move down · Ctrl+V from Excel · Ctrl+Enter to insert"}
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
