import { Copy, FileText, Plus, X } from "lucide-react";
import React from "react";
import { useI18n } from "../i18n";

export interface SheetTabMeta {
  id: string;
  title: string;
  dirty: boolean;
}

interface SheetTabsBarProps {
  tabs: SheetTabMeta[];
  activeTabId: string;
  onSelectTab: (id: string) => void;
  onNewTab: () => void;
  onDuplicateTab: (id: string) => void;
  onCloseTab: (id: string) => void;
  onCompareTabs?: () => void;
}

export const SheetTabsBar: React.FC<SheetTabsBarProps> = ({
  tabs,
  activeTabId,
  onSelectTab,
  onNewTab,
  onDuplicateTab,
  onCloseTab,
  onCompareTabs,
}) => {
  const { t } = useI18n();

  return (
    <div className="om-sheet-tabs" role="tablist" aria-label="Вкладки расчётов">
      {tabs.map((tab) => {
        const active = tab.id === activeTabId;
        const shortTitle = (tab.title || t("tabs.untitled")).trim();
        return (
          <div
            key={tab.id}
            className={`om-sheet-tab ${active ? "om-sheet-tab-active" : ""}`}
            data-tab-id={tab.id}
          >
            <button
              type="button"
              role="tab"
              aria-selected={active}
              className="om-sheet-tab-main"
              title={shortTitle}
              onClick={() => onSelectTab(tab.id)}
            >
              <FileText size={14} aria-hidden="true" />
              <span className="om-sheet-tab-title">{shortTitle}</span>
              {tab.dirty && (
                <span className="om-sheet-tab-dirty" aria-label="Есть несохранённые изменения">
                  •
                </span>
              )}
            </button>
            <button
              type="button"
              className="om-sheet-tab-act"
              aria-label={`Дублировать вкладку ${shortTitle}`}
              title={t("tabs.duplicate")}
              onClick={(e) => {
                e.stopPropagation();
                onDuplicateTab(tab.id);
              }}
            >
              <Copy size={12} />
            </button>
            {tabs.length > 1 && (
              <button
                type="button"
                className="om-sheet-tab-act"
                aria-label={`Закрыть вкладку ${shortTitle}`}
                title={t("tabs.close")}
                onClick={(e) => {
                  e.stopPropagation();
                  onCloseTab(tab.id);
                }}
              >
                <X size={13} />
              </button>
            )}
          </div>
        );
      })}
      <button
        type="button"
        className="om-sheet-tab-add"
        aria-label="Новая вкладка"
        title={t("tabs.newTab")}
        onClick={onNewTab}
      >
        <Plus size={15} />
      </button>
      {tabs.length >= 2 && onCompareTabs && (
        <button
          type="button"
          className="om-sheet-tab-compare"
          title="Сравнить текущую вкладку с другой открытой вкладкой (Semantic Diff)"
          onClick={onCompareTabs}
        >
          {t("tabs.compareTabs")}
        </button>
      )}
    </div>
  );
};
