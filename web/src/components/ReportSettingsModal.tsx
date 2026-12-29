import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useState } from "react";
import { useI18n } from "../i18n";
import { formatDisplayNumber } from "../numberFormat";
import type { PageSettings } from "../types";

interface ReportSettingsModalProps {
  pageSettings: PageSettings;
  worksheetTitle: string;
  onApply: (next: PageSettings) => void;
  onClose: () => void;
}

const TOKENS = ["{title}", "{page}", "{pages}", "{date}"];

export const ReportSettingsModal: React.FC<ReportSettingsModalProps> = ({
  pageSettings,
  worksheetTitle,
  onApply,
  onClose,
}) => {
  const { t } = useI18n();
  const [draft, setDraft] = useState<PageSettings>(() => ({
    ...pageSettings,
    gost_stamp: { ...pageSettings.gost_stamp },
  }));
  const [activeField, setActiveField] = useState<"header_text" | "footer_text">("header_text");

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

  const patch = (p: Partial<PageSettings>) => setDraft((prev) => ({ ...prev, ...p }));
  const patchStamp = (p: Partial<PageSettings["gost_stamp"]>) =>
    setDraft((prev) => ({ ...prev, gost_stamp: { ...prev.gost_stamp, ...p } }));

  const insertToken = (tok: string) => {
    const cur = (draft[activeField] || "").trim();
    patch({ [activeField]: cur ? `${cur} ${tok}` : tok });
  };

  const resolvePreviewTokens = (tpl: string) => {
    const today = draft.header_date || new Date().toISOString().slice(0, 10);
    return (tpl || "")
      .replace(/\{title\}/g, draft.gost_stamp.title || worksheetTitle || "Расчёт")
      .replace(/\{page\}/g, "1")
      .replace(/\{pages\}/g, "2")
      .replace(/\{date\}/g, today);
  };

  const sampleNumber = formatDisplayNumber(
    "152700",
    draft.number_format || "general",
    draft.precision || 4
  ).text;

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-report-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Настройки отчёта, титульного листа и ГОСТ-штампа"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("reportCfg.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-report-grid">
          <div className="om-report-form">
            <div className="om-report-section-title">{t("reportCfg.secLayout")}</div>
            <div className="om-portfolio-opts">
              <label className="om-inline-field">
                <input
                  type="checkbox"
                  checked={Boolean(draft.include_title_page)}
                  onChange={(e) => patch({ include_title_page: e.target.checked })}
                />
                {t("reportCfg.titlePageToc")}
              </label>
              <label className="om-inline-field">
                <input
                  type="checkbox"
                  checked={Boolean(draft.gost_frame)}
                  onChange={(e) => patch({ gost_frame: e.target.checked })}
                />
                {t("doc.gostFrame")}
              </label>
              <label className="om-inline-field">
                <input
                  type="checkbox"
                  checked={draft.show_page_numbers !== false}
                  onChange={(e) => patch({ show_page_numbers: e.target.checked })}
                />
                {t("doc.pageNumbers")}
              </label>
            </div>

            <div className="om-report-section-title">{t("reportCfg.secStamp")}</div>
            <div className="om-report-two-col">
              <label className="om-units-field">
                <span>{t("reportCfg.org")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Организация в штампе"
                  value={draft.gost_stamp.organization}
                  onChange={(e) => patchStamp({ organization: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.docCode")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Шифр документа ГОСТ"
                  value={draft.gost_stamp.document_code}
                  onChange={(e) => patchStamp({ document_code: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.author")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Разработал (автор)"
                  value={draft.gost_stamp.author}
                  onChange={(e) => patchStamp({ author: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.checker")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Проверил"
                  value={draft.gost_stamp.checker}
                  onChange={(e) => patchStamp({ checker: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.stampTitle")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  value={draft.gost_stamp.title}
                  onChange={(e) => patchStamp({ title: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.date")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  placeholder="2026-12-26"
                  value={draft.header_date || ""}
                  onChange={(e) => patch({ header_date: e.target.value })}
                />
              </label>
            </div>

            <div className="om-report-section-title">{t("reportCfg.secHeaders")}</div>
            <div className="om-report-two-col">
              <label className="om-units-field">
                <span>{t("reportCfg.headerText")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Верхний колонтитул"
                  placeholder="{title} — {date}"
                  value={draft.header_text || ""}
                  onFocus={() => setActiveField("header_text")}
                  onChange={(e) => patch({ header_text: e.target.value })}
                />
              </label>
              <label className="om-units-field">
                <span>{t("reportCfg.footerText")}</span>
                <input
                  type="text"
                  className="om-fn-search-input"
                  aria-label="Нижний колонтитул"
                  placeholder="Лист {page} из {pages}"
                  value={draft.footer_text || ""}
                  onFocus={() => setActiveField("footer_text")}
                  onChange={(e) => patch({ footer_text: e.target.value })}
                />
              </label>
            </div>
            <div className="om-report-tokens">
              <span className="om-units-presets-label">{t("reportCfg.tokens")}</span>
              {TOKENS.map((tok) => (
                <button
                  key={tok}
                  type="button"
                  className="om-mini-btn"
                  onClick={() => insertToken(tok)}
                >
                  {tok}
                </button>
              ))}
            </div>

            <div className="om-report-section-title">{t("reportCfg.secNumbers")}</div>
            <div className="om-report-two-col">
              <label className="om-units-field">
                <span>{t("doc.numFormat")}</span>
                <select
                  className="om-fn-search-input"
                  aria-label="Формат чисел в отчёте"
                  value={draft.number_format || "general"}
                  onChange={(e) =>
                    patch({
                      number_format: e.target.value as PageSettings["number_format"],
                    })
                  }
                >
                  <option value="general">{t("doc.fmtGeneral")}</option>
                  <option value="engineering">{t("doc.fmtEngineering")}</option>
                  <option value="scientific">{t("doc.fmtScientific")}</option>
                  <option value="fixed">{t("doc.fmtFixed")}</option>
                </select>
              </label>
              <label className="om-units-field">
                <span>{t("doc.precision")}</span>
                <select
                  className="om-fn-search-input"
                  value={draft.precision}
                  onChange={(e) => patch({ precision: Number(e.target.value) })}
                >
                  {[2, 3, 4, 5, 6, 8].map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          <div className="om-report-preview-col">
            <div className="om-report-section-title">{t("reportCfg.preview")}</div>
            <div
              className={`om-a4-mini ${draft.gost_frame ? "om-a4-mini-gost" : ""}`}
              aria-label="Мини-превью листа A4"
            >
              <div className="om-a4-mini-hdr">
                <span>
                  {resolvePreviewTokens(draft.header_text || "{title}")}
                </span>
                <span>{draft.header_date || ""}</span>
              </div>

              {draft.include_title_page ? (
                <div className="om-a4-mini-titlepage">
                  <div className="om-a4-mini-org">
                    {draft.gost_stamp.organization || "OpenMath Engineering"}
                  </div>
                  <div className="om-a4-mini-main-title">
                    {draft.gost_stamp.title || worksheetTitle}
                  </div>
                  <div className="om-a4-mini-code">
                    {draft.gost_stamp.document_code || "ОМ-001"}
                  </div>
                  <div className="om-a4-mini-toc">
                    <strong>Оглавление (авто)</strong>
                    <div>1. Исходные данные …… 2</div>
                    <div>2. Расчёт и проверки …… 2</div>
                  </div>
                </div>
              ) : (
                <div className="om-a4-mini-body">
                  <div className="om-a4-mini-h1">1. Инженерный расчёт</div>
                  <div className="om-a4-mini-eq">σ = {sampleNumber} кПа</div>
                  <div className="om-a4-mini-line" />
                  <div className="om-a4-mini-line om-a4-mini-line-short" />
                </div>
              )}

              {draft.gost_frame ? (
                <div className="om-a4-mini-stamp">
                  <div>
                    <div>Разр.: {draft.gost_stamp.author || "—"}</div>
                    <div>Пров.: {draft.gost_stamp.checker || "—"}</div>
                  </div>
                  <div className="om-a4-mini-stamp-mid">
                    {draft.gost_stamp.document_code || "ОМ-001"}
                  </div>
                  <div>Лист 1/2</div>
                </div>
              ) : (
                <div className="om-a4-mini-ftr">
                  <span>{resolvePreviewTokens(draft.footer_text || "")}</span>
                  {draft.show_page_numbers !== false && <span>Лист 1 из 2</span>}
                </div>
              )}
            </div>
            <div className="om-report-sample-num">
              152700 → <strong>{sampleNumber}</strong>
            </div>
          </div>
        </div>

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            onClick={() => {
              onApply(draft);
              onClose();
            }}
          >
            {t("reportCfg.apply")}
          </button>
        </div>
      </div>
    </div>
  );
};
