import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useRef } from "react";
import { useI18n } from "../i18n";

interface SearchReplaceBarProps {
  inputRef: React.RefObject<HTMLInputElement>;
  query: string;
  replaceValue: string;
  showReplace: boolean;
  matchCase: boolean;
  wholeWord?: boolean;
  matchCount: number;
  activeIdx: number;
  replaceNote: string | null;
  onQueryChange: (q: string) => void;
  onReplaceChange: (val: string) => void;
  onToggleReplace: () => void;
  onToggleMatchCase: () => void;
  onToggleWholeWord?: () => void;
  onPrev: () => void;
  onNext: () => void;
  onReplaceOne: () => void;
  onReplaceAll: () => void;
  onClose: () => void;
}

export const SearchReplaceBar: React.FC<SearchReplaceBarProps> = ({
  inputRef,
  query,
  replaceValue,
  showReplace,
  matchCase,
  wholeWord = false,
  matchCount,
  activeIdx,
  replaceNote,
  onQueryChange,
  onReplaceChange,
  onToggleReplace,
  onToggleMatchCase,
  onToggleWholeWord,
  onPrev,
  onNext,
  onReplaceOne,
  onReplaceAll,
  onClose,
}) => {
  const { t } = useI18n();
  const replaceInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (showReplace && query.trim()) {
      // keep search focus unless user opened Ctrl+H directly
    }
  }, [showReplace, query]);

  return (
    <div className="om-search-bar om-search-replace-bar" role="search" aria-label="Поиск по листу">
      <div className="om-search-row">
        <button
          type="button"
          className={`om-mini-btn ${showReplace ? "om-mini-btn-active" : ""}`}
          title="Показать / скрыть панель замены (Ctrl+H)"
          aria-expanded={showReplace}
          onClick={onToggleReplace}
        >
          {showReplace ? "▾" : "▸"} {t("search.replaceToggle")}
        </button>
        <input
          ref={inputRef}
          type="text"
          className="om-search-input"
          placeholder={t("search.placeholder")}
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              if (e.shiftKey) onPrev();
              else onNext();
            } else if (e.key === "Escape") {
              e.preventDefault();
              onClose();
            }
          }}
        />
        <button
          type="button"
          className={`om-mini-btn ${matchCase ? "om-mini-btn-active" : ""}`}
          title="Учитывать регистр (Aa)"
          aria-pressed={matchCase}
          onClick={onToggleMatchCase}
        >
          Aa
        </button>
        {onToggleWholeWord && (
          <button
            type="button"
            className={`om-mini-btn ${wholeWord ? "om-mini-btn-active" : ""}`}
            title="Целое имя переменной (не задевает подстроки внутри функций)"
            aria-pressed={wholeWord}
            data-testid="search-whole-word"
            onClick={onToggleWholeWord}
          >
            \b
          </button>
        )}
        <span className="om-search-count">
          {query.trim()
            ? matchCount > 0
              ? `${Math.min(activeIdx + 1, matchCount)} / ${matchCount}`
              : t("search.noMatches")
            : t("search.enterQuery")}
        </span>
        <button
          type="button"
          className="om-mini-btn"
          disabled={matchCount === 0}
          title="Предыдущее совпадение (Shift+Enter)"
          onClick={onPrev}
        >
          ↑
        </button>
        <button
          type="button"
          className="om-mini-btn"
          disabled={matchCount === 0}
          title="Следующее совпадение (Enter)"
          onClick={onNext}
        >
          ↓
        </button>
        <button
          type="button"
          className="om-mini-btn"
          title="Закрыть поиск (Esc)"
          onClick={onClose}
        >
          <CloseIcon />
        </button>
      </div>

      {showReplace && (
        <div className="om-search-row om-replace-row">
          <input
            ref={replaceInputRef}
            type="text"
            className="om-search-input"
            aria-label="Заменить на"
            placeholder={t("search.replacePlaceholder")}
            value={replaceValue}
            onChange={(e) => onReplaceChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                onReplaceOne();
              } else if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              }
            }}
          />
          <button
            type="button"
            className="om-mini-btn"
            disabled={matchCount === 0 || !query.trim()}
            onClick={onReplaceOne}
          >
            {t("search.replaceOne")}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={matchCount === 0 || !query.trim()}
            onClick={onReplaceAll}
          >
            {t("search.replaceAll")}
          </button>
          {replaceNote && <span className="om-search-note">{replaceNote}</span>}
        </div>
      )}
    </div>
  );
};
