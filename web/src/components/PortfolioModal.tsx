import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useRef, useState } from "react";
import { downloadPortfolioBundle, importMcdxFile, importSmathFile } from "../api";
import { useI18n } from "../i18n";
import type { Worksheet } from "../types";

interface PortfolioSheetEntry {
  id: string;
  label: string;
  source: "current" | "file";
  enabled: boolean;
  worksheet: Worksheet;
}

interface PortfolioModalProps {
  currentWorksheet: Worksheet;
  onClose: () => void;
}

export const PortfolioModal: React.FC<PortfolioModalProps> = ({
  currentWorksheet,
  onClose,
}) => {
  const { t } = useI18n();
  const [projectTitle, setProjectTitle] = useState(
    currentWorksheet.page_settings.gost_stamp.organization
      ? `${currentWorksheet.page_settings.gost_stamp.organization} — Пакет расчётов`
      : "Реестр инженерных расчетов OpenMath"
  );
  const [projectCode, setProjectCode] = useState(
    currentWorksheet.page_settings.gost_stamp.document_code || "КБ-01"
  );
  const [includePdf, setIncludePdf] = useState(true);
  const [strict, setStrict] = useState(false);
  const [entries, setEntries] = useState<PortfolioSheetEntry[]>([
    {
      id: "current",
      label: currentWorksheet.title || "Текущий лист",
      source: "current",
      enabled: true,
      worksheet: currentWorksheet,
    },
  ]);
  const [dragActive, setDragActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const addFiles = async (files: FileList | File[]) => {
    setError(null);
    setNote(null);
    const added: PortfolioSheetEntry[] = [];
    for (const f of Array.from(files)) {
      const low = f.name.toLowerCase();
      try {
        let ws: Worksheet;
        if (low.endsWith(".mcdx")) {
          ws = await importMcdxFile(f);
        } else if (low.endsWith(".sm")) {
          ws = await importSmathFile(f);
        } else if (low.endsWith(".omath.json") || low.endsWith(".json")) {
          ws = JSON.parse(await f.text()) as Worksheet;
        } else {
          continue;
        }
        added.push({
          id: `f_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
          label: `${f.name} (${ws.title || "Лист"})`,
          source: "file",
          enabled: true,
          worksheet: ws,
        });
      } catch (err) {
        setError(`Не удалось загрузить ${f.name}: ${err instanceof Error ? err.message : String(err)}`);
      }
    }
    if (added.length > 0) {
      setEntries((prev) => [...prev, ...added]);
      setNote(`Добавлено листов: ${added.length}`);
    }
  };

  const activeEntries = entries.filter((e) => e.enabled);

  const handleBuild = async () => {
    if (activeEntries.length === 0) {
      setError("Выберите хотя бы один расчётный лист для сборки пакета.");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const fullTitle = projectCode.trim()
        ? `[${projectCode.trim()}] ${projectTitle.trim()}`
        : projectTitle.trim() || "Реестр инженерных расчетов OpenMath";
      const fname = await downloadPortfolioBundle({
        worksheets: activeEntries.map((e) => e.worksheet),
        include_pdf: includePdf,
        strict,
        project_title: fullTitle,
      });
      setNote(`✓ Пакет «${fname}» собран (${activeEntries.length} л.: index.html, summary.xlsx, manifest${includePdf ? ", PDF" : ""})`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-portfolio-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Сборка проектного пакета (ZIP)"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("portfolio.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-portfolio-fields">
          <label className="om-units-field">
            <span>{t("portfolio.projectTitle")}</span>
            <input
              type="text"
              className="om-fn-search-input"
              aria-label="Название проекта"
              value={projectTitle}
              onChange={(e) => setProjectTitle(e.target.value)}
            />
          </label>
          <label className="om-units-field om-units-field-to">
            <span>{t("portfolio.projectCode")}</span>
            <input
              type="text"
              className="om-fn-search-input"
              aria-label="Шифр проекта"
              value={projectCode}
              onChange={(e) => setProjectCode(e.target.value)}
            />
          </label>
        </div>

        <div className="om-portfolio-opts">
          <label className="om-inline-field">
            <input
              type="checkbox"
              checked={includePdf}
              onChange={(e) => setIncludePdf(e.target.checked)}
            />
            {t("portfolio.includePdf")}
          </label>
          <label className="om-inline-field">
            <input
              type="checkbox"
              checked={strict}
              onChange={(e) => setStrict(e.target.checked)}
            />
            {t("portfolio.strict")}
          </label>
        </div>

        <div
          className={`om-portfolio-drop ${dragActive ? "om-portfolio-drop-active" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            if (e.dataTransfer.files?.length) {
              void addFiles(e.dataTransfer.files);
            }
          }}
        >
          <span>{t("portfolio.dropHint")}</span>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".omath.json,.json,.mcdx,.sm"
            style={{ display: "none" }}
            onChange={(e) => {
              if (e.target.files?.length) {
                void addFiles(e.target.files);
                e.target.value = "";
              }
            }}
          />
          <button
            type="button"
            className="om-btn"
            onClick={() => fileInputRef.current?.click()}
          >
            {t("portfolio.addFiles")}
          </button>
        </div>

        <div className="om-portfolio-list">
          {entries.map((entry) => (
            <div key={entry.id} className="om-portfolio-row">
              <label className="om-portfolio-row-main">
                <input
                  type="checkbox"
                  checked={entry.enabled}
                  onChange={() =>
                    setEntries((prev) =>
                      prev.map((it) =>
                        it.id === entry.id ? { ...it, enabled: !it.enabled } : it
                      )
                    )
                  }
                />
                <span>{entry.label}</span>
                <span className="om-history-meta">
                  {entry.worksheet.regions.length} бл.
                </span>
              </label>
              {entry.source === "file" && (
                <button
                  type="button"
                  className="om-mini-btn"
                  title="Удалить из пакета"
                  onClick={() =>
                    setEntries((prev) => prev.filter((it) => it.id !== entry.id))
                  }
                >
                  <CloseIcon />
                </button>
              )}
            </div>
          ))}
        </div>

        {error && <div className="om-error-banner">{error}</div>}
        {note && <div className="om-table-note">{note}</div>}

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy || activeEntries.length === 0}
            onClick={() => void handleBuild()}
          >
            {busy ? t("portfolio.building") : `${t("portfolio.buildBtn")} (${activeEntries.length})`}
          </button>
        </div>
      </div>
    </div>
  );
};
