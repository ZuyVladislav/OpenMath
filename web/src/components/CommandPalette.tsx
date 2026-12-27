import React, { useEffect, useMemo, useRef, useState } from "react";
import { Command } from "lucide-react";
import { useI18n } from "../i18n";
import { ENGINEERING_FUNCTIONS, type FunctionEntry } from "./FunctionCatalogDropdown";
import type { ExampleMeta } from "../types";

export interface CommandActionItem {
  id: string;
  labelRu: string;
  labelEn: string;
  keywords: string;
  shortcut?: string;
  run: () => void;
}

interface CommandPaletteProps {
  actions: CommandActionItem[];
  examples: ExampleMeta[];
  onLoadExample: (exampleId: string) => void;
  onPickFunction: (entry: FunctionEntry) => void;
  onClose: () => void;
}

interface UnifiedCommand {
  key: string;
  group: "action" | "example" | "func";
  title: string;
  subtitle: string;
  shortcut?: string;
  searchHaystack: string;
  execute: () => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  actions,
  examples,
  onLoadExample,
  onPickFunction,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const allItems = useMemo<UnifiedCommand[]>(() => {
    const out: UnifiedCommand[] = [];
    for (const a of actions) {
      const title = lang === "en" ? a.labelEn : a.labelRu;
      out.push({
        key: `act_${a.id}`,
        group: "action",
        title,
        subtitle: a.keywords,
        shortcut: a.shortcut,
        searchHaystack: `${a.labelRu} ${a.labelEn} ${a.keywords} ${a.shortcut || ""}`.toLowerCase(),
        execute: () => {
          onClose();
          a.run();
        },
      });
    }
    for (const ex of examples) {
      out.push({
        key: `ex_${ex.id}`,
        group: "example",
        title: ex.title,
        subtitle: ex.id,
        searchHaystack: `${ex.title} ${ex.id} ${ex.description || ""} пример example`.toLowerCase(),
        execute: () => {
          onClose();
          onLoadExample(ex.id);
        },
      });
    }
    for (const fn of ENGINEERING_FUNCTIONS) {
      const desc = lang === "en" ? fn.descriptionEn : fn.descriptionRu;
      out.push({
        key: `fn_${fn.name}`,
        group: "func",
        title: fn.signature,
        subtitle: desc,
        searchHaystack: `${fn.name} ${fn.signature} ${fn.descriptionRu} ${fn.descriptionEn} ${fn.category}`.toLowerCase(),
        execute: () => {
          onClose();
          onPickFunction(fn);
        },
      });
    }
    return out;
  }, [actions, examples, lang, onClose, onLoadExample, onPickFunction]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allItems.slice(0, 24);
    const tokens = q.split(/\s+/).filter(Boolean);
    return allItems
      .filter((it) => tokens.every((tok) => it.searchHaystack.includes(tok)))
      .slice(0, 30);
  }, [allItems, query]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (filtered.length > 0) {
        setActiveIdx((i) => (i + 1) % filtered.length);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (filtered.length > 0) {
        setActiveIdx((i) => (i - 1 + filtered.length) % filtered.length);
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = filtered[activeIdx];
      if (target) target.execute();
    }
  };

  const groupLabel = (g: UnifiedCommand["group"]) =>
    g === "action"
      ? t("cmd.groupAction")
      : g === "example"
        ? t("cmd.groupExample")
        : t("cmd.groupFunc");

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-cmd-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Командная палитра"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-cmd-input-row">
          <span className="om-cmd-prefix" aria-hidden="true">
            <Command size={14} strokeWidth={1.75} />
          </span>
          <input
            ref={inputRef}
            type="text"
            className="om-cmd-input"
            aria-label="Поиск в командной палитре"
            placeholder={t("cmd.placeholder")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <kbd className="om-cmd-kbd">Esc</kbd>
        </div>

        <div className="om-cmd-list" role="listbox" aria-label="Результаты командной палитры">
          {filtered.length === 0 ? (
            <div className="om-fn-empty">{t("cmd.empty")}</div>
          ) : (
            filtered.map((item, idx) => (
              <button
                key={item.key}
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                className={`om-cmd-item ${idx === activeIdx ? "om-cmd-item-active" : ""}`}
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={item.execute}
              >
                <span className={`om-cmd-badge om-cmd-badge-${item.group}`}>
                  {groupLabel(item.group)}
                </span>
                <span className="om-cmd-main">
                  <span className="om-cmd-title">{item.title}</span>
                  <span className="om-cmd-sub">{item.subtitle}</span>
                </span>
                {item.shortcut && <kbd className="om-cmd-kbd">{item.shortcut}</kbd>}
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
