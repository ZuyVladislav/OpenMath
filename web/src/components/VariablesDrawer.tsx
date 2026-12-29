import { CloseIcon } from "./CloseIcon";
import React, { useMemo, useState } from "react";
import { Check, FileText } from "lucide-react";
import { useI18n } from "../i18n";
import { formatDisplayNumber, type NumberFormatMode } from "../numberFormat";
import type { Region } from "../types";

export interface VariableRow {
  region: Region;
  name: string;
  role: "IN" | "OUT" | "VAR" | "TBL" | "PRG" | "SLV";
  displayValue: string;
  unit: string;
  page: number;
  hasError: boolean;
}

interface VariablesDrawerProps {
  regions: Region[];
  selectedId: string | null;
  numberFormat?: NumberFormatMode;
  precision?: number;
  onSelectRegion: (region: Region) => void;
  onNotify?: (msg: string) => void;
  onClose: () => void;
}

export function extractWorksheetVariables(regions: Region[]): VariableRow[] {
  const sorted = [...regions].sort(
    (a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x
  );
  const rows: VariableRow[] = [];
  for (const r of sorted) {
    if (r.kind === "math") {
      const expr = (r.expression || "").trim();
      const assignIdx = expr.indexOf(":=");
      const lhs =
        r.alias ||
        (assignIdx > 0 ? expr.slice(0, assignIdx).trim() : expr.replace(/=\s*$/, "").trim());
      if (!lhs) continue;
      const role: VariableRow["role"] =
        r.alias_role === "input" ? "IN" : r.alias_role === "output" ? "OUT" : "VAR";
      rows.push({
        region: r,
        name: lhs,
        role,
        displayValue: r.result?.ok
          ? r.result.display_value || "—"
          : r.result?.error || "Ошибка",
        unit: r.result?.ok ? r.result.unit || r.result_unit || "" : "",
        page: r.page || 1,
        hasError: Boolean(r.result && !r.result.ok),
      });
    } else if (r.kind === "program" && r.program_target) {
      rows.push({
        region: r,
        name: r.program_target,
        role: "PRG",
        displayValue: r.result?.ok ? r.result.display_value || "—" : r.result?.error || "Ошибка",
        unit: r.result?.ok ? r.result.unit || r.program_result_unit || "" : "",
        page: r.page || 1,
        hasError: Boolean(r.result && !r.result.ok),
      });
    } else if (r.kind === "table" && r.table_name) {
      rows.push({
        region: r,
        name: r.table_name,
        role: "TBL",
        displayValue: `${r.rows.length}×${Math.max(r.headers.length, r.rows[0]?.length || 0)}`,
        unit: "",
        page: r.page || 1,
        hasError: false,
      });
    } else if (r.kind === "solve" && r.targets.length > 0) {
      rows.push({
        region: r,
        name: r.targets.join(", "),
        role: "SLV",
        displayValue: r.result?.ok ? r.result.display_value || "—" : r.result?.error || "Ошибка",
        unit: "",
        page: r.page || 1,
        hasError: Boolean(r.result && !r.result.ok),
      });
    }
  }
  return rows;
}

export const VariablesDrawer: React.FC<VariablesDrawerProps> = ({
  regions,
  selectedId,
  numberFormat = "general",
  precision = 4,
  onSelectRegion,
  onNotify,
  onClose,
}) => {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState<"all" | "IN" | "OUT" | "units" | "err">("all");
  const [mdCopied, setMdCopied] = useState(false);

  const allVars = useMemo(() => extractWorksheetVariables(regions), [regions]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allVars.filter((row) => {
      if (roleFilter === "IN" && row.role !== "IN") return false;
      if (roleFilter === "OUT" && row.role !== "OUT") return false;
      if (roleFilter === "units" && !row.unit) return false;
      if (roleFilter === "err" && !row.hasError) return false;
      if (!q) return true;
      return (
        row.name.toLowerCase().includes(q) ||
        row.displayValue.toLowerCase().includes(q) ||
        row.unit.toLowerCase().includes(q)
      );
    });
  }, [allVars, query, roleFilter]);

  const inCount = allVars.filter((v) => v.role === "IN").length;
  const outCount = allVars.filter((v) => v.role === "OUT").length;
  const unitsCount = allVars.filter((v) => Boolean(v.unit)).length;

  const handleExportCsv = () => {
    const esc = (s: string) => (/[;"\r\n,]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
    const lines: string[] = ["Имя;Роль;Значение;Единица;Стр."];
    for (const v of filtered) {
      const valStr = v.hasError
        ? v.displayValue
        : formatDisplayNumber(v.displayValue, numberFormat, precision).text;
      lines.push([v.name, v.role, valStr, v.unit, String(v.page)].map(esc).join(";"));
    }
    const blob = new Blob(["\uFEFF" + lines.join("\r\n")], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "OpenMath Variables.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopyMarkdown = () => {
    const escMd = (s: string) => s.replace(/\|/g, "\\|").replace(/\r?\n/g, " ");
    const lines: string[] = [
      "| Переменная | Роль | Значение | Ед. | Стр. |",
      "| --- | :---: | ---: | --- | :---: |",
    ];
    for (const v of filtered) {
      const valStr = v.hasError
        ? v.displayValue
        : formatDisplayNumber(v.displayValue, numberFormat, precision).text;
      lines.push(
        `| \`${escMd(v.name)}\` | ${v.role} | ${escMd(valStr)} | ${escMd(v.unit || "—")} | ${v.page} |`
      );
    }
    const mdText = lines.join("\n");
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      void navigator.clipboard.writeText(mdText).catch(() => {});
    } else {
      try {
        const ta = document.createElement("textarea");
        ta.value = mdText;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      } catch {
        // ignore clipboard restriction
      }
    }
    setMdCopied(true);
    window.setTimeout(() => setMdCopied(false), 1800);
    onNotify?.(`Скопирована Markdown-таблица переменных (${filtered.length} строк)`);
  };

  return (
    <aside className="om-vars-drawer" aria-label="Переменные листа">
      <div className="om-vars-head">
        <strong>
          {t("vars.title")} ({allVars.length})
        </strong>
        <div className="om-vars-head-acts">
          <button
            type="button"
            className="om-mini-btn"
            disabled={filtered.length === 0}
            title="Скопировать таблицу переменных в Markdown"
            onClick={handleCopyMarkdown}
          >
            {mdCopied ? (
              <>
                <Check size={12} strokeWidth={1.9} />
                <span>MD</span>
              </>
            ) : (
              <>
                <FileText size={12} strokeWidth={1.75} />
                <span>Markdown</span>
              </>
            )}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={filtered.length === 0}
            title="Скачать список переменных в CSV (UTF-8 BOM)"
            onClick={handleExportCsv}
          >
            ↓ CSV
          </button>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть панель">
            <CloseIcon />
          </button>
        </div>
      </div>
      <div className="om-vars-controls">
        <input
          type="text"
          className="om-fn-search-input"
          placeholder={t("vars.filterPlaceholder")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="om-fn-cats">
          <button
            type="button"
            className={`om-fn-cat-btn ${roleFilter === "all" ? "om-fn-cat-active" : ""}`}
            onClick={() => setRoleFilter("all")}
          >
            {t("vars.all")} ({allVars.length})
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${roleFilter === "IN" ? "om-fn-cat-active" : ""}`}
            onClick={() => setRoleFilter("IN")}
          >
            IN ({inCount})
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${roleFilter === "OUT" ? "om-fn-cat-active" : ""}`}
            onClick={() => setRoleFilter("OUT")}
          >
            OUT ({outCount})
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${roleFilter === "units" ? "om-fn-cat-active" : ""}`}
            onClick={() => setRoleFilter("units")}
          >
            {t("vars.withUnits")} ({unitsCount})
          </button>
          <button
            type="button"
            className={`om-fn-cat-btn ${roleFilter === "err" ? "om-fn-cat-active" : ""}`}
            onClick={() => setRoleFilter("err")}
          >
            {t("vars.errors")}
          </button>
        </div>
      </div>

      <div className="om-vars-table-wrap">
        {filtered.length === 0 ? (
          <div className="om-fn-empty">{t("vars.empty")}</div>
        ) : (
          <table className="om-vars-table">
            <thead>
              <tr>
                <th>{t("vars.colName")}</th>
                <th>{t("vars.colRole")}</th>
                <th>{t("vars.colValue")}</th>
                <th>{t("vars.colPage")}</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((v) => (
                <tr
                  key={`${v.region.id}_${v.name}`}
                  className={`${selectedId === v.region.id ? "om-vars-row-selected" : ""} ${
                    v.hasError ? "om-vars-row-err" : ""
                  }`}
                  onClick={() => onSelectRegion(v.region)}
                >
                  <td className="om-vars-name">
                    <code>{v.name}</code>
                  </td>
                  <td>
                    <span className={`om-vars-role om-role-${v.role.toLowerCase()}`}>{v.role}</span>
                  </td>
                  <td className="om-vars-val" title={`${v.displayValue} ${v.unit}`.trim()}>
                    {v.hasError
                      ? v.displayValue
                      : formatDisplayNumber(v.displayValue, numberFormat, precision).text}
                    {v.unit ? <span className="om-vars-unit"> {v.unit}</span> : null}
                  </td>
                  <td className="om-vars-page">{v.page}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </aside>
  );
};
