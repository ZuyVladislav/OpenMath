import { localizeDisplayUnit } from "../displayUnits";
import { useI18n } from "../i18n";
import { Download, Lock, LockOpen, Minus, Plus, Printer } from "lucide-react";
import React, { useLayoutEffect, useRef, useState } from "react";
import { exportExcelComponentXlsx, importExcelComponentXlsx, importTableFile } from "../api";
import type { Region } from "../types";

const plotNames: Record<string, string> = {
  mesh2d: "FEM Mesh 2D",
  truss3d: "FEM Truss 3D",
  truss2d: "FEM Truss 2D",
  tornado: "Tornado",
  polar: "Polar r(θ)",
  histogram: "Histogram",
  quiver: "Quiver 2D",
  contour: "Contour",
};

interface CardProps {
  region: Region;
  selected: boolean;
  onChange: (updated: Region) => void;
}

export const TextRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const taRef = useRef<HTMLTextAreaElement | null>(null);
  useLayoutEffect(() => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    if (el.scrollHeight > 0) {
      el.style.height = `${el.scrollHeight}px`;
    }
  }, [region.text, region.width, region.text_style]);

  return (
    <div className={`om-text-card om-text-${region.text_style}`}>
      <textarea
        ref={taRef}
        className="om-text-area"
        rows={Math.max(1, (region.text || "").split("\n").length)}
        value={region.text}
        placeholder="Введите пояснительный текст или заголовок..."
        onChange={(e) => onChange({ ...region, text: e.target.value })}
      />
      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Стиль:
            <select
              value={region.text_style}
              onChange={(e) =>
                onChange({ ...region, text_style: e.target.value as Region["text_style"] })
              }
            >
              <option value="title">Заголовок листа</option>
              <option value="heading">Заголовок раздела</option>
              <option value="body">Обычный текст</option>
              <option value="note">Примечание</option>
            </select>
          </label>
        </div>
      )}
    </div>
  );
};

