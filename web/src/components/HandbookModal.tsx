import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";
import {
  CATEGORY_KEYS,
  ENGINEERING_FUNCTIONS,
  FUNCTION_CATEGORIES,
  type FunctionCategoryId,
  type FunctionEntry,
} from "./FunctionCatalogDropdown";

interface HandbookModalProps {
  onInsertFunction: (entry: FunctionEntry) => void;
  onClose: () => void;
}

export const HandbookModal: React.FC<HandbookModalProps> = ({
  onInsertFunction,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [query, setQuery] = useState("");
  const [activeCat, setActiveCat] = useState<"all" | FunctionCategoryId>("all");
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    window.setTimeout(() => inputRef.current?.focus(), 20);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const catLabel = (cat: "all" | FunctionCategoryId) =>
    cat === "all" ? t("fn.catAll") : t(CATEGORY_KEYS[cat]);

  const countsByCat = useMemo(() => {
    const map: Record<string, number> = { all: ENGINEERING_FUNCTIONS.length };
    for (const fn of ENGINEERING_FUNCTIONS) {
      map[fn.category] = (map[fn.category] || 0) + 1;
    }
    return map;
  }, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return ENGINEERING_FUNCTIONS.filter((fn) => {
      if (activeCat !== "all" && fn.category !== activeCat) return false;
      if (!q) return true;
      return (
        fn.name.toLowerCase().includes(q) ||
        fn.signature.toLowerCase().includes(q) ||
        fn.snippet.toLowerCase().includes(q) ||
        fn.descriptionRu.toLowerCase().includes(q) ||
        fn.descriptionEn.toLowerCase().includes(q) ||
        t(CATEGORY_KEYS[fn.category]).toLowerCase().includes(q)
      );
    });
  }, [query, activeCat, t]);

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-handbook-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Инженерный справочник функций"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("handbook.title")}</h3>
            <div className="om-table-note">
              {t("handbook.total")}: {ENGINEERING_FUNCTIONS.length} · {t("handbook.shown")}:{" "}
              {filtered.length}
            </div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-handbook-search">
          <input
            ref={inputRef}
            type="text"
            aria-label="Поиск функции в справочнике"
            className="om-fn-search-input"
            placeholder={t("handbook.searchPlaceholder")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          {query && (
            <button type="button" className="om-mini-btn" onClick={() => setQuery("")}>
              Очистить
            </button>
          )}
        </div>

        <div className="om-handbook-body">
          <aside className="om-handbook-sidebar" aria-label="Отрасли справочника">
            {FUNCTION_CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                className={`om-handbook-cat ${
                  activeCat === cat ? "om-handbook-cat-active" : ""
                }`}
                onClick={() => setActiveCat(cat)}
              >
                <span>{catLabel(cat)}</span>
                <span className="om-history-meta">{countsByCat[cat] || 0}</span>
              </button>
            ))}
          </aside>

          <div className="om-handbook-list" data-testid="handbook-list">
            {filtered.length === 0 ? (
              <div className="om-fn-empty">{t("fn.empty")}</div>
            ) : (
              filtered.map((fn) => (
                <div key={fn.name} className="om-handbook-card">
                  <div className="om-handbook-card-head">
                    <code className="om-fn-sig">{fn.signature}</code>
                    <span className="om-fn-badge">{catLabel(fn.category)}</span>
                  </div>
                  <div className="om-fn-desc">
                    {lang === "en" ? fn.descriptionEn : fn.descriptionRu}
                  </div>
                  <div className="om-handbook-card-foot">
                    {fn.snippet ? (
                      <code className="om-handbook-snippet">{fn.snippet}</code>
                    ) : (
                      <span className="om-table-note">Solve Block</span>
                    )}
                    <button
                      type="button"
                      className="om-mini-btn om-nowrap"
                      onClick={() => {
                        onInsertFunction(fn);
                        onClose();
                      }}
                    >
                      {t("handbook.insertBtn")}
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="om-modal-footer">
          <button type="button" className="om-btn om-btn-primary" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