export const TableRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const cellRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const [activeCell, setActiveCell] = useState<{ r: number; c: number } | null>(null);
  const [importErr, setImportErr] = useState<string | null>(null);
  const [importNote, setImportNote] = useState<string | null>(null);
  const [autoFitCols, setAutoFitCols] = useState<boolean>(true);
  const [dragOver, setDragOver] = useState<boolean>(false);
  const [excelModeManual, setExcelModeManual] = useState<boolean>(false);

  const hasFormulas = React.useMemo(
    () => region.rows.some((r) => r.some((c) => typeof c === "string" && c.trim().startsWith("="))),
    [region.rows]
  );
  const isExcelMode =
    excelModeManual ||
    hasFormulas ||
    Boolean(region.excel_inputs?.length) ||
    Boolean(region.excel_outputs?.length) ||
    Boolean(region.excel_xlsx_b64);

  const computedGrid = Array.isArray(region.result?.value)
    ? (region.result?.value as Array<Array<string | number | boolean>>)
    : null;

  const colIdxToLetter = (ci: number): string => {
    let n = ci + 1;
    let out = "";
    while (n > 0) {
      const rem = (n - 1) % 26;
      out = String.fromCharCode(65 + rem) + out;
      n = Math.floor((n - 1) / 26);
    }
    return out;
  };

  const colCount = Math.max(region.headers.length, region.rows[0]?.length || 2);
  const units = Array.from({ length: colCount }, (_, i) => region.column_units?.[i] || "");

  const focusTableCell = (r: number, c: number) => {
    setActiveCell({ r, c });
    window.requestAnimationFrame(() => {
      // При переносе таблицы за границу штампа React заново создает ячейки на следующем листе.
      const el = cellRefs.current[`${r}:${c}`] ?? document.querySelector<HTMLInputElement>(
        `[data-region-id="${CSS.escape(region.id)}"] input[data-table-row="${r}"][data-table-col="${c}"]`
      );
      if (el) {
        el.focus();
        el.select();
      }
    });
  };

  const colWidthsPct = React.useMemo(() => {
    if (!autoFitCols || colCount <= 1) {
      return Array.from({ length: colCount }, () => `${(100 / Math.max(colCount, 1)).toFixed(2)}%`);
    }
    const weights = Array.from({ length: colCount }, (_, ci) => {
      let maxLen = 5;
      const h = region.headers[ci] || "";
      const u = units[ci] || "";
      maxLen = Math.max(maxLen, h.length * 1.15, u.length + 2);
      for (const row of region.rows.slice(0, 120)) {
        maxLen = Math.max(maxLen, String(row[ci] ?? "").length);
      }
      return Math.min(36, Math.max(5, maxLen));
    });
    const sum = weights.reduce((a, b) => a + b, 0) || colCount;
    return weights.map((w) => `${Math.max(10, (w / sum) * 100).toFixed(2)}%`);
  }, [autoFitCols, colCount, region.headers, region.rows, units]);

  const updateCell = (rIdx: number, cIdx: number, val: string) => {
    const nextRows = region.rows.map((row, ri) =>
      ri === rIdx ? row.map((cell, ci) => (ci === cIdx ? val : cell)) : row
    );
    onChange({ ...region, rows: nextRows });
  };

  const updateHeader = (cIdx: number, val: string) => {
    const next = Array.from({ length: colCount }, (_, i) => (i === cIdx ? val : region.headers[i] || `Col_${i + 1}`));
    onChange({ ...region, headers: next });
  };

  const updateUnit = (cIdx: number, val: string) => {
    const nextUnits = units.map((u, i) => (i === cIdx ? val : u));
    onChange({ ...region, column_units: nextUnits });
  };

  const addRow = () => {
    const nextIdx = region.rows.length;
    onChange({ ...region, rows: [...region.rows, Array(colCount).fill("")] });
    focusTableCell(nextIdx, activeCell ? Math.min(activeCell.c, colCount - 1) : 0);
  };

  const removeLastRow = () => {
    if (region.rows.length <= 1) return;
    const dropIdx = activeCell && activeCell.r < region.rows.length ? activeCell.r : region.rows.length - 1;
    onChange({ ...region, rows: region.rows.filter((_, ri) => ri !== dropIdx) });
  };

  const addCol = () => {
    onChange({
      ...region,
      headers: [...region.headers, `Col_${colCount + 1}`],
      column_units: [...units, ""],
      rows: region.rows.map((r) => [...r, ""]),
    });
  };

  const removeLastCol = () => {
    if (colCount <= 1) return;
    const dropIdx = activeCell && activeCell.c < colCount ? activeCell.c : colCount - 1;
    onChange({
      ...region,
      headers: region.headers.filter((_, ci) => ci !== dropIdx),
      column_units: units.filter((_, ci) => ci !== dropIdx),
      rows: region.rows.map((r) => r.filter((_, ci) => ci !== dropIdx)),
    });
  };

  const handleTableCellKeyDown = (e: React.KeyboardEvent<HTMLInputElement>, ri: number, ci: number) => {
    const inp = e.currentTarget;
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (ri > 0) focusTableCell(ri - 1, ci);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (ri < region.rows.length - 1) focusTableCell(ri + 1, ci);
      return;
    }
    if (e.key === "ArrowLeft") {
      const s = inp.selectionStart ?? 0;
      const en = inp.selectionEnd ?? 0;
      if (s === 0 && (en === 0 || en === inp.value.length)) {
        e.preventDefault();
        if (ci > 0) focusTableCell(ri, ci - 1);
        else if (ri > 0) focusTableCell(ri - 1, colCount - 1);
      }
      return;
    }
    if (e.key === "ArrowRight") {
      const s = inp.selectionStart ?? inp.value.length;
      const en = inp.selectionEnd ?? inp.value.length;
      if (en === inp.value.length && (s === inp.value.length || s === 0)) {
        e.preventDefault();
        if (ci < colCount - 1) focusTableCell(ri, ci + 1);
        else if (ri < region.rows.length - 1) focusTableCell(ri + 1, 0);
      }
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (ri < region.rows.length - 1) {
        focusTableCell(ri + 1, ci);
      } else {
        const nextIdx = region.rows.length;
        onChange({ ...region, rows: [...region.rows, Array(colCount).fill("")] });
        focusTableCell(nextIdx, ci);
      }
      return;
    }
    if (e.key === "Tab") {
      if (!e.shiftKey) {
        if (ci < colCount - 1) {
          e.preventDefault();
          focusTableCell(ri, ci + 1);
        } else if (ri < region.rows.length - 1) {
          e.preventDefault();
          focusTableCell(ri + 1, 0);
        } else {
          e.preventDefault();
          const nextIdx = region.rows.length;
          onChange({ ...region, rows: [...region.rows, Array(colCount).fill("")] });
          focusTableCell(nextIdx, 0);
        }
      } else if (ci > 0) {
        e.preventDefault();
        focusTableCell(ri, ci - 1);
      } else if (ri > 0) {
        e.preventDefault();
        focusTableCell(ri - 1, colCount - 1);
      }
    }
  };

  // Excel / Word / CSV clipboard paste (HTML <table> or TSV/CSV with unit-header extraction)
  const handleCellPaste = (e: React.ClipboardEvent<HTMLInputElement>, startR: number, startC: number) => {
    const html = e.clipboardData.getData("text/html");
    const text = e.clipboardData.getData("text/plain");
    let pastedRows: string[][] = [];

    if (html && /<table\b/i.test(html)) {
      try {
        const doc = new DOMParser().parseFromString(html, "text/html");
        const tbl = doc.querySelector("table");
        if (tbl) {
          tbl.querySelectorAll("tr").forEach((tr) => {
            const cells: string[] = [];
            tr.querySelectorAll("th, td").forEach((td) => {
              const span = Math.max(1, parseInt(td.getAttribute("colspan") || "1", 10) || 1);
              cells.push((td.textContent || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim());
              for (let k = 1; k < span; k += 1) cells.push("");
            });
            if (cells.length > 0) pastedRows.push(cells);
          });
        }
      } catch {
        pastedRows = [];
      }
    }

    if (pastedRows.length === 0) {
      if (!text || (!text.includes("\t") && !text.includes("\n") && !text.includes(";"))) return;
      const lines = text
        .replace(/\r/g, "")
        .split("\n")
        .filter((line) => line.length > 0);
      if (lines.length === 0) return;
      const delim = text.includes("\t") ? "\t" : text.includes(";") ? ";" : ",";
      pastedRows = lines.map((line) => line.split(delim).map((c) => c.trim().replace(/\u00a0/g, " ")));
    }

    if (pastedRows.length === 0) return;
    e.preventDefault();

    const unitHdrRe = /^(.*?)\s*[\[\(]\s*([^\[\]\(\)]+?)\s*[\]\)]\s*$/;
    let bodyOffset = 0;
    const pasteCols = Math.max(...pastedRows.map((r) => r.length));
    const neededCols = Math.max(colCount, startC + pasteCols);
    const nextHeaders = Array.from({ length: neededCols }, (_, i) => region.headers[i] || `Col_${i + 1}`);
    const nextUnits = Array.from({ length: neededCols }, (_, i) => units[i] || "");

    // Detect full table paste at (0,0) with header row containing units or non-numeric labels
    if (startR === 0 && startC === 0 && pastedRows.length >= 2) {
      const firstRow = pastedRows[0];
      const hasUnitHdr = firstRow.some((c) => unitHdrRe.test(c));
      const allNonNum = firstRow.every((c) => c === "" || !/^-?\d+(?:[.,]\d+)?$/.test(c.replace(/\s/g, "")));
      if (hasUnitHdr || allNonNum) {
        bodyOffset = 1;
        firstRow.forEach((h, i) => {
          const m = h.match(unitHdrRe);
          if (m && m[1].trim()) {
            nextHeaders[i] = m[1].trim();
            nextUnits[i] = m[2].trim();
          } else if (h) {
            nextHeaders[i] = h;
          }
        });
        // Optional second row with pure bracketed units like [m], [kN], [MPa]
        if (pastedRows.length >= 3) {
          const secondRow = pastedRows[1];
          const looksUnitRow = secondRow.every(
            (c) => c === "" || /^[\[\(][^\]\)]+[\]\)]$/.test(c)
          );
          if (looksUnitRow && secondRow.some((c) => c !== "")) {
            secondRow.forEach((u, i) => {
              const cleanU = u.replace(/^[\[\(]|[\]\)]$/g, "").trim();
              if (cleanU) nextUnits[i] = cleanU;
            });
            bodyOffset = 2;
          }
        }
      }
    }

    const bodyRows = pastedRows.slice(bodyOffset);
    const neededRows = Math.max(region.rows.length, startR + bodyRows.length);
    const nextRows: Array<Array<string | number>> = Array.from({ length: neededRows }, (_, ri) =>
      Array.from({ length: neededCols }, (_, ci) => region.rows[ri]?.[ci] ?? "")
    );
    bodyRows.forEach((pRow, dr) => {
      pRow.forEach((val, dc) => {
        nextRows[startR + dr][startC + dc] = val;
      });
    });
    onChange({ ...region, headers: nextHeaders, column_units: nextUnits, rows: nextRows });
    const hasUnits = nextUnits.some(Boolean);
    setImportNote(
      `Вставлено из буфера: ${bodyRows.length}×${pasteCols}${hasUnits ? " (с единицами)" : ""}`
    );
  };

  const handleCopyForOffice = async () => {
    const hdrLine = region.headers.map((h, i) => (units[i] ? `${h} [${units[i]}]` : h));
    const tsv = [
      hdrLine.join("\t"),
      ...region.rows.map((r) => Array.from({ length: colCount }, (_, i) => String(r[i] ?? "")).join("\t")),
    ].join("\n");
    const esc = (s: string) =>
      s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const htmlTable =
      '<table style="border-collapse:collapse;font-family:Times New Roman,serif;font-size:12pt;color:#000;background:#fff;">' +
      "<thead><tr>" +
      hdrLine
        .map((h) => `<th style="border:1px solid #000;padding:4px 8px;font-weight:bold;">${esc(h)}</th>`)
        .join("") +
      "</tr></thead><tbody>" +
      region.rows
        .map(
          (r) =>
            "<tr>" +
            Array.from({ length: colCount }, (_, i) => `<td style="border:1px solid #000;padding:3px 8px;">${esc(String(r[i] ?? ""))}</td>`).join("") +
            "</tr>"
        )
        .join("") +
      "</tbody></table>";
    try {
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/plain": new Blob([tsv], { type: "text/plain" }),
            "text/html": new Blob([htmlTable], { type: "text/html" }),
          }),
        ]);
      } else if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(tsv);
      }
      setImportNote("Скопировано для Excel/Word (с единицами)");
    } catch {
      setImportErr("Не удалось записать в буфер обмена");
    }
  };

  const runTableImport = async (file: File) => {
    setImportErr(null);
    setImportNote(null);
    try {
      if (isExcelMode && /\.xlsx$/i.test(file.name)) {
        const parsed = await importExcelComponentXlsx(file);
        onChange({
          ...region,
          headers: parsed.headers,
          rows: parsed.rows,
          column_units: parsed.headers.map(() => ""),
          excel_xlsx_b64: "",
        });
        setImportNote(`ExcelComponent: ${parsed.rows.length}×${parsed.headers.length}, формул: ${parsed.formula_count} (${file.name})`);
        return;
      }
      const parsed = await importTableFile(file);
      onChange({
        ...region,
        table_name: parsed.table_name || region.table_name,
        headers: parsed.headers,
        rows: parsed.rows,
        column_units: parsed.column_units,
      });
      setImportNote(`Загружено: ${parsed.rows.length}×${parsed.headers.length} (${file.name})`);
    } catch (err) {
      setImportErr(err instanceof Error ? err.message : String(err));
    }
  };

  const handleExportXlsx = async () => {
    setImportErr(null);
    try {
      const blob = await exportExcelComponentXlsx(region.rows, region.headers, region.table_name || "Sheet1");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${(region.table_name || "ExcelComponent").replace(/[^\wА-Яа-я -]/g, "")}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
      setImportNote("Экспортировано в .xlsx (с формулами)");
    } catch (err) {
      setImportErr(err instanceof Error ? err.message : String(err));
    }
  };

  const excelInputs = region.excel_inputs ?? [];
  const excelOutputs = region.excel_outputs ?? [];

  const updateExcelInputs = (next: Array<{ sheet?: string; cell?: string; expr?: string; unit?: string }>) => {
    onChange({ ...region, excel_inputs: next, excel_xlsx_b64: "" });
  };
  const updateExcelOutputs = (next: Array<{ name?: string; sheet?: string; cell_range?: string; unit?: string }>) => {
    onChange({ ...region, excel_outputs: next, excel_xlsx_b64: "" });
  };

  const handleImportExcel = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await runTableImport(file);
    e.target.value = "";
  };

  const handleDropFile = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file && /\.(xlsx|csv|tsv)$/i.test(file.name)) {
      await runTableImport(file);
    }
  };

  const handleExportCsv = () => {
    const hdrLine = region.headers
      .map((h, i) => (units[i] ? `${h} [${units[i]}]` : h))
      .join(";");
    const bodyLines = region.rows.map((r) => r.map((c) => String(c)).join(";"));
    const csv = "\uFEFF" + [hdrLine, ...bodyLines].join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(region.table_name || "table").replace(/[^\wА-Яа-я -]/g, "")}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      className={`om-table-card ${dragOver ? "om-table-drop-active" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={handleDropFile}
    >
      <div className="om-table-header-row">
        <input
          type="text"
          className="om-table-title-input"
          value={region.table_name}
          placeholder="Имя таблицы / матрицы (для формул)"
          onChange={(e) => onChange({ ...region, table_name: e.target.value })}
        />
        <div className="om-table-actions" onMouseDown={(e) => e.stopPropagation()}>
          <input
            ref={fileRef}
            type="file"
            accept=".xlsx,.csv,.tsv"
            style={{ display: "none" }}
            onChange={handleImportExcel}
          />
          <button
            type="button"
            className="om-mini-btn"
            title="Импорт таблицы из Excel (.xlsx) или CSV/TSV"
            onClick={() => fileRef.current?.click()}
          >
            Импорт CSV/XLSX
          </button>
          <button
            type="button"
            className={`om-mini-btn ${isExcelMode ? "om-mini-btn-active" : ""}`}
            data-testid="table-excel-mode-btn"
            title="Включить режим живого ExcelComponent (формулы =SUM/AVERAGE/IF/VLOOKUP/INDEX/MATCH и связи с переменными листа)"
            onClick={() => setExcelModeManual((v) => !v)}
          >
            fx Excel
          </button>
          {isExcelMode && (
            <button
              type="button"
              className="om-mini-btn"
              title="Экспортировать ExcelComponent в .xlsx с сохранением формул"
              onClick={() => void handleExportXlsx()}
            >
              Экспорт .xlsx
            </button>
          )}
          <button
            type="button"
            className="om-mini-btn"
            title="Экспортировать таблицу в CSV (UTF-8)"
            onClick={handleExportCsv}
          >
            Экспорт CSV
          </button>
          <button
            type="button"
            className="om-mini-btn"
            title="Копировать таблицу в буфер обмена для Excel/Word с сохранением единиц"
            onClick={() => void handleCopyForOffice()}
          >
            Копировать Excel/Word
          </button>
          <button
            type="button"
            className={`om-mini-btn ${autoFitCols ? "om-mini-btn-active" : ""}`}
            title="Автоподбор ширины столбцов по содержимому"
            onClick={() => setAutoFitCols((v) => !v)}
          >
            Автоширина
          </button>
          <button
            type="button"
            className="om-mini-btn"
            aria-label="Добавить строку"
            title="Добавить строку в конец таблицы"
            onClick={addRow}
          >
            + Строка
          </button>
          <button
            type="button"
            className="om-mini-btn"
            aria-label="Удалить строку"
            title="Удалить последнюю строку"
            disabled={region.rows.length <= 1}
            onClick={removeLastRow}
          >
            − Строка
          </button>
          <button
            type="button"
            className="om-mini-btn"
            aria-label="Добавить столбец"
            title="Добавить столбец справа"
            onClick={addCol}
          >
            + Столбец
          </button>
          <button
            type="button"
            className="om-mini-btn"
            aria-label="Удалить столбец"
            title="Удалить последний столбец"
            disabled={colCount <= 1}
            onClick={removeLastCol}
          >
            − Столбец
          </button>
        </div>
      </div>
      {isExcelMode && activeCell && (
        <div
          className="om-excel-formula-bar"
          data-testid="excel-formula-bar"
          onMouseDown={(e) => e.stopPropagation()}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "6px",
            padding: "3px 6px",
            borderBottom: "1px solid #d9dfe8",
            background: "#f8fafc",
            fontSize: "12px",
          }}
        >
          <span style={{ fontFamily: "monospace", fontWeight: 600, minWidth: "34px", color: "#334155" }}>
            {colIdxToLetter(activeCell.c)}
            {activeCell.r + 1}
          </span>
          <span style={{ color: "#64748b", fontStyle: "italic", fontWeight: 600 }}>fx</span>
          <input
            type="text"
            className="om-cell-input"
            style={{ flex: 1, background: "#ffffff", border: "1px solid #cbd5e1", borderRadius: "3px", padding: "2px 6px" }}
            value={String(region.rows[activeCell.r]?.[activeCell.c] ?? "")}
            placeholder="Число, текст или формула (=SUM(A1:A3), =IF(...), =VLOOKUP(...))"
            onChange={(e) => updateCell(activeCell.r, activeCell.c, e.target.value)}
          />
        </div>
      )}
      <table className="om-eng-table" data-excel-component={isExcelMode ? "true" : "false"}>
        <colgroup>
          {isExcelMode && <col style={{ width: "26px" }} />}
          {colWidthsPct.map((wPct, ci) => (
            <col key={ci} style={{ width: wPct }} />
          ))}
        </colgroup>
        {region.headers.length > 0 && (
          <thead>
            {isExcelMode && (
              <tr style={{ background: "#f1f5f9", fontSize: "11px", color: "#475569" }}>
                <th style={{ width: "26px", textAlign: "center" }}>#</th>
                {Array.from({ length: colCount }, (_, ci) => (
                  <th key={ci} style={{ textAlign: "center", fontWeight: 600, padding: "2px 4px" }}>
                    {colIdxToLetter(ci)}
                  </th>
                ))}
              </tr>
            )}
            <tr>
              {isExcelMode && <th style={{ width: "26px", background: "#f8fafc" }} />}
              {region.headers.map((h, ci) => (
                <th key={ci} data-current={activeCell?.c === ci}>
                  <input
                    className="om-cell-input om-cell-hdr"
                    value={h}
                    onChange={(e) => updateHeader(ci, e.target.value)}
                  />
                </th>
              ))}
            </tr>
            <tr className="om-table-units-row">
              {isExcelMode && <th style={{ width: "26px", background: "#f8fafc" }} />}
              {units.map((u, ci) => (
                <th key={ci} title="Единица измерения столбца (например mm, kN, MPa)">
                  <input
                    className="om-cell-input om-cell-unit"
                    value={u}
                    placeholder="[ед.]"
                    onChange={(e) => updateUnit(ci, e.target.value)}
                  />
                </th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {region.rows.map((row, ri) => (
            <tr key={ri}>
              {isExcelMode && (
                <td
                  style={{
                    width: "26px",
                    textAlign: "center",
                    fontSize: "11px",
                    color: "#64748b",
                    background: "#f8fafc",
                    userSelect: "none",
                  }}
                >
                  {ri + 1}
                </td>
              )}
              {row.map((cell, ci) => {
                const rawStr = String(cell ?? "");
                const isFormula = rawStr.trim().startsWith("=");
                const isFocusedCell = activeCell?.r === ri && activeCell?.c === ci;
                const compVal = computedGrid?.[ri]?.[ci];
                const displayVal =
                  isExcelMode && isFormula && !isFocusedCell && compVal !== undefined && compVal !== ""
                    ? String(compVal)
                    : rawStr;
                return (
                  <td key={ci} data-current={activeCell?.c === ci} title={isFormula ? rawStr : undefined}>
                    <input
                      ref={(el) => {
                        cellRefs.current[`${ri}:${ci}`] = el;
                      }}
                      className="om-cell-input"
                      data-numeric={/^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:e[+-]?\d+)?$/i.test(displayVal.trim())}
                      data-formula={isFormula ? "true" : "false"}
                      data-table-row={ri}
                      data-table-col={ci}
                      value={displayVal}
                      onFocus={() => setActiveCell({ r: ri, c: ci })}
                      onBlur={() => {
                        if (isFocusedCell) setActiveCell(null);
                      }}
                      onKeyDown={(e) => handleTableCellKeyDown(e, ri, ci)}
                      onPaste={(e) => handleCellPaste(e, ri, ci)}
                      onChange={(e) => updateCell(ri, ci, e.target.value)}
                    />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {isExcelMode && (selected || excelInputs.length > 0 || excelOutputs.length > 0) && (
        <div
          className="om-excel-bindings"
          data-testid="excel-bindings-panel"
          onMouseDown={(e) => e.stopPropagation()}
          style={{
            display: "flex",
            flexDirection: "column",
            gap: "4px",
            padding: "6px 8px",
            borderTop: "1px solid #d9dfe8",
            background: "#f8fafc",
            fontSize: "11px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
            <strong style={{ color: "#334155" }}>Входы листа:</strong>
            {excelInputs.map((inp, idx) => (
              <span key={idx} style={{ display: "inline-flex", alignItems: "center", gap: "3px" }}>
                <input
                  className="om-mini-input"
                  style={{ width: "42px" }}
                  placeholder="A1"
                  value={inp.cell || ""}
                  onChange={(e) =>
                    updateExcelInputs(excelInputs.map((x, i) => (i === idx ? { ...x, cell: e.target.value } : x)))
                  }
                />
                <span>←</span>
                <input
                  className="om-mini-input"
                  style={{ width: "74px" }}
                  placeholder="F"
                  value={inp.expr || ""}
                  onChange={(e) =>
                    updateExcelInputs(excelInputs.map((x, i) => (i === idx ? { ...x, expr: e.target.value } : x)))
                  }
                />
                <input
                  className="om-mini-input"
                  style={{ width: "46px" }}
                  placeholder="ед."
                  value={inp.unit || ""}
                  onChange={(e) =>
                    updateExcelInputs(excelInputs.map((x, i) => (i === idx ? { ...x, unit: e.target.value } : x)))
                  }
                />
                <button
                  type="button"
                  className="om-mini-btn"
                  onClick={() => updateExcelInputs(excelInputs.filter((_, i) => i !== idx))}
                >
                  ×
                </button>
              </span>
            ))}
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => updateExcelInputs([...excelInputs, { cell: "A1", expr: "", unit: "" }])}
            >
              + Вход
            </button>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
            <strong style={{ color: "#334155" }}>Выходы в лист:</strong>
            {excelOutputs.map((out, idx) => (
              <span key={idx} style={{ display: "inline-flex", alignItems: "center", gap: "3px" }}>
                <input
                  className="om-mini-input"
                  style={{ width: "74px" }}
                  placeholder="res_xl"
                  value={out.name || ""}
                  onChange={(e) =>
                    updateExcelOutputs(excelOutputs.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)))
                  }
                />
                <span>←</span>
                <input
                  className="om-mini-input"
                  style={{ width: "54px" }}
                  placeholder="B4"
                  value={out.cell_range || ""}
                  onChange={(e) =>
                    updateExcelOutputs(excelOutputs.map((x, i) => (i === idx ? { ...x, cell_range: e.target.value } : x)))
                  }
                />
                <input
                  className="om-mini-input"
                  style={{ width: "46px" }}
                  placeholder="ед."
                  value={out.unit || ""}
                  onChange={(e) =>
                    updateExcelOutputs(excelOutputs.map((x, i) => (i === idx ? { ...x, unit: e.target.value } : x)))
                  }
                />
                <button
                  type="button"
                  className="om-mini-btn"
                  onClick={() => updateExcelOutputs(excelOutputs.filter((_, i) => i !== idx))}
                >
                  ×
                </button>
              </span>
            ))}
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => updateExcelOutputs([...excelOutputs, { name: "xl_out", cell_range: "B4", unit: "" }])}
            >
              + Выход
            </button>
          </div>
        </div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
      {importNote && <div className="om-table-note">{importNote}</div>}
      {importErr && <div className="om-error-banner">{importErr}</div>}
    </div>
  );
};

export const PlotRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const [hoverInfo, setHoverInfo] = useState<{
    pctX?: number;
    lines: string[];
  } | null>(null);
  const drag3dRef = useRef<{ startX: number; startY: number; az: number; el: number } | null>(null);

  const { lang } = useI18n();
  const formatPlotUnit = (unit: string) => localizeDisplayUnit(unit, lang === "ru");
  const ptype = region.plot_type || "xy";

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const relX = (e.clientX - rect.left) / rect.width;
    const relY = (e.clientY - rect.top) / rect.height;

    if (ptype === "surface3d") {
      const grid = region.result?.plot_grid;
      const face = e.target;
      const matrix = face instanceof SVGPolygonElement ? face.getScreenCTM() : null;
      if (drag3dRef.current || !grid?.x || !grid.y || !grid.z || !matrix ||
          !(face instanceof SVGPolygonElement) || !face.hasAttribute("data-grid-x")) {
        setHoverInfo(null);
        return;
      }
      // Берем ближайший узел видимой грани с учетом поворота и масштаба листа.
      const cursor = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse());
      let nearest = 0;
      let distance = Infinity;
      for (let i = 0; i < face.points.length; i++) {
        const pt = face.points.getItem(i);
        const d = Math.hypot(pt.x - cursor.x, pt.y - cursor.y);
        if (d < distance) {
          nearest = i;
          distance = d;
        }
      }
      const ix = Number(face.dataset.gridX) + (nearest === 1 || nearest === 2 ? 1 : 0);
      const iy = Number(face.dataset.gridY) + (nearest >= 2 ? 1 : 0);
      const x = grid.x[ix], y = grid.y[iy], z = grid.z[iy]?.[ix];
      if (x == null || y == null || z == null) {
        setHoverInfo(null);
        return;
      }
      const reading = (label: string, value: number, unit?: string) =>
        label + " = " + Number(value.toPrecision(4)) + (unit ? " " + formatPlotUnit(unit) : "");
      setHoverInfo({ lines: [
        reading(region.plot_var || "x", x, grid.x_unit),
        reading(region.plot_var_y || "y", y, grid.y_unit),
        reading(region.z_label || "z", z, grid.z_unit),
      ] });
      return;
    }

    if (ptype === "contour" && region.result?.plot_grid && region.result.plot_grid.z && region.result.plot_grid.x && region.result.plot_grid.y) {
      const g = region.result.plot_grid;
      const gx = g.x!;
      const gy = g.y!;
      const leftRatio = 62 / 560;
      const rightRatio = 1 - 86 / 560;
      const topRatio = (region.plot_title ? 34 : 18) / 330;
      const botRatio = 1 - 46 / 330;
      if (relX < leftRatio || relX > rightRatio || relY < topRatio || relY > botRatio) {
        setHoverInfo(null);
        return;
      }
      const nx = (relX - leftRatio) / (rightRatio - leftRatio);
      const ny = 1 - (relY - topRatio) / (botRatio - topRatio);
      const ix = Math.max(0, Math.min(gx.length - 1, Math.round(nx * (gx.length - 1))));
      const iy = Math.max(0, Math.min(gy.length - 1, Math.round(ny * (gy.length - 1))));
      const zv = g.z?.[iy]?.[ix];
      setHoverInfo({
        lines: [
          `${region.plot_var || "x"} = ${gx[ix].toPrecision(4)}${g.x_unit ? " " + formatPlotUnit(g.x_unit) : ""}`,
          `${region.plot_var_y || "y"} = ${gy[iy].toPrecision(4)}${g.y_unit ? " " + formatPlotUnit(g.y_unit) : ""}`,
          `${region.z_label || "z"} = ${zv != null ? zv.toPrecision(4) : "N/A"}${g.z_unit ? " " + formatPlotUnit(g.z_unit) : ""}`,
        ],
      });
      return;
    }

    if (ptype === "quiver" && region.result?.plot_grid && region.result.plot_grid.u && region.result.plot_grid.v && region.result.plot_grid.x && region.result.plot_grid.y) {
      const g = region.result.plot_grid;
      const gx = g.x!;
      const gy = g.y!;
      const leftRatio = 64 / 560;
      const rightRatio = 1 - 92 / 560;
      const topRatio = (region.plot_title ? 36 : 22) / 340;
      const botRatio = 1 - 46 / 340;
      if (relX < leftRatio || relX > rightRatio || relY < topRatio || relY > botRatio) {
        setHoverInfo(null);
        return;
      }
      const nx = (relX - leftRatio) / (rightRatio - leftRatio);
      const ny = 1 - (relY - topRatio) / (botRatio - topRatio);
      const ix = Math.max(0, Math.min(gx.length - 1, Math.round(nx * (gx.length - 1))));
      const iy = Math.max(0, Math.min(gy.length - 1, Math.round(ny * (gy.length - 1))));
      const uv = g.u?.[iy]?.[ix];
      const vv = g.v?.[iy]?.[ix];
      const mv = g.mag?.[iy]?.[ix];
      const vu = g.v_unit ? " " + formatPlotUnit(g.v_unit) : "";
      setHoverInfo({
        lines: [
          `${region.plot_var || "x"} = ${gx[ix].toPrecision(4)}${g.x_unit ? " " + formatPlotUnit(g.x_unit) : ""}, ${region.plot_var_y || "y"} = ${gy[iy].toPrecision(4)}${g.y_unit ? " " + formatPlotUnit(g.y_unit) : ""}`,
          `u = ${uv != null ? uv.toPrecision(4) : "—"}${vu}, v = ${vv != null ? vv.toPrecision(4) : "—"}${vu}`,
          `|V| = ${mv != null ? mv.toPrecision(4) : "—"}${vu}`,
        ],
      });
      return;
    }

    if (ptype === "histogram" && region.result?.plot_grid?.edges && region.result.plot_grid.counts) {
      const g = region.result.plot_grid;
      const edges = g.edges!;
      const counts = g.counts!;
      const leftRatio = 62 / 560;
      const rightRatio = 1 - 22 / 560;
      if (relX < leftRatio || relX > rightRatio || counts.length === 0) {
        setHoverInfo(null);
        return;
      }
      const norm = Math.max(0, Math.min(0.9999, (relX - leftRatio) / (rightRatio - leftRatio)));
      const bIdx = Math.min(counts.length - 1, Math.floor(norm * counts.length));
      const e0 = edges[bIdx];
      const e1 = edges[bIdx + 1];
      setHoverInfo({
        pctX: relX * 100,
        lines: [
          `[${e0.toPrecision(4)} .. ${e1.toPrecision(4)}]${g.x_unit ? " " + formatPlotUnit(g.x_unit) : ""}`,
          `count = ${counts[bIdx]} (N = ${g.n ?? ""})`,
          `mean = ${(g.mean ?? 0).toPrecision(4)}, std = ${(g.std ?? 0).toPrecision(4)}`,
        ],
      });
      return;
    }

    if (ptype === "polar" && region.result?.plot_grid?.curves?.length) {
      const g = region.result.plot_grid;
      const cv = g.curves![0];
      if (!cv.theta_rad.length) return;
      const dx = relX - 0.5;
      const dy = -(relY - 0.54);
      let ang = Math.atan2(dy, dx);
      if (ang < 0) ang += Math.PI * 2;
      let bestI = 0;
      let bestD = Infinity;
      cv.theta_rad.forEach((th, i) => {
        const thNorm = ((th % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
        const d = Math.abs(thNorm - ang);
        if (d < bestD) {
          bestD = d;
          bestI = i;
        }
      });
      const deg = ((cv.theta_rad[bestI] * 180) / Math.PI).toFixed(1);
      setHoverInfo({
        lines: [
          `θ = ${deg}° (${cv.theta_rad[bestI].toPrecision(4)} rad)`,
          `${cv.label} = ${(cv.r[bestI] ?? 0).toPrecision(4)}${g.r_unit ? " " + formatPlotUnit(g.r_unit) : ""}`,
        ],
      });
      return;
    }

    if (ptype === "xy") {
      const series = region.result?.plot_series;
      if (!series || series.length === 0 || !series[0].x.length) return;
      const frame = e.currentTarget.querySelector<SVGRectElement>("rect[data-x-min]");
      const box = frame?.getBoundingClientRect();
      if (!frame || !box || !box.width || e.clientX < box.left || e.clientX > box.right ||
          e.clientY < box.top || e.clientY > box.bottom) {
        setHoverInfo(null);
        return;
      }
      const norm = (e.clientX - box.left) / box.width;
      const min = Number(frame.dataset.xMin);
      const target = min + norm * (Number(frame.dataset.xMax) - min);
      const xs = series[0].x;
      let idx = 0;
      let distance = Infinity;
      xs.forEach((x, i) => {
        const d = Math.abs((region.log_x ? Math.log10(x) : x) - target);
        if (d < distance) {
          distance = d;
          idx = i;
        }
      });
      const xUnitEff = formatPlotUnit(region.x_unit || series[0].x_unit || "");
      const out: string[] = [
        `${region.plot_var || "x"} = ${xs[idx].toPrecision(4)}${xUnitEff ? " " + xUnitEff : ""}`,
      ];
      for (const s of series) {
        const yv = s.y[Math.min(idx, s.y.length - 1)] ?? 0;
        const uRaw = (s.axis === "y2" ? region.y2_unit : region.y_unit) || s.y_unit || "";
        const u = formatPlotUnit(uRaw);
        const tag = s.axis === "y2" ? " [Y2]" : "";
        out.push(`${s.label}${tag} = ${yv.toPrecision(4)}${u ? " " + u : ""}`);
      }
      setHoverInfo({ pctX: relX * 100, lines: out });
    }
  };

  const handle3dMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (ptype !== "surface3d" || e.button !== 0) return;
    // Выделение области открывает свойства графика, перетаскивание вращает поверхность.
    e.preventDefault();
    setHoverInfo(null);
    drag3dRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      az: region.azimuth ?? 40,
      el: region.elevation ?? 28,
    };
    const onMove = (ev: MouseEvent) => {
      const d = drag3dRef.current;
      if (!d) return;
      const nextAz = Math.round(((d.az + (ev.clientX - d.startX) * 0.6) % 360 + 360) % 360);
      const nextEl = Math.max(5, Math.min(82, Math.round(d.el + (ev.clientY - d.startY) * 0.4)));
      onChange({ ...region, azimuth: nextAz, elevation: nextEl });
    };
    const onUp = () => {
      drag3dRef.current = null;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const handleExportSvg = (e: React.MouseEvent) => {
    e.stopPropagation();
    const svg = region.result?.plot_svg;
    if (!svg) return;
    const base = (region.plot_title || "OpenMath Plot")
      .replace(/[\\/:*?"<>|_]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 28);
    const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${base || "Plot"}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportPng = (e: React.MouseEvent) => {
    e.stopPropagation();
    const rawSvg = region.result?.plot_svg;
    if (!rawSvg) return;
    const base = (region.plot_title || "OpenMath Plot")
      .replace(/[\\/:*?"<>|_]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 28);
    const vbMatch = rawSvg.match(/viewBox=["']\s*[\d.-]+\s+[\d.-]+\s+([\d.]+)\s+([\d.]+)\s*["']/i);
    const w = vbMatch ? Math.max(200, Math.round(Number(vbMatch[1]))) : 560;
    const h = vbMatch ? Math.max(150, Math.round(Number(vbMatch[2]))) : 320;
    let svgXml = rawSvg.trim();
    if (!/xmlns=/.test(svgXml)) {
      svgXml = svgXml.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"');
    }
    const img = new Image();
    img.onload = () => {
      const scale = 2;
      const canvas = document.createElement("canvas");
      canvas.width = w * scale;
      canvas.height = h * scale;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const triggerDownload = (href: string, revoke: boolean) => {
        const a = document.createElement("a");
        a.href = href;
        a.download = `${base || "Plot"}.png`;
        a.click();
        if (revoke) URL.revokeObjectURL(href);
      };
      if (canvas.toBlob) {
        canvas.toBlob((blob) => {
          if (blob) {
            triggerDownload(URL.createObjectURL(blob), true);
          } else {
            triggerDownload(canvas.toDataURL("image/png"), false);
          }
        }, "image/png");
      } else {
        triggerDownload(canvas.toDataURL("image/png"), false);
      }
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgXml)}`;
  };

  const hasCsvData = Boolean(
    (region.result?.plot_series && region.result.plot_series.length > 0) ||
      region.result?.plot_grid?.curves?.length ||
      region.result?.plot_grid?.counts?.length ||
      region.result?.plot_grid?.items?.length ||
      (region.result?.plot_grid?.x?.length &&
        region.result?.plot_grid?.y?.length &&
        region.result?.plot_grid?.z?.length)
  );

  const handleExportCsv = (e: React.MouseEvent) => {
    e.stopPropagation();
    const esc = (v: string | number | null | undefined) => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const rows: string[] = [];
    const series = region.result?.plot_series;
    const grid = region.result?.plot_grid;

    if (series && series.length > 0) {
      const xHead = `${region.x_label || region.plot_var || "x"}${region.x_unit ? ` (${region.x_unit})` : ""}`;
      const sharedX =
        series.length > 1 &&
        series.every(
          (s) =>
            s.x.length === series[0].x.length &&
            (s.x.length === 0 || (s.x[0] === series[0].x[0] && s.x[s.x.length - 1] === series[0].x[series[0].x.length - 1]))
        );
      if (series.length === 1 || sharedX) {
        const header = [
          xHead,
          ...series.map((s) => {
            const u = s.axis === "y2" ? region.y2_unit : region.y_unit;
            return `${s.label || "y"}${u ? ` (${u})` : ""}`;
          }),
        ];
        rows.push(header.map(esc).join(","));
        const n = series[0].x.length;
        for (let i = 0; i < n; i++) {
          const cols: Array<string | number> = [series[0].x[i]];
          for (const s of series) cols.push(s.y[i] ?? "");
          rows.push(cols.map(esc).join(","));
        }
      } else {
        const header: string[] = [];
        series.forEach((s, idx) => {
          header.push(`${xHead} [${idx + 1}]`);
          header.push(s.label || `y_${idx + 1}`);
        });
        rows.push(header.map(esc).join(","));
        const maxLen = Math.max(...series.map((s) => Math.max(s.x.length, s.y.length)));
        for (let i = 0; i < maxLen; i++) {
          const cols: Array<string | number> = [];
          for (const s of series) {
            cols.push(i < s.x.length ? s.x[i] : "");
            cols.push(i < s.y.length ? s.y[i] : "");
          }
          rows.push(cols.map(esc).join(","));
        }
      }
    } else if (grid?.curves && grid.curves.length > 0) {
      rows.push(["theta_rad", ...grid.curves.map((c) => c.label || "r")].map(esc).join(","));
      const n = grid.curves[0].theta_rad.length;
      for (let i = 0; i < n; i++) {
        rows.push([grid.curves[0].theta_rad[i], ...grid.curves.map((c) => c.r[i] ?? "")].map(esc).join(","));
      }
    } else if (grid?.edges && grid.counts) {
      rows.push(["bin_start", "bin_end", "count"].map(esc).join(","));
      for (let i = 0; i < grid.counts.length; i++) {
        rows.push([grid.edges[i] ?? "", grid.edges[i + 1] ?? "", grid.counts[i]].map(esc).join(","));
      }
    } else if (grid?.items && grid.items.length > 0) {
      rows.push(["parameter", "low", "high", "swing", "impact_pct"].map(esc).join(","));
      for (const it of grid.items) {
        rows.push([it.name, it.low, it.high, it.swing, it.impact_pct].map(esc).join(","));
      }
    } else if (grid?.x && grid.y && grid.z) {
      rows.push(["x", "y", "z"].map(esc).join(","));
      for (let iy = 0; iy < grid.y.length; iy++) {
        for (let ix = 0; ix < grid.x.length; ix++) {
          const zv = grid.z[iy]?.[ix];
          if (zv !== null && zv !== undefined) {
            rows.push([grid.x[ix], grid.y[iy], zv].map(esc).join(","));
          }
        }
      }
    }
    if (rows.length === 0) return;

    const base = (region.plot_title || "OpenMath Plot")
      .replace(/[\\/:*?"<>|_]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 26);
    const blob = new Blob(["\uFEFF" + rows.join("\r\n")], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${base || "Plot"} Data.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="om-plot-card">
      {region.result?.plot_svg && (
        <div className="om-plot-toolbar" onMouseDown={(e) => e.stopPropagation()}>
          {ptype !== "surface3d" && (
            <span className="om-plot-type-tag">
              {ptype === "xy" || !ptype
                ? [region.log_x && "Log X", region.log_y && "Log Y"].filter(Boolean).join(" / ")
                : plotNames[ptype]}
            </span>
          )}
          <div role="group" aria-label="Экспорт графика">
            <Download size={13} aria-hidden="true" />
            <button
              type="button"
              className="om-mini-btn"
              aria-label="Экспорт графика в SVG"
              title="Скачать чистый векторный график (.svg)"
              onClick={handleExportSvg}
            >
              SVG
            </button>
            <button
              type="button"
              className="om-mini-btn"
              aria-label="Экспорт графика в PNG 2x"
              title="Скачать растровый график 2x HiDPI (.png) для Word / презентаций"
              onClick={handleExportPng}
            >
              PNG
            </button>
            {hasCsvData && (
              <button
                type="button"
                className="om-mini-btn"
                aria-label="Экспорт точек графика в CSV"
                title="Скачать числовые точки (x, y) графика в CSV (UTF-8 BOM для Excel)"
                onClick={handleExportCsv}
              >
                CSV
              </button>
            )}
          </div>
        </div>
      )}
      {region.result?.plot_svg ? (
        <div
          className={`om-plot-interactive ${ptype === "surface3d" ? "om-plot-3d-drag" : ""}`}
          title={ptype === "surface3d" ? "Потяните мышью для вращения 3D-поверхности" : undefined}
          onMouseDown={ptype === "surface3d" ? handle3dMouseDown : undefined}
          onMouseMove={handleMouseMove}
          onMouseLeave={() => setHoverInfo(null)}
        >
          <div
            className="om-plot-svg"
            dangerouslySetInnerHTML={{
              __html: region.result.plot_svg
                .replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "")
                .replace(/<foreignObject[\s\S]*?>[\s\S]*?<\/foreignObject>/gi, "")
                .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "")
                .replace(/javascript\s*:/gi, ""),
            }}
          />
          {hoverInfo && (
            <>
              {hoverInfo.pctX !== undefined && (
                <div className="om-plot-crosshair" style={{ left: `${hoverInfo.pctX}%` }} />
              )}
              <div className="om-plot-tooltip">
                {hoverInfo.lines.map((ln, idx) => (
                  <span key={idx}>{ln}</span>
                ))}
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="om-plot-empty">График будет построен после пересчёта...</div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
      {selected && (
        <div className="om-region-inspector om-inspector-wrap" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Тип:
            <select
              value={ptype}
              onChange={(e) => {
                const nextType = e.target.value as
                  | "xy"
                  | "polar"
                  | "histogram"
                  | "boxplot"
                  | "truss2d"
                  | "truss3d"
                  | "mesh2d"
                  | "tornado"
                  | "contour"
                  | "surface3d"
                  | "quiver";
                const updates: Partial<Region> = { plot_type: nextType as Region["plot_type"] };
                if (nextType === "mesh2d") {
                  updates.plot_title = region.plot_title || "2D МКЭ сетка (напряжения фон Мизеса)";
                } else if (nextType === "truss3d") {
                  updates.plot_exprs = [];
                  updates.plot_title = region.plot_title || "3D ферма (изометрия)";
                } else if (nextType === "truss2d") {
                  updates.plot_exprs = [];
                  updates.plot_title = region.plot_title || "2D МКЭ-ферма";
                } else if (nextType === "tornado") {
                  updates.plot_exprs = [];
                  updates.plot_title = region.plot_title || "Торнадо-диаграмма чувствительности";
                } else if (nextType === "polar") {
                  updates.plot_exprs = ["1 + 0.5 * cos(3 * theta)"];
                  updates.plot_var = "theta";
                  updates.x_min = "0";
                  updates.x_max = "2*pi";
                  updates.y_label = "r";
                  updates.samples = 180;
                } else if (nextType === "histogram") {
                  updates.plot_exprs = ["sin(x) + 0.35 * cos(3 * x)"];
                  updates.x_min = "0";
                  updates.x_max = "20";
                  updates.x_label = "x";
                  updates.y_label = "Частота";
                  updates.samples = 0;
                } else if (nextType === "boxplot") {
                  updates.plot_exprs = ["sin(x)", "0.6 * cos(2 * x) + 0.4"];
                  updates.plot_title = region.plot_title || "Ящик с усами (Boxplot)";
                  updates.x_min = "0";
                  updates.x_max = "12";
                  updates.y_label = "Значение";
                  updates.samples = 80;
                } else if (nextType === "quiver") {
                  if (region.plot_exprs.length < 2) {
                    updates.plot_exprs = ["-y", "x"];
                  }
                  updates.x_min = region.x_min === "0" ? "-3" : region.x_min;
                  updates.x_max = region.x_max === "6.28" ? "3" : region.x_max;
                  updates.y_min = region.y_min ?? "-3";
                  updates.y_max = region.y_max ?? "3";
                  updates.z_label = region.z_label && region.z_label !== "z" ? region.z_label : "|V|";
                  updates.samples = 13;
                } else if (nextType !== "xy" && (!region.plot_exprs[0] || !region.plot_exprs[0].includes("y"))) {
                  updates.plot_exprs = ["sin(x) * cos(y)"];
                  updates.x_min = "-3";
                  updates.x_max = "3";
                  updates.y_min = "-3";
                  updates.y_max = "3";
                  updates.samples = 22;
                }
                onChange({ ...region, ...updates });
              }}
            >
              <option value="xy">2D XY</option>
              <option value="polar">Полярный r(θ)</option>
              <option value="histogram">Гистограмма</option>
              <option value="boxplot">Ящик с усами (Boxplot)</option>
              <option value="truss2d">МКЭ Ферма 2D</option>
              <option value="truss3d">3D ферма (изометрия)</option>
              <option value="mesh2d">2D МКЭ сетка (напряжения Мизеса)</option>
              <option value="tornado">Торнадо чувствительности</option>
              <option value="quiver">Векторное поле (Quiver)</option>
              <option value="contour">Контур (Contour)</option>
              <option value="surface3d">3D Поверхность</option>
            </select>
          </label>
          <label>
            Заголовок:
            <input
              className="om-mini-input om-w-140"
              value={region.plot_title}
              onChange={(e) => onChange({ ...region, plot_title: e.target.value })}
            />
          </label>
          {ptype === "quiver" ? (
            <>
              <label>
                u(x, y):
                <input
                  className="om-mini-input om-w-100"
                  value={region.plot_exprs[0] ?? "-y"}
                  onChange={(e) =>
                    onChange({
                      ...region,
                      plot_exprs: [e.target.value, region.plot_exprs[1] ?? "x"],
                    })
                  }
                />
              </label>
              <label>
                v(x, y):
                <input
                  className="om-mini-input om-w-100"
                  value={region.plot_exprs[1] ?? "x"}
                  onChange={(e) =>
                    onChange({
                      ...region,
                      plot_exprs: [region.plot_exprs[0] ?? "-y", e.target.value],
                    })
                  }
                />
              </label>
              <label>
                Сетка:
                <input
                  type="number"
                  min={5}
                  max={24}
                  className="om-mini-input om-w-45"
                  value={region.samples > 24 ? 13 : region.samples}
                  onChange={(e) =>
                    onChange({
                      ...region,
                      samples: Math.max(5, Math.min(24, Number(e.target.value) || 13)),
                    })
                  }
                />
              </label>
              <label>
                Ед. |V|:
                <input
                  className="om-mini-input om-w-45"
                  value={region.z_unit || ""}
                  onChange={(e) => onChange({ ...region, z_unit: e.target.value })}
                />
              </label>
            </>
          ) : (
            <label>
              {ptype === "xy"
                ? "Функции Y1 (;):"
                : ptype === "polar"
                  ? "r(θ) (;):"
                  : ptype === "histogram"
                    ? "Данные / f(x):"
                    : ptype === "boxplot"
                      ? "Группы данных (;):"
                      : ptype === "truss2d"
                      ? "МКЭ (res; nodes; elements):"
                      : ptype === "tornado"
                        ? "Матрица sensitivity_tornado:"
                        : "z(x, y):"}
              <input
                className="om-mini-input om-w-140"
                value={region.plot_exprs.join("; ")}
                onChange={(e) =>
                  onChange({
                    ...region,
                    plot_exprs: e.target.value
                      .split(";")
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
              />
            </label>
          )}
          {ptype === "histogram" && (
            <label>
              Бины (0=авто):
              <input
                type="number"
                min={0}
                max={45}
                className="om-mini-input om-w-45"
                value={region.samples > 45 ? 0 : region.samples}
                onChange={(e) =>
                  onChange({
                    ...region,
                    samples: Math.max(0, Math.min(45, Number(e.target.value) || 0)),
                  })
                }
              />
            </label>
          )}
          {ptype === "xy" && (
            <>
              <label>
                Правая ось Y2 (;):
                <input
                  className="om-mini-input om-w-140"
                  placeholder="w(x)"
                  value={(region.plot_secondary_exprs || []).join("; ")}
                  onChange={(e) =>
                    onChange({
                      ...region,
                      plot_secondary_exprs: e.target.value
                        .split(";")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    })
                  }
                />
              </label>
              <label>
                Допуски (;):
                <input
                  className="om-mini-input om-w-100"
                  placeholder="sigma_adm"
                  value={(region.plot_markers || []).join("; ")}
                  onChange={(e) =>
                    onChange({
                      ...region,
                      plot_markers: e.target.value
                        .split(";")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    })
                  }
                />
              </label>
              <label>
                Подписи кривых (;):
                <input
                  className="om-mini-input om-w-120"
                  placeholder="M(x); Q(x)"
                  value={(region.plot_series_styles || []).map((st) => st.label || "").join("; ")}
                  onChange={(e) => {
                    const labels = e.target.value.split(";").map((s) => s.trim());
                    const prev = region.plot_series_styles || [];
                    const total = Math.max(labels.length, prev.length);
                    const next = Array.from({ length: total }, (_, idx) => ({
                      ...(prev[idx] || {}),
                      label: labels[idx] || "",
                    }));
                    onChange({ ...region, plot_series_styles: next });
                  }}
                />
              </label>
              <label>
                Стиль кривой 1:
                <select
                  className="om-mini-input"
                  value={region.plot_series_styles?.[0]?.dash || "solid"}
                  onChange={(e) => {
                    const prev = [...(region.plot_series_styles || [])];
                    prev[0] = { ...(prev[0] || {}), dash: e.target.value };
                    onChange({ ...region, plot_series_styles: prev });
                  }}
                >
                  <option value="solid">Сплошная</option>
                  <option value="dashed">Штрих</option>
                  <option value="dotted">Точки</option>
                  <option value="dashdot">Штрих-пунктир</option>
                </select>
              </label>
              <label>
                Маркер:
                <select
                  className="om-mini-input"
                  value={region.plot_series_styles?.[0]?.marker || "none"}
                  onChange={(e) => {
                    const prev = [...(region.plot_series_styles || [])];
                    prev[0] = { ...(prev[0] || {}), marker: e.target.value };
                    onChange({ ...region, plot_series_styles: prev });
                  }}
                >
                  <option value="none">Нет</option>
                  <option value="circle">Круг</option>
                  <option value="square">Квадрат</option>
                  <option value="triangle">Треугольник</option>
                </select>
              </label>
            </>
          )}
          <label>
            X от:
            <input
              className="om-mini-input om-w-55"
              value={region.x_min}
              onChange={(e) => onChange({ ...region, x_min: e.target.value })}
            />
          </label>
          <label>
            до:
            <input
              className="om-mini-input om-w-55"
              value={region.x_max}
              onChange={(e) => onChange({ ...region, x_max: e.target.value })}
            />
          </label>
          {ptype !== "xy" && ptype !== "polar" && ptype !== "histogram" && ptype !== "boxplot" && ptype !== "truss2d" && ptype !== "tornado" && (
            <>
              <label>
                Y от:
                <input
                  className="om-mini-input om-w-55"
                  value={region.y_min ?? "-3"}
                  onChange={(e) => onChange({ ...region, y_min: e.target.value })}
                />
              </label>
              <label>
                до:
                <input
                  className="om-mini-input om-w-55"
                  value={region.y_max ?? "3"}
                  onChange={(e) => onChange({ ...region, y_max: e.target.value })}
                />
              </label>
            </>
          )}
          <label>
            Ед. X:
            <input
              className="om-mini-input om-w-45"
              value={region.x_unit}
              onChange={(e) => onChange({ ...region, x_unit: e.target.value })}
            />
          </label>
          <label>
            Ед. Y:
            <input
              className="om-mini-input om-w-45"
              value={region.y_unit}
              onChange={(e) => onChange({ ...region, y_unit: e.target.value })}
            />
          </label>
          {(ptype === "surface3d" || ptype === "contour") && (
            <label>
              Ед. Z:
              <input
                className="om-mini-input om-w-45"
                placeholder="mm, MPa"
                value={region.z_unit || ""}
                onChange={(e) => onChange({ ...region, z_unit: e.target.value })}
              />
            </label>
          )}
          {ptype === "xy" && (
            <>
              <label>
                Ед. Y2:
                <input
                  className="om-mini-input om-w-45"
                  value={region.y2_unit || ""}
                  onChange={(e) => onChange({ ...region, y2_unit: e.target.value })}
                />
              </label>
              <label className="om-check-label">
                <input
                  type="checkbox"
                  checked={Boolean(region.log_x)}
                  onChange={(e) => onChange({ ...region, log_x: e.target.checked })}
                />
                Log X
              </label>
              <label className="om-check-label">
                <input
                  type="checkbox"
                  checked={Boolean(region.log_y)}
                  onChange={(e) => onChange({ ...region, log_y: e.target.checked })}
                />
                Log Y
              </label>
              <label>
                <input type="checkbox" checked={Boolean(region.annotate_extrema)}
                  onChange={(e) => onChange({ ...region, annotate_extrema: e.target.checked })} />
                {lang === "ru" ? "Экстремумы" : "Extrema"}
              </label>
            </>
          )}
          {ptype === "surface3d" && (
            <>
              <label>
                <input type="checkbox" checked={Boolean(region.project_contours)}
                  onChange={(e) => onChange({ ...region, project_contours: e.target.checked })} />
                {lang === "ru" ? "Проекция изолиний" : "Contour projection"}
              </label>
              <label>
                Азимут ({region.azimuth ?? 40}°):
                <input
                  type="range"
                  min={0}
                  max={360}
                  value={region.azimuth ?? 40}
                  onChange={(e) => onChange({ ...region, azimuth: Number(e.target.value) })}
                />
              </label>
              <label>
                Наклон ({region.elevation ?? 28}°):
                <input
                  type="range"
                  min={5}
                  max={82}
                  value={region.elevation ?? 28}
                  onChange={(e) => onChange({ ...region, elevation: Number(e.target.value) })}
                />
              </label>
            </>
          )}
        </div>
      )}
    </div>
  );
};

interface AreaCardProps extends CardProps {
  childCount: number;
  onToggleAreaLock?: (areaId: string, password: string, lock: boolean) => Promise<void>;
}

export const AreaRegionCard: React.FC<AreaCardProps> = ({
  region,
  selected,
  childCount,
  onChange,
  onToggleAreaLock,
}) => {
  const collapsed = Boolean(region.area_collapsed);
  const hideOnExport = Boolean(region.area_hide_on_export);
  const locked = Boolean(region.area_locked);
  const protectedCount = Number(region.area_protected_count ?? 0);
  const heightMm = region.area_height_mm ?? 70;
  const [showPwdForm, setShowPwdForm] = useState(false);
  const [pwdValue, setPwdValue] = useState("");
  const [pwdError, setPwdError] = useState("");
  const [pwdBusy, setPwdBusy] = useState(false);

  const handleLockSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onToggleAreaLock || !pwdValue.trim()) return;
    setPwdBusy(true);
    setPwdError("");
    try {
      await onToggleAreaLock(region.id, pwdValue, !locked);
      setPwdValue("");
      setShowPwdForm(false);
    } catch (err) {
      setPwdError(err instanceof Error ? err.message : "Неверный пароль");
    } finally {
      setPwdBusy(false);
    }
  };

  return (
    <div
      className={`om-area-card ${collapsed ? "om-area-collapsed" : "om-area-expanded"}${locked ? " om-area-locked" : ""}`}
      data-area-hide-export={hideOnExport ? "true" : "false"}
      data-area-locked={locked ? "true" : "false"}
    >
      <div className="om-area-bar">
        <button
          type="button"
          className="om-area-toggle"
          aria-expanded={!collapsed}
          disabled={locked}
          aria-label={locked ? "Область защищена паролем" : collapsed ? "Развернуть область" : "Свернуть область"}
          title={
            locked
              ? "Область защищена паролем (AES-256-GCM). Нажмите на замок, чтобы разблокировать."
              : collapsed
                ? "Развернуть область"
                : "Свернуть область (формулы продолжат вычисляться)"
          }
          onClick={(e) => {
            e.stopPropagation();
            if (!locked) {
              onChange({ ...region, area_collapsed: !collapsed });
            }
          }}
        >
          {locked ? <Lock size={12} /> : collapsed ? <Plus size={12} /> : <Minus size={12} />}
        </button>
        <input
          className="om-area-title-input"
          title={region.area_title}
          aria-label="Название области расчёта"
          value={region.area_title ?? "Сворачиваемая область"}
          disabled={locked}
          onChange={(e) => onChange({ ...region, area_title: e.target.value })}
          onMouseDown={(e) => e.stopPropagation()}
        />
        <span className="om-area-meta">
          {locked
            ? `Защищено (AES-256-GCM${protectedCount > 0 ? `, ${protectedCount} бл.` : ""})`
            : collapsed
              ? `Свёрнуто блоков: ${childCount} (активны в расчёте)`
              : `${childCount} бл.`}
        </span>
        {onToggleAreaLock && (
          <button
            type="button"
            className="om-area-lock-btn"
            data-testid="area-protect-toggle"
            title={locked ? "Разблокировать область паролем" : "Защитить область паролем (AES-256-GCM)"}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              e.stopPropagation();
              setPwdError("");
              setShowPwdForm((prev) => !prev);
            }}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "4px",
              padding: "2px 6px",
              fontSize: "11px",
              borderRadius: "4px",
              border: "1px solid var(--border-subtle, #cfd5de)",
              background: locked ? "#f3f6fa" : "#ffffff",
              color: "#1f2937",
              cursor: "pointer",
            }}
          >
            {locked ? <LockOpen size={12} aria-hidden="true" /> : <Lock size={12} aria-hidden="true" />}
            <span>{locked ? "Разблокировать" : "Защитить"}</span>
          </button>
        )}
        <label
          className="om-area-export-check"
          title="Скрывать промежуточные формулы внутри этой области при печати и экспорте ГОСТ 2.104 PDF / OMML DOCX (расчёт и зависимости сохраняются)"
          onMouseDown={(e) => e.stopPropagation()}
        >
          <input
            type="checkbox"
            data-testid="area-hide-export-toggle"
            checked={hideOnExport}
            onChange={(e) => onChange({ ...region, area_hide_on_export: e.target.checked })}
          />
          <Printer size={14} aria-hidden="true" />
          <span>Скрыть при печати</span>
        </label>
      </div>
      {showPwdForm && onToggleAreaLock && (
        <form
          className="om-region-inspector"
          onSubmit={handleLockSubmit}
          onMouseDown={(e) => e.stopPropagation()}
          style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}
        >
          <input
            type="password"
            data-testid="area-password-input"
            className="om-mini-input"
            placeholder={locked ? "Пароль для разблокировки..." : "Задайте пароль защиты..."}
            value={pwdValue}
            onChange={(e) => setPwdValue(e.target.value)}
            autoFocus
            style={{ width: "180px" }}
          />
          <button
            type="submit"
            data-testid="area-password-submit"
            disabled={pwdBusy || !pwdValue.trim()}
            style={{
              padding: "2px 8px",
              fontSize: "11px",
              borderRadius: "4px",
              border: "1px solid #2563eb",
              background: "#2563eb",
              color: "#ffffff",
              cursor: "pointer",
            }}
          >
            {pwdBusy ? "..." : locked ? "Разблокировать" : "Зашифровать"}
          </button>
          <button
            type="button"
            onClick={() => {
              setShowPwdForm(false);
              setPwdValue("");
              setPwdError("");
            }}
            style={{
              padding: "2px 8px",
              fontSize: "11px",
              borderRadius: "4px",
              border: "1px solid #cbd5e1",
              background: "#ffffff",
              color: "#334155",
              cursor: "pointer",
            }}
          >
            Отмена
          </button>
          {pwdError && (
            <span data-testid="area-password-error" style={{ color: "#b91c1c", fontSize: "11px" }}>
              {pwdError}
            </span>
          )}
        </form>
      )}
      {selected && !collapsed && !locked && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Высота области (мм):
            <input
              type="number"
              min={25}
              max={240}
              step={5}
              className="om-mini-input om-w-65"
              value={heightMm}
              onChange={(e) =>
                onChange({ ...region, area_height_mm: Math.max(25, Math.min(240, Number(e.target.value) || 70)) })
              }
            />
          </label>
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={hideOnExport}
              onChange={(e) => onChange({ ...region, area_hide_on_export: e.target.checked })}
            />
            Скрывать формулы при экспорте PDF/DOCX
          </label>
        </div>
      )}
    </div>
  );
};

interface ControlCardProps extends CardProps {
  onTriggerControl?: (regionId: string, action: "change" | "click" | "reset", value?: string | number | boolean) => void;
}

export const ControlRegionCard: React.FC<ControlCardProps> = ({
  region,
  selected,
  onChange,
  onTriggerControl,
}) => {
  const ctype = region.control_type || "slider";
  const cvar = region.control_var || "x_ctrl";
  const clabel = region.control_label || cvar;
  const cunit = region.control_unit || "";
  const cmin = region.control_min ?? 0;
  const cmax = region.control_max ?? 100;
  const cstep = region.control_step ?? 1;
  const cval = region.control_value ?? 0;
  const opts = region.control_options && region.control_options.length > 0 ? region.control_options : ["С245", "С255", "С345"];

  const emitChange = (nextVal: string | number | boolean, action: "change" | "click" | "reset" = "change") => {
    if (onTriggerControl && (action === "click" || action === "reset" || Boolean(region.control_script?.trim()))) {
      onTriggerControl(region.id, action, nextVal);
    } else {
      onChange({ ...region, control_value: nextVal });
    }
  };

  return (
    <div
      className="om-control-card"
      data-testid="control-region-card"
      data-control-type={ctype}
      onMouseDown={(e) => e.stopPropagation()}
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "6px",
        padding: "7px 10px",
        borderRadius: "6px",
        border: "1px solid #cbd5e1",
        background: "#ffffff",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        <span style={{ fontSize: "12px", fontWeight: 600, color: "#1e293b", minWidth: "70px" }}>
          {clabel}
        </span>

        {ctype === "slider" && (
          <>
            <input
              type="range"
              data-testid="control-slider-input"
              min={cmin}
              max={cmax}
              step={cstep}
              value={Number(cval) || 0}
              onChange={(e) => emitChange(Number(e.target.value), "change")}
              style={{ flex: 1, minWidth: "120px", accentColor: "#2563eb" }}
            />
            <input
              type="number"
              className="om-mini-input"
              style={{ width: "68px", textAlign: "right" }}
              value={Number(cval) || 0}
              step={cstep}
              onChange={(e) => emitChange(Number(e.target.value), "change")}
            />
          </>
        )}

        {ctype === "checkbox" && (
          <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "12px", cursor: "pointer" }}>
            <input
              type="checkbox"
              data-testid="control-checkbox-input"
              checked={Boolean(cval)}
              onChange={(e) => emitChange(e.target.checked, "change")}
            />
            <span>{Boolean(cval) ? "Включено (1)" : "Выключено (0)"}</span>
          </label>
        )}

        {ctype === "combobox" && (
          <select
            data-testid="control-combobox-input"
            className="om-mini-input"
            style={{ minWidth: "120px" }}
            value={String(cval)}
            onChange={(e) => emitChange(e.target.value, "change")}
          >
            {opts.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        )}

        {ctype === "button" && (
          <button
            type="button"
            data-testid="control-button-trigger"
            className="om-mini-btn"
            style={{
              padding: "3px 10px",
              borderRadius: "4px",
              border: "1px solid #2563eb",
              background: "#2563eb",
              color: "#ffffff",
              fontWeight: 500,
              cursor: "pointer",
            }}
            onClick={() => emitChange(Number(cval) || 0, "click")}
          >
            {clabel} ({String(cval)})
          </button>
        )}

        {ctype === "textbox" && (
          <input
            type="text"
            data-testid="control-textbox-input"
            className="om-mini-input"
            style={{ flex: 1, minWidth: "120px" }}
            value={String(cval ?? "")}
            onChange={(e) => emitChange(e.target.value, "change")}
          />
        )}

        <span
          data-testid="control-binding-badge"
          style={{
            marginLeft: "auto",
            fontSize: "11px",
            fontFamily: "Cambria Math, Georgia, serif",
            color: "#334155",
            background: "#f1f5f9",
            padding: "2px 6px",
            borderRadius: "4px",
          }}
        >
          {cvar} := {region.result?.display_value ?? String(cval)}
          {cunit ? ` ${cunit}` : ""}
        </span>
      </div>

      {selected && (
        <div
          className="om-region-inspector"
          style={{ display: "flex", flexWrap: "wrap", gap: "6px", fontSize: "11px", borderTop: "1px solid #e2e8f0", paddingTop: "6px" }}
        >
          <label>
            Тип:
            <select
              className="om-mini-input"
              value={ctype}
              onChange={(e) =>
                onChange({
                  ...region,
                  control_type: e.target.value as Region["control_type"],
                })
              }
            >
              <option value="slider">Slider</option>
              <option value="checkbox">Checkbox</option>
              <option value="combobox">ComboBox</option>
              <option value="button">Button</option>
              <option value="textbox">TextBox</option>
            </select>
          </label>
          <label>
            Переменная:
            <input
              className="om-mini-input"
              style={{ width: "74px" }}
              value={cvar}
              onChange={(e) => onChange({ ...region, control_var: e.target.value })}
            />
          </label>
          <label>
            Ед.:
            <input
              className="om-mini-input"
              style={{ width: "48px" }}
              value={cunit}
              placeholder="kN"
              onChange={(e) => onChange({ ...region, control_unit: e.target.value })}
            />
          </label>
          <label>
            Подпись:
            <input
              className="om-mini-input"
              style={{ width: "96px" }}
              value={region.control_label || ""}
              onChange={(e) => onChange({ ...region, control_label: e.target.value })}
            />
          </label>
          {ctype === "slider" && (
            <>
              <label>
                Min:
                <input
                  type="number"
                  className="om-mini-input"
                  style={{ width: "52px" }}
                  value={cmin}
                  onChange={(e) => onChange({ ...region, control_min: Number(e.target.value) })}
                />
              </label>
              <label>
                Max:
                <input
                  type="number"
                  className="om-mini-input"
                  style={{ width: "52px" }}
                  value={cmax}
                  onChange={(e) => onChange({ ...region, control_max: Number(e.target.value) })}
                />
              </label>
              <label>
                Step:
                <input
                  type="number"
                  className="om-mini-input"
                  style={{ width: "48px" }}
                  value={cstep}
                  onChange={(e) => onChange({ ...region, control_step: Number(e.target.value) || 1 })}
                />
              </label>
            </>
          )}
          {ctype === "combobox" && (
            <label style={{ flex: 1 }}>
              Варианты (через запятую):
              <input
                className="om-mini-input"
                style={{ width: "160px" }}
                value={opts.join(", ")}
                onChange={(e) =>
                  onChange({
                    ...region,
                    control_options: e.target.value
                      .split(",")
                      .map((s) => s.trim())
                      .filter(Boolean),
                  })
                }
              />
            </label>
          )}
          <label style={{ width: "100%", display: "flex", alignItems: "center", gap: "6px" }}>
            <span>Скрипт (sandbox):</span>
            <input
              className="om-mini-input"
              style={{ flex: 1, fontFamily: "monospace" }}
              placeholder="например: value = clamp(value, min_val, max_val)"
              value={region.control_script || ""}
              onChange={(e) => onChange({ ...region, control_script: e.target.value })}
            />
          </label>
        </div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
    </div>
  );
};

export const SolveRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const guessesText = Object.entries(region.guesses)
    .map(([k, v]) => `${k} := ${v}`)
    .join("\n");

  const handleGuessesChange = (txt: string) => {
    const next: Record<string, string> = {};
    const targets: string[] = [];
    for (const line of txt.split("\n")) {
      const idx = line.indexOf(":=");
      if (idx > 0) {
        const k = line.slice(0, idx).trim();
        const v = line.slice(idx + 2).trim();
        if (k) {
          next[k] = v;
          targets.push(k);
        }
      }
    }
    onChange({ ...region, guesses: next, targets });
  };

  return (
    <div className="om-solve-card">
      <div className="om-block-badge">Solve Block ({region.solve_mode.toUpperCase()})</div>
      <div className="om-solve-grid">
        <div>
          <div className="om-sublabel">Начальные приближения (Guess):</div>
          <textarea
            className="om-code-area"
            rows={Math.max(2, Object.keys(region.guesses).length)}
            value={guessesText}
            onChange={(e) => handleGuessesChange(e.target.value)}
          />
        </div>
        <div>
          <div className="om-sublabel">Ограничения (Constraints):</div>
          <textarea
            className="om-code-area"
            rows={Math.max(2, region.constraints.length)}
            value={region.constraints.join("\n")}
            onChange={(e) =>
              onChange({
                ...region,
                constraints: e.target.value.split("\n").map((s) => s.trim()).filter(Boolean),
              })
            }
          />
        </div>
      </div>

      {region.solve_mode !== "find" && (
        <div className="om-solve-obj">
          <span className="om-sublabel">Целевая функция:</span>
          <input
            className="om-raw-input"
            value={region.objective}
            onChange={(e) => onChange({ ...region, objective: e.target.value })}
          />
        </div>
      )}

      {region.result?.ok && region.result.display_value && (
        <div className="om-solve-result">Решение: {region.result.display_value}</div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}

      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Режим:
            <select
              value={region.solve_mode}
              onChange={(e) =>
                onChange({ ...region, solve_mode: e.target.value as Region["solve_mode"] })
              }
            >
              <option value="find">Find (система уравнений)</option>
              <option value="minimize">Minimize</option>
              <option value="maximize">Maximize</option>
            </select>
          </label>
        </div>
      )}
    </div>
  );
};

const MATHCAD_PROG_SNIPPETS: Array<{ label: string; snippet: string; title: string }> = [
  { label: "← присвоить", snippet: "x ← 0", title: "Локальное присваивание (←)" },
  {
    label: "if / else",
    snippet: "if x > 0\n    y ← x\nelse\n    y ← 0",
    title: "Условный оператор if / else",
  },
  {
    label: "for",
    snippet: "for i ∈ 0..10\n    s ← s + i",
    title: "Цикл for по диапазону",
  },
  {
    label: "while",
    snippet: "while x < 10\n    x ← x + 1",
    title: "Цикл while с условием",
  },
  {
    label: "try / on error",
    snippet: "try\n    y ← 1 / x\non error\n    y ← 0",
    title: "Обработка исключения try / on error",
  },
  { label: "return", snippet: "return y", title: "Возврат результата из программы" },
  { label: "break", snippet: "break", title: "Досрочный выход из цикла" },
];

export const ProgramRegionCard: React.FC<CardProps> = ({ region, selected, onChange }) => {
  const textRef = useRef<HTMLTextAreaElement | null>(null);
  const codeText = region.program_code || "";
  const linesCount = Math.max(4, codeText.split("\n").length);

  const insertConstruct = (snippet: string) => {
    const el = textRef.current;
    const cur = region.program_code || "";
    if (!el) {
      const next = cur ? `${cur}\n${snippet}` : snippet;
      onChange({ ...region, program_code: next });
      return;
    }
    const start = el.selectionStart ?? cur.length;
    const end = el.selectionEnd ?? cur.length;
    const before = cur.slice(0, start);
    const after = cur.slice(end);
    const needsLeadNl = before.length > 0 && !before.endsWith("\n");
    const needsTrailNl = after.length > 0 && !after.startsWith("\n");
    const inserted = `${needsLeadNl ? "\n" : ""}${snippet}${needsTrailNl ? "\n" : ""}`;
    const nextCode = before + inserted + after;
    onChange({ ...region, program_code: nextCode });
    window.requestAnimationFrame(() => {
      if (textRef.current) {
        const pos = start + inserted.length;
        textRef.current.focus();
        textRef.current.setSelectionRange(pos, pos);
      }
    });
  };

  return (
    <div className="om-program-card">
      <div className="om-program-header">
        <span className="om-block-badge">
          {region.program_lang === "mathcad" ? "Program (Mathcad)" : "Script (Python)"}
        </span>
        <input
          className="om-mini-input"
          placeholder="Переменная результата"
          value={region.program_target}
          onChange={(e) => onChange({ ...region, program_target: e.target.value })}
        />
        <span className="om-prog-assign">:=</span>
      </div>
      {region.program_lang === "mathcad" && (
        <div
          className="om-prog-snippets"
          role="toolbar"
          aria-label="Конструкции программы Mathcad"
          onMouseDown={(e) => e.stopPropagation()}
        >
          {MATHCAD_PROG_SNIPPETS.map((item) => (
            <button
              key={item.label}
              type="button"
              className="om-mini-btn"
              title={item.title}
              onClick={() => insertConstruct(item.snippet)}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
      <div className="om-program-body">
        <div className="om-program-bar" />
        <div className="om-code-editor-wrap">
          <div className="om-code-gutter" aria-hidden="true">
            {Array.from({ length: linesCount }, (_, i) => (
              <span key={i}>{i + 1}</span>
            ))}
          </div>
          <textarea
            ref={textRef}
            className="om-code-area om-code-with-gutter"
            rows={linesCount}
            value={codeText}
            onChange={(e) => onChange({ ...region, program_code: e.target.value })}
          />
        </div>
      </div>
      {region.result?.ok && region.result.display_value && (
        <div className="om-solve-result">
          ⇒ {region.result.display_value} {region.result.unit}
        </div>
      )}
      {region.result && !region.result.ok && region.result.error && (
        <div className="om-error-banner">{region.result.error}</div>
      )}
      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Язык:
            <select
              value={region.program_lang}
              onChange={(e) =>
                onChange({ ...region, program_lang: e.target.value as Region["program_lang"] })
              }
            >
              <option value="mathcad">Mathcad (←, if/for/while)</option>
              <option value="python">Python (Prime 11-12)</option>
            </select>
          </label>
          <label>
            Ед. вывода:
            <input
              className="om-mini-input"
              placeholder="mm, MPa"
              value={region.program_result_unit}
              onChange={(e) => onChange({ ...region, program_result_unit: e.target.value })}
            />
          </label>
        </div>
      )}
    </div>
  );
};
